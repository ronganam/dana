package io.github.ronganam.dana.wear.moment

import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.media.AudioAttributes
import android.net.Uri
import android.os.Handler
import android.os.Looper
import android.os.VibrationEffect
import android.os.Vibrator
import android.util.Log
import androidx.core.app.NotificationCompat
import androidx.core.net.toUri
import io.github.ronganam.dana.protocol.WatchAnswer
import io.github.ronganam.dana.protocol.WatchMoment
import io.github.ronganam.dana.wear.MainActivity
import io.github.ronganam.dana.wear.R
import io.github.ronganam.dana.wear.data.PhoneHandoff
import io.github.ronganam.dana.wear.live.AnswerState
import io.github.ronganam.dana.wear.live.ApprovalAlert
import io.github.ronganam.dana.wear.live.WaitingModel
import io.github.ronganam.dana.wear.live.WatchWaiting
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.launch

/** The pure rules of [WatchMoments]. */
object MomentRule {
    /** Whether [incoming] is shown: it is about something, its time isn't over, and it is not older than the one there ([had]). */
    fun shows(had: WatchMoment?, incoming: WatchMoment, nowMs: Long): Boolean =
        incoming.id.isNotBlank() && incoming.title.isNotBlank() && (incoming.until == 0L || incoming.until > nowMs) && (had == null || incoming.at > had.at)

    /** The cards still to be answered after the one of [done], the one that waits longest first; [answers]: what was pressed already. */
    fun waiting(cards: Map<String, WatchMoment>, done: String, answers: Map<String, AnswerState>, nowMs: Long): List<WatchMoment> =
        cards.values.filter { m ->
            val a = answers[WaitingModel.momentKey(m)]
            m.id != done && (m.until == 0L || m.until > nowMs) && a !is AnswerState.Done && a != AnswerState.Sending
        }.sortedBy { it.at }

    /** All a notification says of [m]: every word a button would send stands over the buttons (each in its own direction). */
    fun words(m: WatchMoment): String {
        val worded = m.options.filter { it.text.isNotBlank() }
        return (listOf(m.kicker, m.text) + worded.map { if (worded.size == 1) it.text else "${it.label}: \u2068${it.text}\u2069" }).filter { it.isNotBlank() }.joinToString("\n")
    }
}

/**
 * The cards that are answered with one press (docs/wear.md → "Cards"): a soft buzz, and [MomentActivity] is what the
 * raised wrist shows; one that cannot wait a minute ([WatchMoment.full]) lights the screen, with a buzz that is felt. A
 * notification with the same buttons stands in when another of Dana's screens is being used, or Android doesn't let the
 * card open.
 */
object WatchMoments {
    private const val TAG = "WatchMoments"
    private const val CHANNEL = "dana_moment"
    /** The same for all of them, apart by their tag. */
    private const val NOTIFICATION_ID = 7700
    private val SOFT = longArrayOf(0, 60)
    private val BUZZ = longArrayOf(0, 180, 120, 180)
    /** The screen has come up by then, or it won't. */
    private const val SCREEN_MS = 1_500L
    private const val SENT_MS = 8_000L
    private val scope = CoroutineScope(SupervisorJob() + Dispatchers.Main.immediate)

    private val main by lazy { Handler(Looper.getMainLooper()) }
    private val _cards = MutableStateFlow<Map<String, WatchMoment>>(emptyMap())
    /** What is not answered yet, by id. */
    val cards: StateFlow<Map<String, WatchMoment>> = _cards.asStateFlow()
    /** The id [MomentActivity] shows. */
    private var onScreen: String? = null

    fun said(context: Context, m: WatchMoment) = main.post {
        val app = context.applicationContext
        if (!MomentRule.shows(_cards.value[m.id], m, System.currentTimeMillis())) return@post
        put(app, m)
        // It is being read: what it says changes under the eyes.
        if (onScreen == m.id) return@post
        // Nothing opens over what is being said or answered.
        if (!m.full && (onScreen != null || ApprovalAlert.onScreen)) return@post notify(app, m, alert = m.buzz)
        if (m.buzz && (m.full || !quiet(app))) buzz(app, if (m.full) BUZZ else SOFT)
        runCatching { app.startActivity(MomentActivity.intent(app, m)) }.onFailure { Log.w(TAG, "Couldn't open the card", it) }
        main.postDelayed({ if (onScreen != m.id && _cards.value[m.id] == m) notify(app, m, alert = false) }, SCREEN_MS)
    }.let { }

    /** The card [id] was answered, or is over. */
    fun over(context: Context, id: String) = main.post {
        _cards.value = _cards.value - id
        cancel(context, id)
    }.let { }

    /** [m] came on the screen (from its notification, perhaps in a new process): the notification has done its part. */
    internal fun opened(context: Context, m: WatchMoment) {
        onScreen = m.id
        val had = _cards.value[m.id]
        if (had == null || had.at < m.at) put(context.applicationContext, m)
        cancel(context, m.id)
    }

    /** It left the screen; [done]: put away, so not shown again (what still waits is in Needs you). */
    internal fun closed(id: String, done: Boolean) {
        if (onScreen == id) onScreen = null
        if (done) _cards.value = _cards.value - id
    }

    /** Pressed on the notification, by the key of the answer: how it went is said there too. */
    private val pressed = HashMap<String, WatchMoment>()

