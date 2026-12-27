package io.github.ronganam.dana.wear.alert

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
import io.github.ronganam.dana.protocol.WatchAlert
import io.github.ronganam.dana.protocol.WearPaths
import io.github.ronganam.dana.wear.R
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow

/**
 * A live activity's alert that must not be missed ("Get off next"), on the watch: a hard buzz as an alarm until
 * "Got it" here or on the phone, or until its time is over (docs/wear.md → Act now). The buzz comes first; then the
 * screen ([WatchAlertActivity]), and the notification that stays when Android doesn't let the screen open.
 */
object WatchAlerts {
    private const val TAG = "WatchAlerts"
    private const val CHANNEL = "dana_alert"
    private const val NOTIFICATION_ID = 7500

    private val main by lazy { Handler(Looper.getMainLooper()) }
    private val _ringing = MutableStateFlow<WatchAlert?>(null)
    /** The one that rings now. */
    val ringing: StateFlow<WatchAlert?> = _ringing.asStateFlow()
    /** The last one that ended here: its screen may still be on its way. */
    private var ended: WatchAlert? = null
    /** Until when the system has the buzz. */
    private var buzzUntil = 0L

    @Synchronized
    fun ring(context: Context, alert: WatchAlert) {
        val app = context.applicationContext
        val now = System.currentTimeMillis()
        val step = AlertRule.step(_ringing.value, alert, now)
        if (step == AlertStep.IGNORE) return
        val a = AlertRule.bounded(alert, now)
        if (step == AlertStep.START) buzz(app, a.until, now)
        _ringing.value = a
        watchTheTime(app, now)
        runCatching { app.startActivity(WatchAlertActivity.intent(app, a)) }.onFailure { Log.w(TAG, "Couldn't open the alert", it) }
        notify(app, a, now)
    }

    /** The screen opened with [alert] though nothing rings: this process is new and the alert still holds, or it just ended (false). */
    @Synchronized
    fun resume(context: Context, alert: WatchAlert): Boolean {
        val now = System.currentTimeMillis()
        if (_ringing.value != null) return true
        if (AlertRule.step(null, alert, now) == AlertStep.IGNORE || ended.let { it != null && it.id == alert.id && alert.until <= it.until }) return false
        _ringing.value = AlertRule.bounded(alert, now)
        buzzUntil = alert.until // the owner is looking at it: no new buzz
        watchTheTime(context.applicationContext, now)
        return true
    }

    /** The alert of [id] is over: quiet. Another one that rings goes on. */
    @Synchronized
    fun over(context: Context, id: String) {
        val now = _ringing.value
        if (now != null && now.id != id) return
        // Also when nothing rings in this process: an earlier one may have left the notification.
        main.removeCallbacksAndMessages(null)
        if (now != null) ended = now
        _ringing.value = null
        // The application's, as in [buzz]: a vibrator stops only what it started itself.
        context.applicationContext.getSystemService(Vibrator::class.java)?.cancel()
        context.getSystemService(NotificationManager::class.java)?.cancel(NOTIFICATION_ID)
    }

    /** "Got it" here: quiet on the watch and on the phone. [sent] when the phone was told, or couldn't be. */
    fun gotIt(context: Context, id: String, sent: () -> Unit = {}) {
        val app = context.applicationContext
        over(app, id)
        Wearable.getNodeClient(app).connectedNodes.addOnCompleteListener { t ->
            val nodes = if (t.isSuccessful) t.result.orEmpty() else emptyList()
            if (nodes.isEmpty()) sent()
            nodes.forEach { node ->
                Wearable.getMessageClient(app).sendMessage(node.id, WearPaths.ALERT_HANDLED_ON_WATCH, WatchAlert(id).encode().toByteArray())
                    .addOnFailureListener { Log.w(TAG, "Couldn't tell the phone", it) }
                    .addOnCompleteListener { sent() }
            }
        }
    }

