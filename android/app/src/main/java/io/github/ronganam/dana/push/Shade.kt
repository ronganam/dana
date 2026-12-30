package io.github.ronganam.dana.push

import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.os.Bundle
import android.provider.Settings
import android.util.Log
import android.widget.Toast
import androidx.core.app.NotificationCompat
import androidx.core.content.edit
import androidx.core.net.toUri
import androidx.work.BackoffPolicy
import androidx.work.Constraints
import androidx.work.CoroutineWorker
import androidx.work.ExistingWorkPolicy
import androidx.work.NetworkType
import androidx.work.OneTimeWorkRequestBuilder
import androidx.work.WorkManager
import androidx.work.WorkerParameters
import androidx.work.workDataOf
import io.github.ronganam.dana.R
import io.github.ronganam.dana.ReminderReceiver
import io.github.ronganam.dana.RingingReminder
import io.github.ronganam.dana.data.network.ApiException
import io.github.ronganam.dana.data.network.ApiJson
import io.github.ronganam.dana.data.wear.WatchLiveBridge
import io.github.ronganam.dana.data.wear.WearMoments
import io.github.ronganam.dana.data.network.ServerConfig
import io.github.ronganam.dana.data.sync.LiveRefresh
import io.github.ronganam.dana.data.sync.TaskActionQueue
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import kotlinx.coroutines.withTimeoutOrNull
import kotlinx.serialization.builtins.MapSerializer
import kotlinx.serialization.builtins.serializer
import java.util.concurrent.TimeUnit

/** On the intent a tapped notification opens the app with: the note it settles (`MainActivity`). */
const val EXTRA_NEED_OPENED = "io.github.ronganam.dana.NEED_OPENED"
/** On the intent of a quiet notification: the ids it showed. */
const val EXTRA_KNOW_OPENED = "io.github.ronganam.dana.KNOW_OPENED"

/**
 * Dana's part of the notification shade (docs/notifications.md): what needs the user, one notification for each thing in
 * one group with a sound; what runs ([LiveActivities]); and, without a sound, each thing the user wanted to hear, until it
 * was opened or swiped away. The server says what is in which (server docs/shade.md): a push that asks for the
 * user is shown by [need] with a sound, and the `shade` event ([apply]) brings the rest in step: settled things go,
 * missing ones come back without a sound.
 */
object Shade {
    private const val TAG = "Shade"
    const val NEEDS = "dana_needs"
    const val KNOW = "dana_know"
    /** The group of what needs the user. */
    const val GROUP = "needs"
    private const val SUMMARY_TAG = "needs-summary"
    private const val NEWS_TAG = "news:"
    /** The one bundle of everything that was told quietly, up to 10.25. */
    private const val OLD_KNOW_TAG = "good-to-know"
    private const val EXTRA_KEY = "dana.need"
    private const val EXTRA_AT = "dana.need_at"
    /** Notes are only words: opening or swiping one away settles it (server `core/shade.py`). */
    private const val NOTE = "note:"
    private const val LOOP = "loop:"
    private const val TASK = "task:"
    private const val PREFS = "shade"
    private const val KEY_SHOWN = "shown"
    private const val KEY_BOOT = "boot"
    private const val KEY_STATE = "state"
    private const val KEY_NEWS = "news"
    private const val KEY_NEWS_BOOT = "news_boot"
    private const val KEY_HEARD = "heard_at"
    /** Without a word from the server for this long, the app asks for the state itself ([sync]). */
    private const val HEARD_MS = 30L * 60 * 1000
    /** Dana's violet: the icon and the buttons. */
    const val COLOR = 0xFF7C5CE6.toInt()
    /** The channels everything came on before there were groups. */
    private val OLD_CHANNELS = listOf("dana_messages", "dana_important", "dana_digest", "dana_briefing", "dana_people", "dana_review",
        "suggestion_review", "suggestion_review_quiet", "reminders_quiet")
    private val lock = Any()
    private val shownSerializer = MapSerializer(String.serializer(), String.serializer())
    private val newsSerializer = MapSerializer(String.serializer(), Int.serializer())

