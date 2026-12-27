package io.github.ronganam.dana.push

import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.media.AudioAttributes
import android.os.VibrationEffect
import android.os.Vibrator
import android.util.Log
import androidx.core.content.edit
import io.github.ronganam.dana.R
import io.github.ronganam.dana.data.models.LiveActivity
import io.github.ronganam.dana.data.network.ServerConfig
import io.github.ronganam.dana.data.wear.WearAlerts
import io.github.ronganam.dana.protocol.WatchAlert
import kotlinx.coroutines.channels.BufferOverflow
import kotlinx.coroutines.flow.MutableSharedFlow
import kotlinx.coroutines.flow.SharedFlow

/**
 * A live activity's alert that must not be missed (`insist`: board now, change
 * here, get off now). The phone buzzes hard, as an alarm so on silent too,
 * and [LiveAlertActivity] covers the screen, until the user answers it ("Got
 * it"), the moment is over (the activity's countdown) or the server says it
 * is. The sound plays once, and not on silent. The vibration is one finite
 * waveform handed to the system: it goes on, and ends on time, even when the
 * app is stopped meanwhile. A connected watch buzzes and shows it on its own
 * ([WearAlerts]); one that can't gets the notification, bridged.
 */
object LiveAlert {
    private const val TAG = "LiveAlert"
    private const val CHANNEL = "live_alert"
    private const val NOTIFICATION_TAG = "live-alert"
    private const val KEY = "live_alert_id"
    const val ACTION_DONE = "io.github.ronganam.dana.LIVE_ALERT_DONE"
    private const val EXTRA_ID = "live_id"
    private const val EXTRA_TITLE = "title"
    private const val EXTRA_TEXT = "text"
    private const val EXTRA_CONTEXT = "context"
    private const val EXTRA_ICON = "icon"
    private const val EXTRA_OPEN = "open"
    private const val EXTRA_UNTIL = "until"
    private const val EXTRA_MOMENT = "moment"

    /** At least and at most this long. */
    const val MIN_MS = 15_000L
    const val MAX_MS = 180_000L
    /** Without a break this long, then a burst every few seconds. */
    private const val HARD_MS = 20_000L

    /** What one alert says, when it is over, and the moment it is about (0: none). */
    data class Ring(
        val id: String, val title: String, val text: String, val context: String, val icon: String, val open: String, val untilMs: Long,
        val momentMs: Long = 0L
    ) {
        fun into(intent: Intent): Intent = intent.putExtra(EXTRA_ID, id).putExtra(EXTRA_TITLE, title).putExtra(EXTRA_TEXT, text)
            .putExtra(EXTRA_CONTEXT, context).putExtra(EXTRA_ICON, icon).putExtra(EXTRA_OPEN, open).putExtra(EXTRA_UNTIL, untilMs)
            .putExtra(EXTRA_MOMENT, momentMs)

        companion object {
            fun from(i: Intent): Ring? = i.getStringExtra(EXTRA_ID)?.let { id ->
                fun text(key: String) = i.getStringExtra(key).orEmpty()
                Ring(id, text(EXTRA_TITLE), text(EXTRA_TEXT), text(EXTRA_CONTEXT), text(EXTRA_ICON), text(EXTRA_OPEN), i.getLongExtra(EXTRA_UNTIL, 0L),
                    i.getLongExtra(EXTRA_MOMENT, 0L))
            }
        }
    }

    private val _ended = MutableSharedFlow<String>(extraBufferCapacity = 4, onBufferOverflow = BufferOverflow.DROP_OLDEST)

    /** The ids whose alert was answered or is over: its screen closes. */
    val ended: SharedFlow<String> = _ended

    /** The alert to start for [list], given what was [shown]: the first insisting one with a new key. */
    fun due(shown: Map<String, LiveActivities.Shown>, list: List<LiveActivity>, nowMs: Long): Ring? =
        list.firstOrNull { !it.ended && it.insist && it.alert.isNotEmpty() && it.alert != shown[it.id]?.alert }?.let { a ->
            val look = a.look()
            Ring(a.id, look.title, look.text, look.context.ifBlank { a.source }, look.icon, look.open, until(look.countdown?.toMs, nowMs),
                look.countdown?.toMs ?: 0L)
        }

    /** Until the moment itself, no longer than [MAX_MS], no shorter than [MIN_MS]. */
    fun until(momentMs: Long?, nowMs: Long): Long = (momentMs ?: Long.MAX_VALUE).coerceIn(nowMs + MIN_MS, nowMs + MAX_MS)

    /** Whether the alert of [ringing] still holds in [list]. */
    fun holds(ringing: String, list: List<LiveActivity>): Boolean = list.any { it.id == ringing && !it.ended && it.insist }

    /** Three hard pulses again and again for [forMs]: (timings, amplitudes), off and on in turn, starting off. */
    fun waveform(forMs: Long): Pair<LongArray, IntArray> {
        val timings = mutableListOf(0L)
        val amps = mutableListOf(0)
        var at = 0L
        while (at < forMs) {
            val rest = if (at < HARD_MS) 700L else 4_000L
            for (gap in listOf(150L, 150L, rest)) {
                timings += 600L; amps += 255
                timings += gap; amps += 0
                at += 600L + gap
            }
        }
        return timings.toLongArray() to amps.toIntArray()
    }

    /** The payload changed ([only]: just that activity): start what is new, stop what no longer insists. */
    internal fun follow(context: Context, shown: Map<String, LiveActivities.Shown>, list: List<LiveActivity>, only: String? = null) {
        val ringing = ringing(context)
        if (ringing != null && (only == null || only == ringing) && !holds(ringing, list)) stop(context, ringing)
        due(shown, list, System.currentTimeMillis())?.let { start(context, it) }
    }

