package io.github.ronganam.dana.wear.live

import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.os.Handler
import android.os.Looper
import android.os.PowerManager
import android.os.SystemClock
import android.os.VibrationEffect
import android.os.Vibrator
import android.util.Log
import androidx.core.app.NotificationCompat
import io.github.ronganam.dana.protocol.DanaSnapshot
import io.github.ronganam.dana.protocol.WatchApproval
import io.github.ronganam.dana.wear.R
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow

/**
 * A request made on this watch waits for the owner's OK (the phone says so on
 * `/wear/dana_approval`, also when Dana isn't open here): the watch buzzes. With
 * Dana on the screen the card is already there; otherwise a notification opens it
 * (Needs you, over the watch face when the screen is off) and carries its exact
 * words with the yes and the no. It goes once answered here, on the phone or
 * anywhere. Everything runs on the main thread.
 */
object ApprovalAlert {
    private const val TAG = "ApprovalAlert"
    private const val CHANNEL = "dana_approval"
    private const val NOTIFICATION_ID = 7400
    private val BUZZ = longArrayOf(0, 160, 110, 160)
    /** A snapshot this soon after the question may have been made before it. */
    const val GRACE_MS = 5_000L

    private val main by lazy { Handler(Looper.getMainLooper()) }
    private val _open = MutableStateFlow<WatchApproval?>(null)
    /** The one that waits now; null once answered. */
    val open: StateFlow<WatchApproval?> = _open.asStateFlow()
    private var askedAt = 0L
    private var screens = 0
    /** Whether the newest of Dana's screens has the card on it. */
    private var topShows: () -> Boolean = { false }
    /** The chat gets the reply with the card at the same moment: this long to draw it before the card opens by itself. */
    private const val CHAT_MS = 1_200L
    /** The question whose card was on the screen: Dana opens each by itself once, not on every way back. */
    private var shown: WatchApproval? = null

    fun asked(context: Context, approval: WatchApproval) = main.post {
        val c = context.applicationContext
        if (approval.id.isBlank() || approval == _open.value) return@post
        _open.value = approval
        askedAt = SystemClock.elapsedRealtime()
        WatchWaiting.onAsked(c, approval)
        val lit = c.getSystemService(PowerManager::class.java)?.isInteractive != false
        if (screens > 0 && lit) {
            buzz(c)
            main.postDelayed({
                if (_open.value == approval && screens > 0) { if (topShows()) shown = approval else openCard(c) }
            }, CHAT_MS)
        } else {
            notify(c, approval, alert = true)
            openCard(c)
        }
    }.let { }