    /** The app is on screen: it shows the same list, so nothing is added to the shade without a sound. */
    @Volatile private var visible = false

    fun manager(context: Context) = context.getSystemService(Context.NOTIFICATION_SERVICE) as NotificationManager
    private fun prefs(context: Context) = context.getSharedPreferences(PREFS, Context.MODE_PRIVATE)

    /** The two channels; the ones they replace go. */
    fun channels(context: Context): NotificationManager {
        val nm = manager(context)
        if (nm.getNotificationChannel(NEEDS) == null || nm.getNotificationChannel(KNOW) == null) {
            nm.createNotificationChannel(NotificationChannel(NEEDS, context.getString(R.string.channel_needs), NotificationManager.IMPORTANCE_HIGH)
                .apply { description = context.getString(R.string.channel_needs_description) })
            nm.createNotificationChannel(NotificationChannel(KNOW, context.getString(R.string.channel_know), NotificationManager.IMPORTANCE_LOW)
                .apply { description = context.getString(R.string.channel_know_description); setShowBadge(false) })
            OLD_CHANNELS.forEach { nm.deleteNotificationChannel(it) }
        }
        return nm
    }

    /** How every notification of Dana's looks: her mark, her violet. */
    fun builder(context: Context, channel: String = NEEDS): NotificationCompat.Builder {
        channels(context)
        return NotificationCompat.Builder(context, channel).setSmallIcon(R.drawable.ic_stat_dana).setColor(COLOR)
    }

    /** Put a notification with the things that need the user, as [ref]; [alert]: with a sound. */
    fun mark(builder: NotificationCompat.Builder, ref: NeedRef?, alert: Boolean): NotificationCompat.Builder {
        if (ref != null) {
            builder.setGroup(GROUP).addExtras(extras(ref)).setCategory(NotificationCompat.CATEGORY_REMINDER)
            // One drawn later without a sound did not come now: it says no time.
            if (ref.at > 0) builder.setWhen(ref.at).setShowWhen(alert)
            // Only the things themselves make a sound, never the group's own line.
            builder.setGroupAlertBehavior(NotificationCompat.GROUP_ALERT_CHILDREN)
            if (WatchLiveBridge.toldOnWatch(ref.key)) builder.setLocalOnly(true)
        }
        if (!alert) builder.setSilent(true)
        return builder
    }

    /** What says which need a notification is about. */
    fun extras(ref: NeedRef): Bundle = Bundle().apply { putString(EXTRA_KEY, ref.key); putLong(EXTRA_AT, ref.at) }

    /** Post it, then keep the group's own line right; another one about the same need goes. */
    fun post(context: Context, tag: String?, id: Int, notification: Notification, ref: NeedRef?) {
        val nm = manager(context)
        try {
            if (ref != null) claim(context, ref, tag, id)
            nm.notify(tag, id, notification)
        } catch (e: SecurityException) {
            Log.w(TAG, "No notification permission", e)
        }
        if (ref != null) summary(context, posted = ref.key to notification)
    }

    /** The need [ref] is shown as this notification from now on: another one about it goes, and the next list draws none. */
    fun claim(context: Context, ref: NeedRef, tag: String?, id: Int) {
        val nm = manager(context)
        synchronized(lock) { saveShown(context, loadShown(context) + (ref.key to ShadePlan.JUST)) }
        active(nm).filter { it.key == ref.key && (it.tag != tag || it.id != id) }.forEach { nm.cancel(it.tag, it.id) }
    }