    private fun ringing(context: Context): String? = ServerConfig.prefs(context).getString(KEY, null)

    /** The alert that buzzes now, in this process. */
    @Volatile private var latest: Ring? = null

    fun start(context: Context, ring: Ring) {
        latest = ring
        ServerConfig.prefs(context).edit { putString(KEY, ring.id) }
        val left = ring.untilMs - System.currentTimeMillis()
        vibrate(context, left)
        val screen = ring.into(Intent(context, LiveAlertActivity::class.java))
            .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_CLEAR_TOP or Intent.FLAG_ACTIVITY_NO_USER_ACTION)
        post(context, ring, screen, bridged = false)
        // Over what the user is looking at too, when the app may; the full-screen notification covers a locked phone.
        if (android.provider.Settings.canDrawOverlays(context)) try {
            context.startActivity(screen)
        } catch (e: Exception) {
            Log.w(TAG, "Couldn't open the alert's screen", e)
        }
        // Nothing here waits for the watch: only when none rings by itself does the notification go there.
        WearAlerts.ring(context, WatchAlert(ring.id, ring.title, ring.text, ring.context, ring.momentMs, ring.untilMs)) { rings ->
            if (!rings && latest === ring) {
                post(context, ring, screen, bridged = true)
                if (latest == null) manager(context).cancel(NOTIFICATION_TAG, 1)  // answered just now
            }
        }
    }

    /** [bridged]: the watch gets it too; the phone has already sounded for it then. */
    private fun post(context: Context, ring: Ring, screen: Intent, bridged: Boolean) {
        val left = ring.untilMs - System.currentTimeMillis()
        if (left <= 0) return
        try {
            manager(context).notify(NOTIFICATION_TAG, 1, notification(context, ring, screen, left, bridged))
        } catch (e: SecurityException) {
            Log.w(TAG, "No notification permission", e)
        }
    }

    /** Answered, or over: quiet, and its screen goes. Nothing when [id] isn't the one ringing. */
    fun stop(context: Context, id: String) {
        if (ringing(context) != id) return
        latest = null
        ServerConfig.prefs(context).edit { remove(KEY) }
        // The application's, as in [vibrate]: a vibrator stops only what it started itself.
        context.applicationContext.getSystemService(Vibrator::class.java)?.cancel()
        manager(context).cancel(NOTIFICATION_TAG, 1)
        _ended.tryEmit(id)
        WearAlerts.over(context, id)
    }

    private fun manager(context: Context) = context.getSystemService(Context.NOTIFICATION_SERVICE) as NotificationManager

    private fun vibrate(context: Context, forMs: Long) {
        val vibrator = context.applicationContext.getSystemService(Vibrator::class.java) ?: return
        val (timings, amps) = waveform(forMs)
        try {
            val effect = if (vibrator.hasAmplitudeControl()) VibrationEffect.createWaveform(timings, amps, -1) else VibrationEffect.createWaveform(timings, -1)
            @Suppress("DEPRECATION")
            vibrator.vibrate(effect, AudioAttributes.Builder().setUsage(AudioAttributes.USAGE_ALARM)
                .setContentType(AudioAttributes.CONTENT_TYPE_SONIFICATION).build())
        } catch (e: Exception) {
            Log.w(TAG, "Couldn't vibrate", e)
        }
    }

    private fun notification(context: Context, ring: Ring, screen: Intent, left: Long, bridged: Boolean): Notification {
        manager(context).createNotificationChannel(
            NotificationChannel(CHANNEL, context.getString(R.string.channel_live_alert), NotificationManager.IMPORTANCE_HIGH).apply {
                description = context.getString(R.string.channel_live_alert_description)
                enableVibration(true)  // the watch's; the phone's own is [vibrate]
                vibrationPattern = longArrayOf(0, 600, 150, 600, 150, 600)
                lockscreenVisibility = Notification.VISIBILITY_PUBLIC
            }
        )
        val flags = PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE
        val show = PendingIntent.getActivity(context, NOTIFICATION_TAG.hashCode(), screen, flags)
        val done = PendingIntent.getBroadcast(context, NOTIFICATION_TAG.hashCode(),
            Intent(context, LiveAlertReceiver::class.java).setAction(ACTION_DONE).putExtra(EXTRA_ID, ring.id), flags)
        return Notification.Builder(context, CHANNEL)
            .setSmallIcon(LiveActivities.icon(ring.icon))
            .setColor(LiveActivities.tone("warn"))
            .setContentTitle(ring.title)
            .setContentText(ring.text)
            .setSubText(ring.context)
            .setCategory(Notification.CATEGORY_ALARM)
            .setVisibility(Notification.VISIBILITY_PUBLIC)
            .setContentIntent(show)
            .setFullScreenIntent(show, true)
            .setDeleteIntent(done)
            .setTimeoutAfter(left)
            .setLocalOnly(!bridged)
            .setOnlyAlertOnce(bridged)
            .addAction(Notification.Action.Builder(null, context.getString(R.string.need_got_it), done).build())
            .build()
    }
}

/** "Got it", or the alert swiped away (not exported). */
class LiveAlertReceiver : BroadcastReceiver() {
    override fun onReceive(context: Context, intent: Intent) {
        if (intent.action == LiveAlert.ACTION_DONE) LiveAlert.Ring.from(intent)?.let { LiveAlert.stop(context, it.id) }
    }
}
