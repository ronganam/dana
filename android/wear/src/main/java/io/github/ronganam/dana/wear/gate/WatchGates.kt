package io.github.ronganam.dana.wear.gate

import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.media.AudioAttributes
import android.os.Handler
import android.os.Looper
import android.os.VibrationEffect
import android.os.Vibrator
import android.util.Log
import androidx.core.app.NotificationCompat
import com.google.android.gms.wearable.Wearable
import io.github.ronganam.dana.protocol.WatchGate
import io.github.ronganam.dana.protocol.WearPaths
import io.github.ronganam.dana.wear.R
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow

/** What a word from the phone about the gate does here. */
enum class GateMove { IGNORE, SHOW, UPDATE }

/** The pure rules of [WatchGates]. */
object GateRule {
    /** Never up longer than this, whatever the phone says. */
    const val MAX_MS = 5 * 60_000L

    /** [incoming] while [showing] (null: nothing) is up; [closed]: the id of the last one that ended or was swiped away. */
    fun move(showing: WatchGate?, closed: String?, incoming: WatchGate, nowMs: Long): GateMove = when {
        incoming.id.isBlank() || incoming.until <= nowMs || incoming.id == closed -> GateMove.IGNORE
        showing?.id == incoming.id -> if (incoming.at > showing.at) GateMove.UPDATE else GateMove.IGNORE
        // One that comes back from an earlier process has said what it wanted: only a question opens the screen.
        incoming.state == WatchGate.ASK -> GateMove.SHOW
        else -> GateMove.IGNORE
    }
}

/**
 * The gate button (docs/wear.md → "The gate button"): two short pulses and [GateActivity] over the watch face when
 * the phone says the gate is close; a notification with the same button when Android doesn't let the screen open.
 */
object WatchGates {
    private const val TAG = "WatchGates"
    private const val CHANNEL = "dana_gate"
    private const val NOTIFICATION_ID = 7600
    private val BUZZ = longArrayOf(0, 180, 120, 180)
    /** The screen has come up by then, or it won't. */
    private const val SCREEN_MS = 1_500L
    /** The phone says "opening" at once: nothing by then and the press didn't reach it, or its answer was lost. */
    private const val ANSWER_MS = 15_000L

    private val main by lazy { Handler(Looper.getMainLooper()) }
    private val _gate = MutableStateFlow<WatchGate?>(null)
    /** What the button says now; null when it isn't its time. */
    val gate: StateFlow<WatchGate?> = _gate.asStateFlow()
    private var closed: String? = null
    /** [GateActivity] is on the screen, or was and the screen went dark over it. */
    internal var onScreen = false

    fun said(context: Context, gate: WatchGate) = main.post {
        val app = context.applicationContext
        val now = System.currentTimeMillis()
        when (GateRule.move(_gate.value, closed, gate, now)) {
            GateMove.IGNORE -> Unit
            GateMove.UPDATE -> put(app, gate)
            GateMove.SHOW -> {
                put(app, gate.copy(until = gate.until.coerceAtMost(now + GateRule.MAX_MS)))
                buzz(app)
                runCatching { app.startActivity(GateActivity.intent(app)) }.onFailure { Log.w(TAG, "Couldn't open the gate screen", it) }
                main.postDelayed({ if (!onScreen) _gate.value?.let { notify(app, it) } }, TIMER, SCREEN_MS)
            }
        }
    }.let { }

    /** Its moment is over, or it was swiped away. */
    fun over(context: Context, id: String) = main.post {
        val g = _gate.value
        if (g != null && g.id != id) return@post
        closed = id
        _gate.value = null
        main.removeCallbacksAndMessages(TIMER)
        context.getSystemService(NotificationManager::class.java)?.cancel(NOTIFICATION_ID)
    }.let { }

    /** The button: the phone opens the gate and says how it went. [sent] when it is on its way, or couldn't be. */
    fun press(context: Context, sent: () -> Unit = {}) = main.post {
        val app = context.applicationContext
        val g = _gate.value
        if (g == null || g.state == WatchGate.OPENING) return@post sent()
        // Not the phone's word: its answer is always newer.
        put(app, g.copy(state = WatchGate.OPENING, text = ""))
        main.postDelayed({ failed(app, g.id) }, PRESS, ANSWER_MS)
        Wearable.getNodeClient(app).connectedNodes.addOnCompleteListener { t ->
            val nodes = if (t.isSuccessful) t.result.orEmpty() else emptyList()
            if (nodes.isEmpty()) { failed(app, g.id); sent() }
            nodes.forEach { node ->
                Wearable.getMessageClient(app).sendMessage(node.id, WearPaths.GATE_OPEN, WatchGate(g.id).encode().toByteArray())
                    .addOnFailureListener { Log.w(TAG, "Couldn't tell the phone", it); failed(app, g.id) }
                    .addOnCompleteListener { sent() }
            }
        }
    }.let { }

