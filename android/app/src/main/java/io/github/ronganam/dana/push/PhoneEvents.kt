package io.github.ronganam.dana.push

import io.github.ronganam.dana.data.network.ServerConfig
import io.github.ronganam.dana.data.sync.LiveRefresh
import io.github.ronganam.dana.data.wear.WearMoments
import android.app.NotificationManager
import android.app.PendingIntent
import android.content.Context
import android.util.Log
import androidx.core.app.NotificationCompat
import io.github.ronganam.dana.NotificationActionReceiver
import io.github.ronganam.dana.NotificationAlertReceiver
import io.github.ronganam.dana.ReminderReceiver
import io.github.ronganam.dana.SuggestionsReceiver
import kotlinx.coroutines.currentCoroutineContext
import kotlinx.coroutines.ensureActive
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock
import io.github.ronganam.dana.data.network.PeopleApi
import io.github.ronganam.dana.data.network.PushRegistered
import io.github.ronganam.dana.data.network.long
import io.github.ronganam.dana.data.network.text
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.contentOrNull
import androidx.core.content.edit
import io.github.ronganam.dana.R

/**
 * Direct push from the server (replaces the Home Assistant companion route).
 *
 * The server stores each event in a numbered outbox and wakes the phone with
 * a ping carrying only the number and type (phone flavor: a UnifiedPush
 * message through the distributor app, `DanaUnifiedPushService`, or in a
 * build with your own Firebase project an FCM data message,
 * `DanaMessagingService`; both run [PushPing]). [catchUp] then fetches every
 * event after the last one handled — with this app's token, so no content
 * goes through the push service — and shows it. It also runs on app start and in the hourly sync, so
 * a lost ping only delays an event; the server drops expired ones (an old
 * urgent alert never pops up late).
 */
object PhoneEvents {
    private const val TAG = "PhoneEvents"
    private const val KEY_SEQ = "push_last_seq"
    private const val KEY_TRANSPORT = "push_transport"
    private const val KEY_ADDRESS = "push_address"
    private const val KEY_REGISTERED_AT = "push_registered_at"
    private const val KEY_LAST_PING = "push_last_ping_at"
    private const val KEY_PROBLEM = "push_problem"
    private const val KEY_AUTO_REGISTER_AT = "push_auto_register_at"
    /** Send the token / endpoint again regularly so the server's copy never goes stale. */
    private const val REFRESH_MS = 7L * 24 * 3600 * 1000
    private val lock = Mutex()
    /** Events that change what Now / Notifications show (they refresh when one arrives). */
    private val REFRESHING = setOf("alert", "suggestions", "reminder", "reminder_clear", "briefing", "context_card", "browser", "notify_clear", "shade")

    private fun configured(context: Context): Boolean = ServerConfig.load(context).isConfigured

    /** Registered for [transport] within the last week (else the sync registers again). */
    fun isRegistered(context: Context, transport: PushTransport): Boolean {
        val prefs = ServerConfig.prefs(context)
        return prefs.contains(KEY_ADDRESS) && prefs.getString(KEY_TRANSPORT, null) == transport.wire &&
            System.currentTimeMillis() - prefs.getLong(KEY_REGISTERED_AT, 0) < REFRESH_MS
    }

    /**
     * Send this phone's push address to the server: an FCM token or a
     * UnifiedPush endpoint (on start and whenever it changes). A refusal
     * (the server has no FCM key, an endpoint it won't call) is kept as the
     * [problem] Settings → Push shows. Then it catches up, unless [fetchAfter]
     * is false (a registration [catchUp] itself asked for: no fetch loop).
     */
    suspend fun register(context: Context, transport: PushTransport, address: String, fetchAfter: Boolean = true) {
        if (!configured(context)) return
        val prefs = ServerConfig.prefs(context)
        try {
            val version = context.packageManager.getPackageInfo(context.packageName, 0).versionName.orEmpty()
            when (val res = ServerConfig.load(context).api().devices.registerPush(transport.wire, address, version)) {
                is PushRegistered.Ok -> {
                    prefs.edit {
                        putString(KEY_TRANSPORT, transport.wire); putString(KEY_ADDRESS, address)
                        putLong(KEY_REGISTERED_AT, System.currentTimeMillis()); remove(KEY_PROBLEM)
                    }
                    // A fresh install starts from now instead of replaying old events.
                    if (!prefs.contains(KEY_SEQ)) prefs.edit { putLong(KEY_SEQ, res.latestSeq) }
                    Log.i(TAG, "Registered for push over ${transport.wire} (latest ${res.latestSeq})")
                }
                is PushRegistered.Refused -> {
                    setProblem(context, res.detail.ifBlank { "The server refused push (${res.error.ifBlank { "HTTP ${res.code}" }})." })
                    Log.w(TAG, "Push registration refused: ${res.code} ${res.error}")
                }
            }
        } catch (e: Exception) {
            Log.w(TAG, "Push registration failed", e)
        }
        if (fetchAfter) catchUp(context)
    }

