package io.github.ronganam.dana.push

import android.app.KeyguardManager
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.net.Uri
import android.os.Build
import android.os.Bundle
import android.util.Log
import android.widget.Toast
import androidx.core.app.NotificationCompat
import androidx.work.BackoffPolicy
import androidx.work.Constraints
import androidx.work.CoroutineWorker
import androidx.work.ExistingWorkPolicy
import androidx.work.NetworkType
import androidx.work.OneTimeWorkRequestBuilder
import androidx.work.WorkManager
import androidx.work.WorkerParameters
import androidx.work.workDataOf
import io.github.ronganam.dana.DanaWidgets
import io.github.ronganam.dana.R
import io.github.ronganam.dana.data.models.NowPayload
import io.github.ronganam.dana.data.network.ApiException
import io.github.ronganam.dana.data.network.IdeasApi
import io.github.ronganam.dana.data.network.ServerConfig
import io.github.ronganam.dana.data.network.long
import io.github.ronganam.dana.data.network.text
import io.github.ronganam.dana.data.sync.LiveRefresh
import io.github.ronganam.dana.data.sync.TaskActionQueue
import io.github.ronganam.dana.data.wear.WearMoments
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.booleanOrNull
import java.net.ConnectException
import java.net.UnknownHostException
import java.util.concurrent.TimeUnit

/** What one look came up with (a `notify` event with `channel: "ideas"`; server docs/looks.md). */
data class IdeasPush(val title: String, val text: String, val open: String, val ideas: List<One>, val full: String = "") {
    /** The idea that can't wait: it lights the watch, or stands on the phone's whole screen ([IdeaAlert]). */
    val loud: One? get() = ideas.firstOrNull { it.id == full }

    /** [step]: its first step, when the server says all of it fits a notification. */
    data class One(val id: String, val title: String, val why: String, val step: Step? = null)

    data class Step(val n: Int, val button: String, val title: String, val body: String, val sends: Boolean)

    /** The only idea; null when there are several. */
    val one: One? get() = ideas.singleOrNull()

    /** The step the notification's button does: only one whose every word stands above the button. */
    val step: Step? get() = one?.step?.takeIf { rows(words(it)) <= LINES }

    /** The expanded notification: why, then the step's words. Those come first: without room for both, why is left out. */
    val expanded: String
        get() {
            val idea = one ?: return text
            val s = step ?: return idea.why
            val all = listOf(idea.why, words(s)).filter { it.isNotBlank() }.joinToString("\n\n")
            return if (rows(all) <= LINES) all else words(s)
        }

    companion object {
        const val CHANNEL = "ideas"
        /** The one Android opens a whole screen from ([IdeaAlert]). */
        const val CHANNEL_FULL = "ideas_full"
        /** What an expanded notification shows whole above its buttons: lines of about this many characters. */
        private const val LINES = 9
        private const val LINE_CHARS = 40

        private fun words(s: Step) = listOf(s.title, s.body).filter { it.isNotBlank() }.joinToString("\n")

        private fun rows(text: String) = text.lines().sumOf { maxOf(1, (it.length + LINE_CHARS - 1) / LINE_CHARS) }

        /** Null when the event is about something else, or names no idea. */
        fun from(d: JsonObject): IdeasPush? {
            if (d.text("channel") != CHANNEL) return null
            val ideas = (d["ideas"] as? JsonArray).orEmpty().mapNotNull { x ->
                val o = x as? JsonObject ?: return@mapNotNull null
                val id = o.text("id")?.takeIf { it.isNotBlank() } ?: return@mapNotNull null
                One(id, o.text("title").orEmpty(), o.text("why").orEmpty(), (o["step"] as? JsonObject)?.let { s ->
                    val button = s.text("button")?.takeIf { it.isNotBlank() } ?: return@let null
                    Step(s.long("n")?.toInt() ?: 0, button, s.text("title").orEmpty(), s.text("body").orEmpty(),
                        // Not said: taken as one that sends, so it asks for the unlock.
                        (s["sends"] as? JsonPrimitive)?.booleanOrNull ?: true)
                })
            }
            if (ideas.isEmpty()) return null
            return IdeasPush(d.text("title").orEmpty(), d.text("text").orEmpty(), d.text("open").orEmpty(), ideas, d.text("full").orEmpty())
        }
    }
}