    /** One thing that needs the user, from its push. */
    fun need(
        context: Context, ref: NeedRef, title: String, text: String, tag: String?, open: String, alert: Boolean,
        answer: ReadyAnswer? = null, say: String? = null, phone: String = "", acts: List<ShadeAct> = usualActs(context, ref), way: WearMoments.Way? = null,
    ) {
        val slot = tag ?: ref.key
        val b = mark(builder(context), ref, alert).setContentTitle(title).setAutoCancel(true)
            .setContentIntent(tap(context, slot, open.takeIf { it.isNotBlank() && it != "/" } ?: "/now/${ref.key}") { i ->
                if (say != null) i.putExtra(EXTRA_SAY_OPENED, say)
                if (ref.key.startsWith(NOTE)) i.putExtra(EXTRA_NEED_OPENED, ref.act)
            })
        if (text.isNotBlank()) b.setContentText(text).setStyle(NotificationCompat.BigTextStyle().bigText(text))
        if (ref.key.startsWith(NOTE)) b.setDeleteIntent(ShadeReceiver.intent(context, ShadeAct(ref.act, "done", ""), ref.key, quiet = true))
        if (answer != null) AnswerReceiver.addTo(b, context, answer, slot, say)
        else {
            if (phone.isNotBlank()) b.addAction(0, context.getString(R.string.need_call), call(context, slot, phone))
            if (way != null) b.addAction(0, way.label, go(context, slot, way.place))
            buttons(context, b, ref.key, acts.take(3 - listOfNotNull(phone.ifBlank { null }, way).size))
        }
        post(context, slot, 1, b.build(), ref)
    }

    /** A button for each of [acts]: it settles the need [key], which goes at once. */
    fun buttons(context: Context, b: NotificationCompat.Builder, key: String, acts: List<ShadeAct>) =
        acts.forEach { b.addAction(0, it.label, ShadeReceiver.intent(context, it, key, quiet = false)) }

    /** The button a need of this sort has, for a push (the state names them itself). */
    fun usualActs(context: Context, ref: NeedRef): List<ShadeAct> = when {
        ref.key.startsWith(NOTE) -> listOf(ShadeAct(ref.act, "done", context.getString(R.string.need_got_it)))
        ref.key.startsWith(LOOP) || ref.key.startsWith(TASK) -> listOf(ShadeAct(ref.act, "done", context.getString(R.string.need_done)))
        else -> emptyList()
    }

    /** The `shade` event, or what [sync] read: bring the shade in step with the server's list. */
    fun apply(context: Context, state: ShadeState) {
        prefs(context).edit { putLong(KEY_HEARD, System.currentTimeMillis()) }
        if (state.atMs < (last(context)?.atMs ?: 0L)) return  // read before the one there is
        keep(context, state)
        reconcile(context, state)
        news(context, state.news)
        WearMoments.inStep(context, state)
        if (!state.partial) WatchLiveBridge.onNeeds(context, state)
    }

    /**
     * Ask the server for the state: after a restart or an update ([restarted]), when nothing was heard for a while (an
     * event that expired while the phone was off), or because a button was refused ([now]).
     */
    suspend fun sync(context: Context, now: Boolean = false) {
        val heard = prefs(context).getLong(KEY_HEARD, 0)
        if (!now && System.currentTimeMillis() - heard in 0 until HEARD_MS) return
        try {
            apply(context, ServerConfig.load(context).api().now.shade())
        } catch (e: CancellationException) {
            throw e
        } catch (e: Exception) {
            Log.w(TAG, "The state was not read: ${e.javaClass.simpleName}")
        }
    }

    /** The phone started again, or the app was [updated]: Android took its notifications away, so they are drawn again. */
    fun restarted(context: Context, updated: Boolean) = prefs(context).edit(commit = true) {
        remove(KEY_HEARD)
        if (updated) { remove(KEY_SHOWN); remove(KEY_NEWS) }
    }

    /** [act] was refused: what it was about is shown again if the server still lists it. */
    internal suspend fun refused(context: Context, act: ShadeAct) {
        synchronized(lock) { saveShown(context, loadShown(context) - act.id.substringBefore('@')) }
        sync(context, now = true)
    }

    /** Another pairing: nothing of the old one stays. */
    fun forget(context: Context) {
        prefs(context).edit(commit = true) { clear() }
        WearMoments.forget(context)
        val nm = manager(context)
        active(nm).forEach { nm.cancel(it.tag, it.id) }
        nm.cancel(SUMMARY_TAG, 1)
        newsThere(nm).forEach { nm.cancel(NEWS_TAG + it, 1) }
    }

    private fun keep(context: Context, state: ShadeState) =
        prefs(context).edit { putString(KEY_STATE, ApiJson.encodeToString(ShadeState.serializer(), state)) }