    /** A button of [m]'s notification. */
    internal fun press(context: Context, m: WatchMoment, action: String, step: Int, sent: () -> Unit) {
        val app = context.applicationContext
        // The notification may be older than this process.
        if (_cards.value[m.id] == null) put(app, m)
        cancel(app, m.id)
        val link = m.options.getOrNull(step)?.phone.orEmpty()
        if (action == WatchAnswer.OPTION && link.isNotBlank()) {
            scope.launch {
                if (PhoneHandoff.openLink(app, link)) over(app, m.id) else notify(app, m, alert = false, error = app.getString(R.string.phone_not_reachable))
                sent()
            }
            return
        }
        pressed[WaitingModel.momentKey(m)] = m
        WatchWaiting.answerMoment(app, m, action, step)
        // The answer is on its way to the phone: the process stays until it is there.
        main.postDelayed(sent, SENT_MS)
    }

    /** How the answer [key] is doing. */
    fun onAnswer(context: Context, key: String, state: AnswerState) {
        if (state == AnswerState.Sending) return
        val m = pressed.remove(key) ?: return
        if (state is AnswerState.Failed) notify(context.applicationContext, m, alert = true, error = state.error) else over(context, m.id)
    }

    private fun put(app: Context, m: WatchMoment) {
        _cards.value = _cards.value + (m.id to m)
        if (m.until > 0) main.postDelayed({ if (_cards.value[m.id] == m) over(app, m.id) }, (m.until - System.currentTimeMillis()).coerceAtLeast(0))
    }

    private fun cancel(context: Context, id: String) = context.getSystemService(NotificationManager::class.java)?.cancel(id, NOTIFICATION_ID)

    /** Do not disturb, theatre or bedtime mode: only what cannot wait is felt. */
    private fun quiet(app: Context): Boolean =
        (app.getSystemService(NotificationManager::class.java)?.currentInterruptionFilter ?: 0) > NotificationManager.INTERRUPTION_FILTER_ALL

    /** As an alarm: Android lets nothing else vibrate from the background. */
    private fun buzz(app: Context, pattern: LongArray) {
        @Suppress("DEPRECATION")
        runCatching {
            app.getSystemService(Vibrator::class.java)?.vibrate(VibrationEffect.createWaveform(pattern, -1), AudioAttributes.Builder()
                .setUsage(AudioAttributes.USAGE_ALARM).setContentType(AudioAttributes.CONTENT_TYPE_SONIFICATION).build())
        }.onFailure { Log.w(TAG, "Couldn't vibrate", it) }
    }

    /** [error]: why the last press did nothing. */
    private fun notify(app: Context, m: WatchMoment, alert: Boolean, error: String = "") {
        val nm = app.getSystemService(NotificationManager::class.java) ?: return
        nm.createNotificationChannel(
            NotificationChannel(CHANNEL, app.getString(R.string.channel_moment), NotificationManager.IMPORTANCE_HIGH).apply {
                description = app.getString(R.string.channel_moment_description)
                enableVibration(true)
                vibrationPattern = SOFT
                setSound(null, null)
            }
        )
        val card = PendingIntent.getActivity(
            app, m.id.hashCode(), MomentActivity.intent(app, m), PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE
        )
        val b = NotificationCompat.Builder(app, CHANNEL)
            .setSmallIcon(R.drawable.ic_launcher_monochrome)
            .setContentTitle(m.title)
            .setContentText(error.ifBlank { m.kicker.ifBlank { m.text } })
            .setStyle(NotificationCompat.BigTextStyle().bigText(listOf(error, MomentRule.words(m)).filter { it.isNotBlank() }.joinToString("\n")))
            .setCategory(NotificationCompat.CATEGORY_REMINDER)
            .setPriority(NotificationCompat.PRIORITY_HIGH)
            .setContentIntent(card)
            .setLocalOnly(true)
            .setAutoCancel(true)
            .setSilent(!alert)
        m.options.forEachIndexed { i, o -> b.addAction(0, o.label, MomentReceiver.intent(app, m, WatchAnswer.OPTION, i)) }
        if (m.no.isNotBlank()) b.addAction(0, m.no, MomentReceiver.intent(app, m, WatchAnswer.NO, 0))
        m.talk?.let { b.addAction(0, app.getString(R.string.moment_talk), PendingIntent.getActivity(app, "${m.id}/talk".hashCode(), MainActivity.talkIntent(app, it)
            .setData("dana-card://talk/${Uri.encode(m.id)}".toUri()), PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE)) }
        if (m.until > 0) b.setTimeoutAfter((m.until - System.currentTimeMillis()).coerceAtLeast(1))
        try {
            // One that tells something new is a new one to the system, not a quiet change of the last.
            if (alert) nm.cancel(m.id, NOTIFICATION_ID)
            nm.notify(m.id, NOTIFICATION_ID, b.build())
        } catch (e: SecurityException) {
            Log.w(TAG, "Notification permission missing", e)
        }
    }
}

/** A button on a card's notification. The card comes with it, so it works in a new process too. */
class MomentReceiver : BroadcastReceiver() {
    override fun onReceive(context: Context, intent: Intent) {
        val m = intent.getStringExtra(CARD)?.let(WatchMoment::decode) ?: return
        val pending = goAsync()
        WatchMoments.press(context, m, intent.getStringExtra(ACTION).orEmpty(), intent.getIntExtra(STEP, 0)) { pending.finish() }
    }

    companion object {
        private const val CARD = "card"
        private const val ACTION = "action"
        private const val STEP = "step"

        fun intent(context: Context, m: WatchMoment, action: String, step: Int): PendingIntent = PendingIntent.getBroadcast(
            context, 0, Intent(context, MomentReceiver::class.java).setData("dana-card://$action/${Uri.encode(m.id)}/$step".toUri())
                .putExtra(CARD, m.encode()).putExtra(ACTION, action).putExtra(STEP, step),
            PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE
        )
    }
}