/**
 * "Dana suggests": one notification, of the last look (a new one takes its place), on a channel of its own: it is in
 * neither group of the shade. It goes when every idea on it was answered or passed, wherever ([inStep]).
 */
object IdeasShade {
    private const val TAG = "ideas"
    private const val LOG = "IdeasShade"
    private const val EXTRA_IDS = "dana.ideas"
    private const val EXTRA_AT = "dana.ideas_at"

    private fun channel(context: Context) {
        val nm = Shade.manager(context)
        if (nm.getNotificationChannel(IdeasPush.CHANNEL_FULL) == null) {
            nm.createNotificationChannel(NotificationChannel(IdeasPush.CHANNEL, context.getString(R.string.dana_suggests), NotificationManager.IMPORTANCE_DEFAULT)
                .apply { description = context.getString(R.string.channel_ideas_description) })
            nm.createNotificationChannel(NotificationChannel(IdeasPush.CHANNEL_FULL, context.getString(R.string.channel_ideas_full), NotificationManager.IMPORTANCE_HIGH)
                .apply { description = context.getString(R.string.channel_ideas_full_description) })
        }
    }

    /** [say]: the id of what Dana said, counted as opened when it is. [onWatch]: the watch has its own card of it, not a copy of this. [screen]: opened over everything with it. */
    fun show(context: Context, push: IdeasPush, say: String?, onWatch: Boolean = false, screen: PendingIntent? = null) {
        channel(context)
        val open = push.open.ifBlank { push.one?.let { "/ideas/${it.id}" } ?: "/ideas" }
        val b = builder(context, push.ideas.map { it.id }, open, say, if (screen != null) IdeasPush.CHANNEL_FULL else IdeasPush.CHANNEL).setLocalOnly(onWatch)
        if (screen != null) b.setFullScreenIntent(screen, true)
        val one = push.one
        if (one != null) {
            b.setSubText(context.getString(R.string.idea_one)).setContentTitle(one.title.ifBlank { push.title })
                .setContentText(one.why.ifBlank { push.expanded }).setStyle(NotificationCompat.BigTextStyle().bigText(push.expanded))
            push.step?.let { s ->
                b.addAction(NotificationCompat.Action.Builder(0, s.button, IdeaReceiver.intent(context, one, IdeaWorker.DO, s.n, say))
                    .setShowsUserInterface(false).setAuthenticationRequired(s.sends).build())
            }
            b.addAction(0, context.getString(R.string.idea_later), IdeaReceiver.intent(context, one, IdeaWorker.LATER, 0, say))
            b.addAction(0, context.getString(R.string.idea_no), IdeaReceiver.intent(context, one, IdeaWorker.NO, 0, say))
        } else {
            val style = NotificationCompat.InboxStyle()
            push.ideas.forEach { style.addLine(it.title) }
            b.setContentTitle(push.title).setContentText(push.ideas.joinToString(" · ") { it.title }).setStyle(style)
        }
        post(context, b)
    }

    /** The step was not done, or nobody knows: why, in its place; a tap opens the idea. */
    fun notDone(context: Context, id: String, title: String, why: String) {
        channel(context)
        post(context, builder(context, listOf(id), "/ideas/$id", null).setContentTitle(title).setContentText(why)
            .setStyle(NotificationCompat.BigTextStyle().bigText(why)))
    }