    /** The app came on screen, or left it: what it held back is drawn now. */
    fun appVisible(context: Context, on: Boolean) {
        visible = on
        if (on) return
        val app = context.applicationContext
        CoroutineScope(SupervisorJob() + Dispatchers.IO).launch { last(app)?.let { reconcile(app, it); news(app, it.news) } }
    }

    private fun last(context: Context): ShadeState? =
        prefs(context).getString(KEY_STATE, null)?.let { runCatching { ApiJson.decodeFromString(ShadeState.serializer(), it) }.getOrNull() }

    private fun reconcile(context: Context, state: ShadeState) {
        val nm = channels(context)
        val steps = synchronized(lock) {
            val steps = ShadePlan.of(state, active(nm), loadShown(context), draw = !visible)
            saveShown(context, steps.shown)
            steps
        }
        steps.cancel.forEach { a ->
            nm.cancel(a.tag, a.id)
            ReminderReceiver.handled(a.key)
            DanaConversation.settled(context, a.tag)
        }
        steps.post.forEach { n -> redraw(context, n, state.atMs) }
        // The marks of what was just drawn: known by their number, not only as pushed.
        if (steps.post.isNotEmpty()) synchronized(lock) { saveShown(context, loadShown(context) + steps.shown) }
        summary(context, gone = steps.cancel.map { it.key }.toSet())
    }

    /** One the shade misses (the phone was off, or its push never came): without a sound. */
    private fun redraw(context: Context, n: ShadeNeed, at: Long) {
        val ref = NeedRef(n.key, at, n.rev)
        if (n.key.startsWith(TASK)) {
            ReminderReceiver.postQuietly(context, RingingReminder(taskId = n.key.removePrefix(TASK), taskTitle = n.title, text = n.text.ifBlank { null }), ref)
            return
        }
        val answer = n.answer?.let { a ->
            val event = kotlinx.serialization.json.JsonObject(mapOf("answer" to a))
            // The buttons send only words that can be read above them: here they are written out as in the push.
            ReadyAnswer.written(event, n.text)
        }
        need(context, ref, n.title, answer?.second ?: n.text, n.tag.ifBlank { null }, n.place, alert = false,
            answer = answer?.first, phone = n.phone, acts = n.acts)
    }

    private fun active(nm: NotificationManager): List<ShadePlan.Active> = try {
        nm.activeNotifications.mapNotNull { s ->
            val e = s.notification.extras
            e.getString(EXTRA_KEY)?.let { ShadePlan.Active(it, e.getLong(EXTRA_AT), s.tag, s.id) }
        }
    } catch (e: RuntimeException) {
        Log.w(TAG, "Couldn't read the shade", e)
        emptyList()
    }

    /**
     * The group's own line: how many need the user (the same number as on the day and the watch: those that wait elsewhere
     * count too) and what they are. It goes with the last of them.
     */
    fun summary(context: Context, posted: Pair<String, Notification>? = null, gone: Set<String> = emptySet()) {
        val nm = manager(context)
        val titles = LinkedHashMap<String, String>()
        posted?.let { (key, n) -> titles[key] = n.extras.getCharSequence(Notification.EXTRA_TITLE)?.toString().orEmpty() }
        try {
            nm.activeNotifications.sortedByDescending { it.notification.`when` }.forEach { s ->
                val key = s.notification.extras.getString(EXTRA_KEY)
                if (key != null && key !in gone && s.notification.group == GROUP && key !in titles) {
                    titles[key] = s.notification.extras.getCharSequence(Notification.EXTRA_TITLE)?.toString().orEmpty()
                }
            }
        } catch (e: RuntimeException) {
            Log.w(TAG, "Couldn't read the shade", e)
        }
        if (titles.isEmpty()) {
            nm.cancel(SUMMARY_TAG, 1)
            return
        }
        val n = maxOf(titles.size, last(context)?.count ?: 0)
        val title = context.resources.getQuantityString(R.plurals.needs_you, n, n)
        val style = NotificationCompat.InboxStyle().setBigContentTitle(title).setSummaryText(title)
        titles.values.filter { it.isNotBlank() }.forEach { style.addLine(it) }
        val b = builder(context).setGroup(GROUP).setGroupSummary(true).setSilent(true).setContentTitle(title).setSubText(title)
            .setContentText(titles.values.filter { it.isNotBlank() }.joinToString(" · ")).setStyle(style).setAutoCancel(true)
            .setContentIntent(tap(context, SUMMARY_TAG, "/now/needs") {})
        try {
            nm.notify(SUMMARY_TAG, 1, b.build())
        } catch (e: SecurityException) {
            Log.w(TAG, "No notification permission", e)
        }
    }

