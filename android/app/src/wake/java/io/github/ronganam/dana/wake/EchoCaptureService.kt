package io.github.ronganam.dana.wake

import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.Service
import android.content.Context
import android.content.Intent
import android.content.pm.ServiceInfo
import android.media.projection.MediaProjectionManager
import android.os.Build
import android.os.IBinder
import android.util.Log
import io.github.ronganam.dana.R

/**
 * Holds the media projection [EchoReference] captures what the TV plays with.
 * Its own foreground service (type mediaProjection), started by
 * [ProjectionActivity] while it is in front: making [WakeWordService] a
 * media-projection service too would mean calling startForeground on it a second
 * time, which the TCL TV's app-start guard (TclAppBoot) refuses.
 */
class EchoCaptureService : Service() {
    override fun onBind(intent: Intent?): IBinder? = null

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        val data = intent?.let {
            @Suppress("DEPRECATION")
            if (Build.VERSION.SDK_INT >= 33) it.getParcelableExtra(EXTRA_DATA, Intent::class.java) else it.getParcelableExtra(EXTRA_DATA)
        }
        if (data == null || Build.VERSION.SDK_INT < Build.VERSION_CODES.Q) {
            stopSelf()
            return START_NOT_STICKY
        }
        try {
            startForeground(NOTIFICATION_ID, notification(), ServiceInfo.FOREGROUND_SERVICE_TYPE_MEDIA_PROJECTION)
            val mp = getSystemService(MediaProjectionManager::class.java).getMediaProjection(intent.getIntExtra(EXTRA_CODE, 0), data)
            if (mp != null) EchoReference.attach(this, mp) { stopSelf() } else stopSelf()
        } catch (e: Exception) {
            Log.w("EchoReference", "Couldn't start playback capture", e)
            EchoReference.failed(this)
            stopSelf()
        }
        // A projection can't be restored after the process dies: asked for again then.
        return START_NOT_STICKY
    }

    override fun onDestroy() {
        EchoReference.detach()
        super.onDestroy()
    }

    private fun notification(): Notification {
        val nm = getSystemService(NotificationManager::class.java)
        nm.createNotificationChannel(NotificationChannel(CHANNEL, getString(R.string.channel_wake_word), NotificationManager.IMPORTANCE_MIN))
        return Notification.Builder(this, CHANNEL)
            .setSmallIcon(R.mipmap.ic_launcher)
            .setContentTitle("Dana hears you over the TV")
            .setOngoing(true)
            .build()
    }

    companion object {
        private const val CHANNEL = "kiosk_wakeword"
        private const val NOTIFICATION_ID = 7302
        private const val EXTRA_CODE = "code"
        private const val EXTRA_DATA = "data"

        fun start(context: Context, code: Int, data: Intent) {
            context.startForegroundService(
                Intent(context, EchoCaptureService::class.java).putExtra(EXTRA_CODE, code).putExtra(EXTRA_DATA, data)
            )
        }
    }
}