    private fun builder(context: Context, ids: List<String>, open: String, say: String?, channel: String = IdeasPush.CHANNEL): NotificationCompat.Builder {
        val tap = LiveActivities.openIntent(context, LiveActivities.inApp(open) ?: LiveActivities.Open.Screen("ideas"))
        if (tap.data == null) tap.data = Uri.Builder().scheme("dana-idea").authority("tap").appendPath(open).build()
        if (say != null) tap.putExtra(EXTRA_SAY_OPENED, say)
        return Shade.builder(context, channel).setAutoCancel(true).setCategory(NotificationCompat.CATEGORY_RECOMMENDATION)
            .addExtras(Bundle().apply { putStringArray(EXTRA_IDS, ids.toTypedArray()); putLong(EXTRA_AT, System.currentTimeMillis()) })
            .setContentIntent(PendingIntent.getActivity(context, TAG.hashCode(), tap, PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE))
    }

    private fun post(context: Context, b: NotificationCompat.Builder) = try {
        Shade.manager(context).notify(TAG, 1, b.build())
    } catch (e: SecurityException) {
        Log.w(LOG, "No notification permission", e)
    }

    fun cancel(context: Context, ids: Collection<String>) {
        Shade.manager(context).cancel(TAG, 1)
        ids.forEach { WearMoments.over(context, WearMoments.IDEA + it) }
        IdeaAlert.over()
    }

    /** [day] was asked for at [askedAt]: the notification goes when the day lists none of its ideas any more. */
    fun inStep(context: Context, day: NowPayload, askedAt: Long) {
        val line = day.line ?: return
        val open = line.ideas?.items.orEmpty().map { it.id }
        dropWhen(context) { ids, at -> settled(ids, at, open, askedAt) }
    }

    /** The user looked at [ids] in the app. */
    fun looked(context: Context, ids: Collection<String>) = dropWhen(context) { shown, _ -> shown.all { it in ids } }

    /** Whether the notification of [ids], shown [at], has nothing left to say; one shown after [askedAt] is not in that answer yet. */
    fun settled(ids: List<String>, at: Long, open: Collection<String>, askedAt: Long): Boolean = at < askedAt && ids.none { it in open }

    private fun dropWhen(context: Context, gone: (List<String>, Long) -> Boolean) {
        try {
            val shown = Shade.manager(context).activeNotifications.firstOrNull { it.tag == TAG } ?: return
            val e = shown.notification.extras
            val ids = e.getStringArray(EXTRA_IDS)?.toList().orEmpty()
            if (gone(ids, e.getLong(EXTRA_AT))) cancel(context, ids)
        } catch (e: RuntimeException) {
            Log.w(LOG, "Couldn't read the shade", e)
        }
    }
}

/** The step's button, "Later" and "No" on the one idea of a notification. It goes at once and [IdeaWorker] asks the server. */
class IdeaReceiver : BroadcastReceiver() {
    override fun onReceive(context: Context, intent: Intent) {
        val uri = intent.data ?: return
        val id = uri.getQueryParameter("id") ?: return
        val app = context.applicationContext
        // Before Android 12 a button cannot ask for the unlock itself.
        if (uri.authority == IdeaWorker.DO && Build.VERSION.SDK_INT < Build.VERSION_CODES.S &&
            app.getSystemService(KeyguardManager::class.java)?.isDeviceLocked == true) return
        IdeasShade.cancel(app, listOf(id))
        intent.getStringExtra(EXTRA_SAY)?.let { SayAnswers.opened(app, it) }
        IdeaWorker.start(app, id, uri.authority.orEmpty(), uri.getQueryParameter("step")?.toIntOrNull() ?: 0, intent.getStringExtra(EXTRA_TITLE).orEmpty())
    }