    private fun newsThere(nm: NotificationManager): Set<String> = try {
        nm.activeNotifications.mapNotNull { it.tag?.takeIf { t -> t.startsWith(NEWS_TAG) }?.removePrefix(NEWS_TAG) }.toSet()
    } catch (e: RuntimeException) {
        Log.w(TAG, "Couldn't read the shade", e)
        emptySet()
    }

    /** What the user wanted to hear, each by itself: what it says, and a tap opens what it is about. */
    private fun news(context: Context, list: List<ShadeNews>) {
        val nm = channels(context)
        nm.cancel(OLD_KNOW_TAG, 1)
        val steps = synchronized(lock) {
            val boot = Settings.Global.getInt(context.contentResolver, Settings.Global.BOOT_COUNT, 0)
            val shown = prefs(context).takeIf { it.getInt(KEY_NEWS_BOOT, -1) == boot }?.getString(KEY_NEWS, null)
                ?.let { runCatching { ApiJson.decodeFromString(newsSerializer, it) }.getOrNull() }.orEmpty()
            ShadePlan.news(list, newsThere(nm), shown, draw = !visible).also { st ->
                prefs(context).edit { putInt(KEY_NEWS_BOOT, boot); putString(KEY_NEWS, ApiJson.encodeToString(newsSerializer, st.shown)) }
            }
        }
        steps.cancel.forEach { nm.cancel(NEWS_TAG + it, 1) }
        steps.post.forEach { n ->
            val ids = arrayOf(n.id)
            val b = builder(context, KNOW).setAutoCancel(true).setOnlyAlertOnce(true).setLocalOnly(true).setSilent(true)
                .setCategory(NotificationCompat.CATEGORY_STATUS).setContentTitle(n.title)
                .setContentIntent(tap(context, NEWS_TAG + n.id, n.open) { it.putExtra(EXTRA_KNOW_OPENED, ids) })
                .setDeleteIntent(ShadeReceiver.seenIntent(context, ids))
            ShadeState.millis(n.at).takeIf { it > 0 }?.let { b.setWhen(it).setShowWhen(true) }
            if (n.text.isNotBlank()) b.setContentText(n.text.replace('\n', ' ')).setStyle(NotificationCompat.BigTextStyle().bigText(n.text))
            try {
                nm.notify(NEWS_TAG + n.id, 1, b.build())
            } catch (e: SecurityException) {
                Log.w(TAG, "No notification permission", e)
            }
        }
    }

    /** Where a tap goes: the place [open] names, else what needs the user (Now). */
    private fun tap(context: Context, slot: String, open: String, more: (Intent) -> Unit): PendingIntent {
        val intent = LiveActivities.openIntent(context, LiveActivities.inApp(open) ?: LiveActivities.Open.Screen("now"))
        // Its data keeps it apart from another notification's (extras don't count).
        if (intent.data == null) intent.data = "dana-shade://open/${android.net.Uri.encode(slot)}".toUri()
        more(intent)
        return PendingIntent.getActivity(context, slot.hashCode(), intent, PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE)
    }