    /**
     * Whether an automatic registration may go now (and it is noted): at most
     * one per [RegistrationGate.MIN_INTERVAL_MS], the time kept across restarts.
     * App start and Settings → Push register regardless.
     */
    @Synchronized
    fun mayRegisterAgain(context: Context): Boolean {
        val prefs = ServerConfig.prefs(context)
        return RegistrationGate(System::currentTimeMillis, { prefs.getLong(KEY_AUTO_REGISTER_AT, 0) },
            { at -> prefs.edit(commit = true) { putLong(KEY_AUTO_REGISTER_AT, at) } }).tryAcquire()
    }

    /** The registration is gone (the distributor dropped it): register again when possible. */
    fun forget(context: Context) {
        ServerConfig.prefs(context).edit { remove(KEY_ADDRESS) }
    }

    fun noteLastPing(context: Context, at: Long) {
        ServerConfig.prefs(context).edit { putLong(KEY_LAST_PING, at) }
    }

    /** When the last ping came (epoch ms); 0 = never. */
    fun lastPingAt(context: Context): Long = ServerConfig.prefs(context).getLong(KEY_LAST_PING, 0)

    /** Why push isn't working, for Settings → Push (null: nothing known). */
    fun problem(context: Context): String? = ServerConfig.prefs(context).getString(KEY_PROBLEM, null)

    fun setProblem(context: Context, problem: String?) {
        ServerConfig.prefs(context).edit { if (problem == null) remove(KEY_PROBLEM) else putString(KEY_PROBLEM, problem) }
    }

    /** Fetch and show everything newer than the last handled event, then what an expired one would have said ([Shade.sync]). */
    suspend fun catchUp(context: Context) {
        fetch(context)
        if (configured(context) && ServerConfig.prefs(context).contains(KEY_SEQ)) Shade.sync(context)
    }

    private suspend fun fetch(context: Context) {
        if (!configured(context)) return
        val prefs = ServerConfig.prefs(context)
        if (!prefs.contains(KEY_SEQ)) return  // not registered yet
        lock.withLock {
            val api = ServerConfig.load(context).api()
            var askedToRegister = false
            repeat(5) {  // at most 5 pages of 50
                val after = prefs.getLong(KEY_SEQ, 0)
                val res = try {
                    api.devices.phoneEvents(after)
                } catch (e: Exception) {
                    currentCoroutineContext().ensureActive()
                    Log.w(TAG, "Couldn't fetch events", e)
                    return
                }
                val latest = res.latest
                // Signed in with a token of no device (set up before pairing): ask to pair again.
                PairAgain.note(context, res.device)
                // The server no longer knows this phone (token dropped, DB restored):
                // register again, otherwise pings would silently stop. Once per fetch
                // and at most every 15 minutes (ensureRegistered's gate), without a
                // fetch of its own: a server that keeps refusing never makes a loop.
                if (!res.registered && !askedToRegister) {
                    askedToRegister = true
                    prefs.edit { remove(KEY_ADDRESS) }
                    Log.w(TAG, "Server forgot this device; registering again (at most every 15 min)")
                    PushSetup.ensureRegistered(context, fetchAfter = false)
                }
                val events = res.events
                if (events.isEmpty()) {
                    // The server's numbering went back (restored database): follow it.
                    if (latest < after) prefs.edit { putLong(KEY_SEQ, latest) }
                    return
                }
                for (ev in events) {
                    try {
                        dispatch(context, ev.type, ev.data, ShadeState.millis(ev.createdAt).takeIf { it > 0 } ?: System.currentTimeMillis())
                    } catch (e: Exception) {
                        // Out of time (the ping's 9 s, a stopped worker): this event and the rest stay for the next run.
                        currentCoroutineContext().ensureActive()
                        Log.e(TAG, "Event ${ev.seq} (${ev.type}) failed", e)
                    }
                    prefs.edit { putLong(KEY_SEQ, ev.seq) }
                }
                if (events.size < 50) return
            }
        }
    }