    companion object {
        private const val EXTRA_TITLE = "title"
        private const val EXTRA_SAY = "say"

        /** Its data names the idea, the button and the step, so an older notification's button never does a newer idea. */
        fun intent(context: Context, idea: IdeasPush.One, action: String, step: Int, say: String?): PendingIntent {
            val uri = Uri.Builder().scheme("dana-idea").authority(action).appendQueryParameter("id", idea.id).appendQueryParameter("step", "$step").build()
            return PendingIntent.getBroadcast(context, 0, Intent(context, IdeaReceiver::class.java).setData(uri)
                .putExtra(EXTRA_TITLE, idea.title).putExtra(EXTRA_SAY, say), PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE)
        }
    }
}

/**
 * Tells the server what was tapped. A step is done once: a run that was cut off is not started over, it says that nobody
 * knows. "Later" (tomorrow morning, the server's own choice) and "No" are tried again while the server is out of reach.
 */
class IdeaWorker(appContext: Context, params: WorkerParameters) : CoroutineWorker(appContext, params) {
    override suspend fun doWork(): Result {
        val app = applicationContext
        val id = inputData.getString(ID) ?: return Result.failure()
        val action = inputData.getString(ACTION) ?: return Result.failure()
        val title = inputData.getString(TITLE).orEmpty()
        val doing = action == DO
        if (doing && runAttemptCount > 0) return notDone(id, title, app.getString(R.string.idea_no_word))
        try {
            val args = if (doing) IdeasApi.doArgs(inputData.getInt(STEP, 0), null, SURFACE) else JsonObject(emptyMap())
            val words = ServerConfig.load(app).api().ideas.act(id, action, args).message
            if (words.isNotBlank()) withContext(Dispatchers.Main) { Toast.makeText(app, words, Toast.LENGTH_SHORT).show() }
        } catch (e: CancellationException) {
            throw e
        } catch (e: Exception) {
            Log.w(LOG, "$action: ${e.javaClass.simpleName}")
            val refused = e is ApiException && !TaskActionQueue.isRetryable(e.code)
            if (doing) return notDone(id, title, when {
                e is ConnectException || e is UnknownHostException -> app.getString(R.string.idea_unreachable)
                e is ApiException && !e.message.isNullOrBlank() -> e.message.orEmpty()
                else -> app.getString(R.string.idea_no_word)
            })
            // Refused: it was settled elsewhere already.
            if (!refused && runAttemptCount < MAX_ATTEMPTS) return Result.retry()
        }
        changed(app)
        return Result.success()
    }

    private fun notDone(id: String, title: String, why: String): Result {
        IdeasShade.notDone(applicationContext, id, title, why)
        changed(applicationContext)
        return Result.success()
    }

    companion object {
        /** The actions of its card (`POST /api/now/act`). */
        const val DO = "do"
        const val LATER = "later"
        const val NO = "no"
        private const val LOG = "IdeaWorker"
        /** Where it was tapped, for What Dana did (the server's surfaces). */
        private const val SURFACE = "notification"
        private const val ID = "id"
        private const val ACTION = "action"
        private const val STEP = "step"
        private const val TITLE = "title"
        private const val MAX_ATTEMPTS = 50

        /** The app, the widgets and the watch follow. */
        private fun changed(context: Context) {
            LiveRefresh.ping("ideas")
            DanaWidgets.refresh(context)
        }

        /** A second press on the same idea while one runs does nothing. */
        fun start(context: Context, id: String, action: String, step: Int, title: String) {
            val request = OneTimeWorkRequestBuilder<IdeaWorker>()
                .setInputData(workDataOf(ID to id, ACTION to action, STEP to step, TITLE to title))
                .setBackoffCriteria(BackoffPolicy.LINEAR, 1, TimeUnit.MINUTES)
            // A step the user waits for says at once that Dana is out of reach.
            if (action != DO) request.setConstraints(Constraints.Builder().setRequiredNetworkType(NetworkType.CONNECTED).build())
            WorkManager.getInstance(context).enqueueUniqueWork("idea-$id", ExistingWorkPolicy.KEEP, request.build())
        }
    }
}