    private fun call(context: Context, slot: String, phone: String): PendingIntent =
        PendingIntent.getActivity(context, "$slot/call".hashCode(), Intent(Intent.ACTION_DIAL, android.net.Uri.fromParts("tel", phone, null))
            .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK), PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE)

    /** The way to [place] in the phone's own map app. */
    fun go(context: Context, slot: String, place: String): PendingIntent =
        PendingIntent.getActivity(context, "$slot/go".hashCode(), Directions.intent(place), PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE)

    /** The app was opened from a notification: what it showed is seen, a note is settled. */
    fun opened(context: Context, intent: Intent) {
        val app = context.applicationContext
        intent.getStringExtra(EXTRA_NEED_OPENED)?.let { key ->
            intent.removeExtra(EXTRA_NEED_OPENED)
            ShadeWorker.start(app, ShadeAct(key, "done", ""))
        }
        intent.getStringArrayExtra(EXTRA_KNOW_OPENED)?.let { ids ->
            intent.removeExtra(EXTRA_KNOW_OPENED)
            ShadeWorker.seen(app, ids)
        }
    }

    /** The need [key] was handled, on its button or elsewhere on the phone: its notification goes at once. */
    fun drop(context: Context, key: String) {
        val nm = manager(context)
        WearMoments.handled(context, key)
        active(nm).filter { it.key == key }.forEach { nm.cancel(it.tag, it.id) }
        last(context)?.takeIf { s -> s.needs.any { it.key == key } }?.let { s -> keep(context, s.copy(count = maxOf(0, s.count - 1), needs = s.needs.filter { it.key != key })) }
        summary(context, gone = setOf(key))
    }

    /** After a restart of the phone nothing is in the shade any more, whatever was shown before. */
    private fun loadShown(context: Context): Map<String, String> {
        val boot = Settings.Global.getInt(context.contentResolver, Settings.Global.BOOT_COUNT, 0)
        if (prefs(context).getInt(KEY_BOOT, -1) != boot) return emptyMap()
        return prefs(context).getString(KEY_SHOWN, null)?.let { runCatching { ApiJson.decodeFromString(shownSerializer, it) }.getOrNull() }.orEmpty()
    }

    private fun saveShown(context: Context, shown: Map<String, String>) = prefs(context).edit {
        putInt(KEY_BOOT, Settings.Global.getInt(context.contentResolver, Settings.Global.BOOT_COUNT, 0))
        putString(KEY_SHOWN, ApiJson.encodeToString(shownSerializer, shown))
    }
}

/** A button on something that needs the user, and the swipe of what a swipe settles. */
class ShadeReceiver : BroadcastReceiver() {
    override fun onReceive(context: Context, intent: Intent) {
        val app = context.applicationContext
        intent.getStringArrayExtra(EXTRA_IDS)?.let { ShadeWorker.seen(app, it); return }
        val act = ShadeAct(intent.getStringExtra(EXTRA_ID) ?: return, intent.getStringExtra(EXTRA_ACTION) ?: return)
        val quiet = intent.getBooleanExtra(EXTRA_QUIET, false)
        intent.getStringExtra(EXTRA_KEY)?.let { ReminderReceiver.handled(it); Shade.drop(app, it) }
        if (quiet) {
            ShadeWorker.start(app, act)
            return
        }
        val pending = goAsync()
        CoroutineScope(SupervisorJob() + Dispatchers.IO).launch {
            try {
                val words = ShadeWorker.now(app, act)
                if (words.isNotBlank()) withContext(Dispatchers.Main) { Toast.makeText(app, words, Toast.LENGTH_SHORT).show() }
            } finally {
                pending.finish()
            }
        }
    }

    companion object {
        private const val EXTRA_ID = "id"
        private const val EXTRA_ACTION = "action"
        private const val EXTRA_KEY = "key"
        private const val EXTRA_QUIET = "quiet"
        private const val EXTRA_IDS = "ids"

        fun intent(context: Context, act: ShadeAct, key: String, quiet: Boolean): PendingIntent {
            val data = "dana-shade://${if (quiet) "swipe" else "act"}/${android.net.Uri.encode(act.id)}/${android.net.Uri.encode(act.action)}"
            val i = Intent(context, ShadeReceiver::class.java).setData(data.toUri())
                .putExtra(EXTRA_ID, act.id).putExtra(EXTRA_ACTION, act.action).putExtra(EXTRA_KEY, key).putExtra(EXTRA_QUIET, quiet)
            return PendingIntent.getBroadcast(context, data.hashCode(), i, PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE)
        }

        fun seenIntent(context: Context, ids: Array<String>): PendingIntent =
            PendingIntent.getBroadcast(context, ids.contentHashCode(), Intent(context, ShadeReceiver::class.java)
                .setData("dana-shade://seen/${android.net.Uri.encode(ids.joinToString(","))}".toUri())
                .putExtra(EXTRA_IDS, ids), PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE)
    }
}