    private fun failed(app: Context, id: String) {
        val g = _gate.value ?: return
        if (g.id == id && g.state == WatchGate.OPENING) put(app, g.copy(state = WatchGate.FAILED, text = app.getString(R.string.gate_no_phone)))
    }

    private fun put(app: Context, gate: WatchGate) {
        val had = _gate.value
        _gate.value = gate
        if (gate.state != WatchGate.OPENING) main.removeCallbacksAndMessages(PRESS)
        if (had?.until != gate.until || had.id != gate.id) {
            main.removeCallbacksAndMessages(TIMER)
            main.postDelayed({ over(app, gate.id) }, TIMER, (gate.until - System.currentTimeMillis()).coerceAtLeast(0))
        }
        if (gate.state == WatchGate.OPEN && had?.state != WatchGate.OPEN) tick(app)
        // Its notification, if that is what shows it, follows.
        val nm = app.getSystemService(NotificationManager::class.java)
        if (nm != null && nm.activeNotifications.any { it.id == NOTIFICATION_ID }) notify(app, gate)
    }

    private val TIMER = Any()
    private val PRESS = Any()

    /** As an alarm: Android lets nothing else vibrate from the background. */
    private fun vibrate(app: Context, effect: VibrationEffect) {
        @Suppress("DEPRECATION")
        runCatching {
            app.getSystemService(Vibrator::class.java)?.vibrate(effect, AudioAttributes.Builder().setUsage(AudioAttributes.USAGE_ALARM)
                .setContentType(AudioAttributes.CONTENT_TYPE_SONIFICATION).build())
        }.onFailure { Log.w(TAG, "Couldn't vibrate", it) }
    }

    private fun buzz(app: Context) = vibrate(app, VibrationEffect.createWaveform(BUZZ, -1))

    /** Open: felt without looking. */
    private fun tick(app: Context) = vibrate(app, VibrationEffect.createOneShot(60, VibrationEffect.DEFAULT_AMPLITUDE))

    internal fun title(app: Context, gate: WatchGate): String = app.getString(
        when (gate.state) {
            WatchGate.OPENING -> R.string.gate_opening
            WatchGate.OPEN -> R.string.gate_is_open
            WatchGate.FAILED -> R.string.gate_failed
            else -> R.string.gate_open
        }
    )

    private fun notify(app: Context, gate: WatchGate) {
        val nm = app.getSystemService(NotificationManager::class.java) ?: return
        nm.createNotificationChannel(
            NotificationChannel(CHANNEL, app.getString(R.string.channel_gate), NotificationManager.IMPORTANCE_HIGH).apply {
                description = app.getString(R.string.channel_gate_description)
                enableVibration(false) // [buzz] did
                setSound(null, null)
            }
        )
        val flags = PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE
        val screen = PendingIntent.getActivity(app, NOTIFICATION_ID, GateActivity.intent(app), flags)
        val b = NotificationCompat.Builder(app, CHANNEL)
            .setSmallIcon(R.drawable.ic_launcher_monochrome)
            .setContentTitle(title(app, gate))
            .setContentText(gate.text.ifBlank { gate.name })
            .setCategory(NotificationCompat.CATEGORY_ALARM)
            .setPriority(NotificationCompat.PRIORITY_MAX)
            .setLocalOnly(true)
            .setOnlyAlertOnce(true)
            .setContentIntent(screen)
            .setFullScreenIntent(screen, true)
            .setTimeoutAfter((gate.until - System.currentTimeMillis()).coerceAtLeast(1))
        if (gate.state != WatchGate.OPENING) {
            b.addAction(0, app.getString(R.string.gate_open), PendingIntent.getBroadcast(app, NOTIFICATION_ID, Intent(app, GatePressReceiver::class.java), flags))
        }
        try {
            nm.notify(NOTIFICATION_ID, b.build())
        } catch (e: SecurityException) {
            Log.w(TAG, "Notification permission missing", e)
        }
    }

    /** The screen is up: the notification has nothing to add. */
    internal fun shown(context: Context) {
        onScreen = true
        context.getSystemService(NotificationManager::class.java)?.cancel(NOTIFICATION_ID)
    }
}

/** "Open gate" on the notification. */
class GatePressReceiver : BroadcastReceiver() {
    override fun onReceive(context: Context, intent: Intent) {
        // The process stays until the phone has it.
        var pending: PendingResult? = goAsync()
        WatchGates.press(context) { pending?.finish(); pending = null }
    }
}