    /** [at]: when the server made the event (epoch ms). */
    private suspend fun dispatch(context: Context, type: String, d: JsonObject, at: Long) {
        fun s(k: String) = d.text(k)?.takeIf { it.isNotBlank() }
        Log.i(TAG, "Event: $type")
        val lane = Lane.of(d)
        val need = NeedRef.from(d, at)
        // Good to know: the one quiet notification has it (the `shade` event); here only what the app keeps of it.
        val shown = lane != Lane.KNOW
        if (type in REFRESHING || type == "notify" && (lane != Lane.NONE || Say.from(d) != null)) LiveRefresh.ping(type)
        when (type) {
            "alert" -> NotificationAlertReceiver.Alert.from(d)?.let { NotificationAlertReceiver.show(context, it) }
            "suggestions" -> {
                val ids = (d["ids"] as? JsonArray).orEmpty().mapNotNull { (it as? JsonPrimitive)?.contentOrNull }
                if (ids.isNotEmpty() && shown) {
                    val onWatch = WearMoments.offer(context, d, need?.key, buzz = true)
                    SuggestionsReceiver.show(context, ids, s("heading"), "${s("source_type")}:${s("source_id") ?: ids.first()}", need = need, onWatch = onWatch)
                }
            }
            // Every reminder that rang at that moment: on the car's screen while driving, else on the one reminder screen.
            "reminder" -> io.github.ronganam.dana.RingingReminder.fromEvent(d).let { if (!CarReminders.show(context, it, at)) ReminderReceiver.show(context, it, at) }
            "reminder_clear" -> s("task_id")?.let { ReminderReceiver.clear(context, it) }
            "notification_action" -> s("request_id")?.let { NotificationActionReceiver.handle(context, it) }
            // Dana's server is signing in to a bank that texts a code: watch for that SMS (only the id travels).
            "otp_request" -> s("request_id")?.let { io.github.ronganam.dana.data.money.MoneyCodes.handle(context, it) }
            // Several things at once are one notification each, with one sound.
            "notify" -> IdeasPush.from(d)?.let { push ->
                val busy = SuggestionsReceiver.busy(context)
                ideas(context, push, Say.from(d), busy, onWatch = WearMoments.offer(context, if (busy) WearMoments.calm(d) else d, need = null, buzz = true))
            }
                ?: ShadePlan.messages(d).forEachIndexed { i, m -> message(context, m, at, alert = i == 0) }
            // What it was about is settled (the question was answered somewhere).
            "notify_clear" -> s("tag")?.let { (context.getSystemService(Context.NOTIFICATION_SERVICE) as NotificationManager).cancel(it, 1); WearMoments.over(context, it); if (it == IdeasPush.CHANNEL) IdeaAlert.over() }
            // A browser task ended (server docs/browser.md): a notification opening the Browser screen. One that asks
            // or needs the user is already alerting as its Live Update, so it only refreshes.
            "browser" -> if (shown && (s("status") == "done" || s("status") == "failed")) {
                val title = s("title") ?: context.getString(R.string.browser)
                val tag = "browser-" + (s("task_id") ?: "task")
                if (need != null) Shade.need(context, need, title, s("text").orEmpty(), tag, "/browser", alert = true)
                else plain(context, title, s("text").orEmpty(), tag, "/browser")
            }
            // What the user's notifications should be, whole: what needs them and what is good to know.
            "shade" -> ShadeState.from(d)?.let { Shade.apply(context, it) }
            // The shopping list changed (silent): refresh the cache, the widget and the watch.
            "shopping" -> s("list_id")?.let { io.github.ronganam.dana.data.shopping.ShoppingSync.onPush(context, it, d.long("version") ?: 0L) }
            "briefing" -> io.github.ronganam.dana.DanaCards.showBriefing(context, PeopleApi.briefing(d), shown, need)
            "context_card" -> (d["card"] as? JsonObject)?.let { card ->
                io.github.ronganam.dana.DanaCards.showMeetingCard(
                    context, PeopleApi.card(card), s("event_title").orEmpty(), d.long("minutes")?.toInt() ?: 0, shown, need
                )
            }
            // The user's zones changed: the geofences and the zone names follow.
            "zones_changed" -> {
                io.github.ronganam.dana.data.signals.PhoneSignals.zonesChanged(context)
                io.github.ronganam.dana.data.network.Zones.refresh(context)
            }
            // Live activities (every add-on's, the whole list each time): Live Updates.
            "live" -> LiveActivities.show(context, d)
            // Dana's answer nobody saw (approval, pick, error too): the "Dana" conversation notification.
            "dana_reply" -> DanaConversation.show(context, d, at)
            else -> Log.w(TAG, "Unknown event type $type (newer server?)")
        }
    }