/** Tells the server what was handled in the shade: at once, and again when it was out of reach (given up after about a day). */
class ShadeWorker(appContext: Context, params: WorkerParameters) : CoroutineWorker(appContext, params) {
    override suspend fun doWork(): Result {
        val ids = inputData.getStringArray(IDS)
        val sent = if (ids != null) see(applicationContext, ids.toList())
            else ShadeAct(inputData.getString(ID) ?: return Result.failure(), inputData.getString(ACTION) ?: return Result.failure()).let { act ->
                send(applicationContext, act).also { if (it is Outcome.Answered && it.refused) Shade.refused(applicationContext, act) }
            }
        return when {
            sent !is Outcome.Later -> Result.success()
            runAttemptCount < MAX_ATTEMPTS -> Result.retry()
            else -> Result.failure()
        }
    }

    private sealed interface Outcome {
        /** The server took it, or [refused] it for good: [words] say which. */
        data class Answered(val words: String, val refused: Boolean = false) : Outcome
        data object Later : Outcome
    }

    companion object {
        private const val TAG = "ShadeWorker"
        private const val ID = "id"
        private const val ACTION = "action"
        private const val IDS = "ids"
        private const val IMMEDIATE_TIMEOUT_MS = 6_000L
        private const val MAX_ATTEMPTS = 50
        /** What WorkManager keeps of one input is 10 KB. */
        private const val MAX_IDS = 200

        private suspend fun send(context: Context, act: ShadeAct): Outcome = attempt {
            ServerConfig.load(context).api().now.act(act.id, act.action).message
        }

        private suspend fun see(context: Context, ids: List<String>): Outcome = attempt {
            ServerConfig.load(context).api().now.seenGoodToKnow(ids)
            ""
        }

        private suspend fun attempt(call: suspend () -> String): Outcome = try {
            val words = call()
            LiveRefresh.ping("shade")
            Outcome.Answered(words)
        } catch (e: CancellationException) {
            throw e
        } catch (e: ApiException) {
            if (TaskActionQueue.isRetryable(e.code)) Outcome.Later else { LiveRefresh.ping("shade"); Outcome.Answered(e.message.orEmpty(), refused = true) }
        } catch (e: Exception) {
            Log.w(TAG, "Not delivered: ${e.javaClass.simpleName}")
            Outcome.Later
        }

        /** Try [act] now, else keep it for later; the words to show. */
        suspend fun now(context: Context, act: ShadeAct): String =
            when (val done = withTimeoutOrNull(IMMEDIATE_TIMEOUT_MS) { send(context, act) } ?: Outcome.Later) {
                is Outcome.Answered -> { if (done.refused) Shade.refused(context, act); done.words }
                Outcome.Later -> { start(context, act); context.getString(R.string.toast_answer_waits) }
            }

        fun start(context: Context, act: ShadeAct) = enqueue(context, "shade-${act.id}-${act.action}", workDataOf(ID to act.id, ACTION to act.action))

        fun seen(context: Context, ids: Array<String>) = enqueue(context, "shade-seen-${ids.contentHashCode()}", workDataOf(IDS to ids.take(MAX_IDS).toTypedArray()))

        private fun enqueue(context: Context, name: String, data: androidx.work.Data) {
            val request = OneTimeWorkRequestBuilder<ShadeWorker>().setInputData(data)
                .setConstraints(Constraints.Builder().setRequiredNetworkType(NetworkType.CONNECTED).build())
                .setBackoffCriteria(BackoffPolicy.LINEAR, 1, TimeUnit.MINUTES).build()
            WorkManager.getInstance(context).enqueueUniqueWork(name, ExistingWorkPolicy.REPLACE, request)
        }
    }
}