    /**
     * The card itself, over the watch face: Wear OS doesn't open a notification's full-screen intent. Android lets
     * it through when Dana is the watch's assistant or was on the screen a moment ago; if not, the notification stays.
     */
    private fun openCard(context: Context) {
        runCatching { context.startActivity(cardIntent(context).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)) }
            .onFailure { Log.w(TAG, "Couldn't open the card", it) }
    }

    private fun cardIntent(context: Context): Intent =
        LiveActivity.intent(context, LiveActivity.WAITING).putExtra(LiveActivity.EXTRA_ASKED, true)

    /**
     * One of Dana's screens came up. [showsIt]: with the card on it, so the notification has done its part;
     * without it, a question not seen yet opens its card.
     */
    fun onScreen(context: Context, showsIt: () -> Boolean) {
        screens++
        topShows = showsIt
        val c = context.applicationContext
        // Not at once: taking the notification away also ends the buzz it is still giving.
        if (showsIt()) {
            shown = _open.value
            main.postDelayed({ if (screens > 0) cancel(c) }, BUZZ.sum() + 1_000)
        } else if (unseen()) openCard(context)
    }

    /** It went away with the card unanswered: the notification keeps it at hand, quietly. */
    fun offScreen(context: Context) {
        screens = (screens - 1).coerceAtLeast(0)
        if (screens > 0) return
        topShows = { false }
        _open.value?.let { notify(context.applicationContext, it, alert = false) }
    }

    /** One of Dana's screens is being used. */
    val onScreen: Boolean get() = screens > 0

    /** One waits whose card wasn't on the screen yet. */
    fun unseen(): Boolean = _open.value.let { it != null && it != shown }

    /** Answered on the chat's own card. */
    fun answeredInChat(context: Context, sessionId: String) {
        if (_open.value?.sessionId == sessionId) close(context)
    }

    /** How an answer given in Needs you or on the notification is doing. */
    fun onAnswer(context: Context, key: String, state: AnswerState) {
        val a = _open.value ?: return
        if (key != WaitingEntry.Approval(a).key) return
        when (state) {
            AnswerState.Sending -> if (screens == 0) notify(context, a, alert = false, sending = true)
            is AnswerState.Done -> close(context)
            is AnswerState.Failed -> if (screens == 0) notify(context, a, alert = true, error = state.error)
        }
    }

    /** The phone's newest list: answered elsewhere, it is no longer on it. */
    fun onSnapshot(context: Context, snapshot: DanaSnapshot) {
        val a = _open.value
        if (a == null) {
            // Asked before this process started: its notification may still be there.
            if (snapshot.approvals.isEmpty()) cancel(context)
            return
        }
        val since = SystemClock.elapsedRealtime() - askedAt
        if (settled(a, snapshot, since)) close(context)
        // Too soon to tell a list made before the question from an answer: ask the phone once it isn't.
        else if (since < GRACE_MS && settled(a, snapshot, GRACE_MS)) {
            val c = context.applicationContext
            main.postDelayed({ if (_open.value == a) WatchWaiting.requestFresh(c) }, GRACE_MS)
        }
    }

    /** Whether [snapshot], [sinceMs] after the question, says it is answered: gone, or another call waits in its place. */
    fun settled(asked: WatchApproval, snapshot: DanaSnapshot, sinceMs: Long): Boolean =
        sinceMs >= GRACE_MS && snapshot.approvals.none { it.id == asked.id && it.callId == asked.callId }

    private fun close(context: Context) {
        _open.value = null
        cancel(context)
    }

    private fun cancel(context: Context) {
        context.getSystemService(NotificationManager::class.java)?.cancel(NOTIFICATION_ID)
    }

    private fun buzz(context: Context) {
        runCatching { context.getSystemService(Vibrator::class.java)?.vibrate(VibrationEffect.createWaveform(BUZZ, -1)) }
            .onFailure { Log.w(TAG, "Couldn't buzz", it) }
    }

    private fun notify(context: Context, a: WatchApproval, alert: Boolean, sending: Boolean = false, error: String = "") {
        val nm = context.getSystemService(NotificationManager::class.java) ?: return
        nm.createNotificationChannel(
            NotificationChannel(CHANNEL, context.getString(R.string.channel_approval), NotificationManager.IMPORTANCE_HIGH).apply {
                description = context.getString(R.string.channel_approval_description)
                enableVibration(true)
                vibrationPattern = BUZZ
            }
        )
        val card = PendingIntent.getActivity(
            context, NOTIFICATION_ID, cardIntent(context),
            PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE
        )
        val text = when {
            sending -> context.getString(R.string.waiting_sending)
            error.isNotBlank() -> error
            a.asker.isNotBlank() -> context.getString(R.string.waiting_app, a.asker)
            a.cut -> context.getString(R.string.waiting_cut)
            else -> a.detail.ifBlank { context.getString(R.string.channel_approval) }
        }
        val b = NotificationCompat.Builder(context, CHANNEL)
            .setSmallIcon(R.drawable.ic_launcher_monochrome)
            .setContentTitle(a.title)
            .setContentText(text)
            .setStyle(NotificationCompat.BigTextStyle().bigText(text))
            .setCategory(NotificationCompat.CATEGORY_REMINDER)
            .setPriority(NotificationCompat.PRIORITY_HIGH)
            .setContentIntent(card)
            .setLocalOnly(true)
            .setSilent(!alert)
        if (alert) b.setFullScreenIntent(card, true)
        if (!sending) buttons(context, a).forEach { b.addAction(0, it.label, ApprovalAnswerReceiver.intent(context, a, it.answer.action)) }
        try {
            // One that alerts again is a new one to the system, not a quiet change of the last.
            if (alert) nm.cancel(NOTIFICATION_ID)
            nm.notify(NOTIFICATION_ID, b.build())
        } catch (e: SecurityException) {
            Log.w(TAG, "Notification permission missing", e)
            if (alert) buzz(context)
        }
    }

    /** The card's own buttons: no yes for one that can't be read whole here, or that a connected app asks for. */
    private fun buttons(context: Context, a: WatchApproval): List<AnswerButton> =
        WaitingModel.buttons(WaitingEntry.Approval(a), context.getString(R.string.approve), context.getString(R.string.deny))

    /** The owner pressed [action] on the notification that asked for [callId]; one already answered does nothing. */
    fun answer(context: Context, callId: String, action: String) {
        val a = _open.value ?: WatchWaiting.approval(context, callId)?.also { _open.value = it }
        if (a == null || a.callId != callId) return cancel(context)
        buttons(context, a).firstOrNull { it.answer.action == action }?.let { WatchWaiting.answer(context, WaitingEntry.Approval(a), it) }
    }
}

/** The yes and no of [ApprovalAlert]'s notification. */
class ApprovalAnswerReceiver : BroadcastReceiver() {
    override fun onReceive(context: Context, intent: Intent) {
        ApprovalAlert.answer(context.applicationContext, intent.getStringExtra(CALL).orEmpty(), intent.getStringExtra(ACTION).orEmpty())
        // The answer is on its way to the phone: keep the process until it is there.
        val pending = goAsync()
        Handler(Looper.getMainLooper()).postDelayed({ pending.finish() }, 8_000)
    }

    companion object {
        private const val CALL = "call"
        private const val ACTION = "action"

        fun intent(context: Context, a: WatchApproval, action: String): PendingIntent = PendingIntent.getBroadcast(
            context, action.hashCode(),
            Intent(context, ApprovalAnswerReceiver::class.java).setAction(action).putExtra(CALL, a.callId).putExtra(ACTION, action),
            PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE
        )
    }
}
