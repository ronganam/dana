package io.github.ronganam.dana.wear.live

import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.content.Context
import android.os.SystemClock
import android.util.Log
import androidx.core.app.NotificationCompat
import androidx.wear.ongoing.OngoingActivity
import androidx.wear.ongoing.Status
import io.github.ronganam.dana.protocol.WatchLive
import io.github.ronganam.dana.wear.R

/**
 * The soonest live activity as a Wear Ongoing Activity (the watch face's
 * ongoing icon, the launcher's recents): a train's countdown, a coding
 * session waiting on the owner. One silent, local-only ongoing notification
 * (channel `dana_live`), replaced as the soonest one changes, cancelled when
 * nothing is live; it times out at the activity's end by itself. A tap opens
 * Live, or Waiting on you when it needs the owner.
 */
object LiveOngoing {
    private const val TAG = "LiveOngoing"
    private const val CHANNEL = "dana_live"
    private const val NOTIFICATION_ID = 7300

    /** What is posted now, so an unchanged snapshot posts nothing. */
    private var shown: WatchLive? = null

    fun update(context: Context, live: WatchLive?) {
        if (live == shown) return
        val nm = context.getSystemService(NotificationManager::class.java) ?: return
        shown = live
        if (live == null) {
            nm.cancel(NOTIFICATION_ID)
            return
        }
        nm.createNotificationChannel(
            NotificationChannel(CHANNEL, context.getString(R.string.channel_live), NotificationManager.IMPORTANCE_LOW).apply {
                description = context.getString(R.string.channel_live_description)
                setShowBadge(false)
            }
        )
        val open = PendingIntent.getActivity(
            context, NOTIFICATION_ID,
            LiveActivity.intent(context, if (live.needsYou) LiveActivity.WAITING else LiveActivity.LIVE),
            PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE
        )
        val now = System.currentTimeMillis()
        val builder = NotificationCompat.Builder(context, CHANNEL)
            .setSmallIcon(R.drawable.ic_launcher_monochrome)
            .setContentTitle(live.title)
            .setContentText(live.subtitle.ifBlank { live.context })
            .setContentIntent(open)
            .setOngoing(true)
            .setOnlyAlertOnce(true)
            .setSilent(true)
            .setLocalOnly(true)
            .setCategory(if (live.needsYou) NotificationCompat.CATEGORY_REMINDER else NotificationCompat.CATEGORY_STATUS)
        if (live.endsAt > now) builder.setTimeoutAfter(live.endsAt - now)

        val status = Status.Builder()
        when {
            live.countdownTo > now -> {
                builder.setWhen(live.countdownTo).setShowWhen(true).setUsesChronometer(true).setChronometerCountDown(true)
                // Timer parts count on the elapsed-realtime clock.
                val zero = SystemClock.elapsedRealtime() + (live.countdownTo - now)
                status.addTemplate("#label# #time#")
                    .addPart("label", Status.TextPart(live.countdownLabel.ifBlank { live.title }))
                    .addPart("time", Status.TimerPart(zero))
            }
            live.since in 1..now -> {
                status.addTemplate("#title# #time#")
                    .addPart("title", Status.TextPart(live.title))
                    .addPart("time", Status.StopwatchPart(SystemClock.elapsedRealtime() - (now - live.since)))
            }
            else -> status.addTemplate(live.title)
        }
        val ongoing = OngoingActivity.Builder(context, NOTIFICATION_ID, builder)
            .setStaticIcon(R.drawable.ic_launcher_monochrome)
            .setTouchIntent(open)
            .setStatus(status.build())
            .setTitle(live.title)
            .build()
        try {
            ongoing.apply(context)
            nm.notify(NOTIFICATION_ID, builder.build())
        } catch (e: SecurityException) {
            Log.w(TAG, "Notification permission missing", e)
        }
    }
}