    /** End it on time; an update that made it longer than the buzz gets the rest of the buzz when that ends. */
    private fun watchTheTime(app: Context, nowMs: Long) {
        main.removeCallbacksAndMessages(null)
        val a = _ringing.value ?: return
        main.postDelayed({ timeCame(app) }, (minOf(a.until, buzzUntil) - nowMs).coerceAtLeast(0))
    }

    @Synchronized
    private fun timeCame(app: Context) {
        val a = _ringing.value ?: return
        val now = System.currentTimeMillis()
        if (now >= a.until) return over(app, a.id)
        if (now >= buzzUntil) buzz(app, a.until, now)
        watchTheTime(app, now)
    }

    /** One finite waveform for the whole time, as an alarm: it ends by itself. */
    private fun buzz(app: Context, until: Long, nowMs: Long) {
        buzzUntil = until
        val vibrator = app.getSystemService(Vibrator::class.java) ?: return
        val timings = AlertRule.waveform(until - nowMs)
        try {
            val effect = if (vibrator.hasAmplitudeControl()) {
                VibrationEffect.createWaveform(timings, IntArray(timings.size) { if (it % 2 == 1) 255 else 0 }, -1)
            } else VibrationEffect.createWaveform(timings, -1)
            @Suppress("DEPRECATION")
            vibrator.vibrate(effect, AudioAttributes.Builder().setUsage(AudioAttributes.USAGE_ALARM)
                .setContentType(AudioAttributes.CONTENT_TYPE_SONIFICATION).build())
        } catch (e: Exception) {
            Log.w(TAG, "Couldn't vibrate", e)
        }
    }

    private fun notify(app: Context, a: WatchAlert, nowMs: Long) {
        val nm = app.getSystemService(NotificationManager::class.java) ?: return
        nm.createNotificationChannel(
            NotificationChannel(CHANNEL, app.getString(R.string.channel_alert), NotificationManager.IMPORTANCE_HIGH).apply {
                description = app.getString(R.string.channel_alert_description)
                enableVibration(false) // [buzz] does it: a second one could cut it short
                setSound(null, null)
            }
        )
        val flags = PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE
        val screen = PendingIntent.getActivity(app, NOTIFICATION_ID, WatchAlertActivity.intent(app, a), flags)
        val done = PendingIntent.getBroadcast(app, NOTIFICATION_ID, WatchAlertReceiver.intent(app, a.id), flags)
        val b = NotificationCompat.Builder(app, CHANNEL)
            .setSmallIcon(R.drawable.ic_launcher_monochrome)
            .setContentTitle(a.title)
            .setContentText(a.text)
            .setSubText(a.context.ifBlank { null })
            .setCategory(NotificationCompat.CATEGORY_ALARM)
            .setPriority(NotificationCompat.PRIORITY_MAX)
            .setVisibility(NotificationCompat.VISIBILITY_PUBLIC)
            .setLocalOnly(true)
            .setContentIntent(screen)
            .setFullScreenIntent(screen, true)
            .setDeleteIntent(done)
            .setTimeoutAfter(a.until - nowMs)
            .addAction(0, app.getString(R.string.alert_got_it), done)
        if (a.momentAt > nowMs) b.setWhen(a.momentAt).setShowWhen(true).setUsesChronometer(true).setChronometerCountDown(true)
        try {
            nm.notify(NOTIFICATION_ID, b.build())
        } catch (e: SecurityException) {
            Log.w(TAG, "Notification permission missing", e)
        }
    }
}

/** "Got it" on the notification, or the notification swiped away. */
class WatchAlertReceiver : BroadcastReceiver() {
    override fun onReceive(context: Context, intent: Intent) {
        val id = intent.getStringExtra(ID) ?: return
        // The process stays until the phone knows.
        var pending: PendingResult? = goAsync()
        WatchAlerts.gotIt(context, id) { pending?.finish(); pending = null }
    }

    companion object {
        private const val ID = "id"

        fun intent(context: Context, id: String): Intent = Intent(context, WatchAlertReceiver::class.java).putExtra(ID, id)
    }
}