    /**
     * What Dana suggests: the day, the widgets and the watch have it with the notification ([onWatch]: the watch shows its card).
     * One that can't wait and is on no watch stands on the whole screen, unless they are [busy] (a call, Do Not Disturb).
     */
    private fun ideas(context: Context, push: IdeasPush, say: Say?, busy: Boolean, onWatch: Boolean) {
        val loud = push.loud?.takeIf { !onWatch && !busy }
        if (loud != null) IdeaAlert.show(context, push, loud, say?.id) else IdeasShade.show(context, push, say?.id, onWatch)
        LiveRefresh.ping("ideas")
        io.github.ronganam.dana.DanaWidgets.refresh(context)
    }

    /** An answer that was not sent, or may not have been: why, in the place of its notification; a tap shows the question. */
    internal fun notSent(context: Context, title: String, words: String, tag: String?) = plain(context, title, words, tag, "/loops")

    /**
     * One message of a `notify` event: something that needs the user ([Shade.need]), or one an older server put in no
     * group (a code to type in, too). A tap opens the path inside Dana it names, else the app; something Dana said unasked
     * ([Say]) counts as opened then. With an answer to send, that has the buttons ([AnswerReceiver]). One with a card for
     * the watch ([WearMoments]) goes there first: the watch shows that, not a copy of this.
     */
    private suspend fun message(context: Context, d: JsonObject, at: Long, alert: Boolean) {
        fun s(k: String) = d.text(k)?.takeIf { it.isNotBlank() }
        val say = Say.from(d)
        val text = s("text").orEmpty()
        val answer = ReadyAnswer.from(d, text)
        val need = NeedRef.from(d, at)
        // "Robin shared their shopping list with you" opens Shopping; several things Dana said at once are on the day.
        val open = s("open") ?: when {
            s("tag")?.startsWith("shopping-invite-") == true -> "/shopping"
            say != null || s("tag")?.startsWith(Say.TAG) == true -> "/"
            else -> ""
        }
        val onWatch = WearMoments.offer(context, d, need?.key, buzz = alert)
        val way = WearMoments.way(d)
        if (need != null) Shade.need(context, need, s("title") ?: "Dana", text, s("tag"), open, alert, answer, say?.id, phone = s("phone").orEmpty(),
            acts = WearMoments.acts(d).ifEmpty { Shade.usualActs(context, need) }, way = way)
        else plain(context, s("title") ?: "Dana", text, s("tag"), open, say, answer, onWatch, way)
    }

    /** A notification that is about nothing on the user's list. Same tag = replace (a redelivered one doesn't stack). */
    private fun plain(context: Context, title: String, text: String, tag: String?, open: String, say: Say? = null, answer: ReadyAnswer? = null,
                      onWatch: Boolean = false, way: WearMoments.Way? = null) {
        val tap = LiveActivities.inApp(open)?.let { LiveActivities.openIntent(context, it) }
            ?: context.packageManager.getLaunchIntentForPackage(context.packageName)
        if (say != null) tap?.putExtra(EXTRA_SAY_OPENED, say.id)
        val number = if (tag != null) 1 else (title + text).hashCode()
        val builder = Shade.builder(context).setContentTitle(title).setAutoCancel(true).setLocalOnly(onWatch)
        if (way != null) builder.addAction(0, way.label, Shade.go(context, tag ?: title, way.place))
        if (text.isNotBlank()) builder.setContentText(text).setStyle(NotificationCompat.BigTextStyle().bigText(text))
        if (tap != null) {
            builder.setContentIntent(PendingIntent.getActivity(context, (tag ?: title).hashCode(), tap,
                PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE))
        }
        if (answer != null) AnswerReceiver.addTo(builder, context, answer, tag, say?.id)
        else say?.answers?.forEach { a -> builder.addAction(0, a.label, SayReceiver.intent(context, say.id, a.answer, tag, number)) }
        Shade.post(context, tag, number, builder.build(), null)
    }
}
