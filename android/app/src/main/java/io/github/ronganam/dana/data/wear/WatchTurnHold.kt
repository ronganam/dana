package io.github.ronganam.dana.data.wear

import android.app.NotificationChannel
import android.app.NotificationManager
import android.content.Context
import android.content.pm.ServiceInfo
import android.os.Build
import android.util.Log
import androidx.core.app.NotificationCompat
import androidx.work.CoroutineWorker
import androidx.work.ExistingWorkPolicy
import androidx.work.ForegroundInfo
import androidx.work.OneTimeWorkRequestBuilder
import androidx.work.OutOfQuotaPolicy
import androidx.work.WorkManager
import androidx.work.WorkerParameters
import io.github.ronganam.dana.R
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.first
import kotlinx.coroutines.flow.update
import kotlinx.coroutines.withTimeoutOrNull

/**
 * Keeps the phone app running while a watch request is with the server.
 *
 * The watch's requests reach [WearMessageListenerService], which Play services
 * binds only while it delivers a message. Once the last audio frame is in, the
 * app is a cached background process, and Android freezes cached processes
 * (about 10 s later on Android 12+): the voice socket stopped answering the
 * server's pings, the server dropped it mid-run, and the watch got "Voice
 * connection failed" although Dana did what was asked. An expedited job (which
 * a background app may start, unlike a foreground service) keeps the process
 * out of the cache until every request in flight has its reply ([end]), at
 * most [MAX_HOLD_MS].
 */
object WatchTurns {
    private const val TAG = "WatchTurns"
    private const val WORK = "watch_turn_hold"
    /** A run longer than this is answered later through the thread anyway. */
    internal const val MAX_HOLD_MS = 4 * 60_000L

    internal val inFlight = MutableStateFlow(0)

    /** A watch request was handed to the server: keep the app awake until [end]. */
    fun begin(context: Context) {
        inFlight.update { it + 1 }
        try {
            val request = OneTimeWorkRequestBuilder<WatchTurnHold>()
                .setExpedited(OutOfQuotaPolicy.RUN_AS_NON_EXPEDITED_WORK_REQUEST)
                .build()
            // REPLACE: a hold that just saw zero requests and is ending must not swallow this one.
            WorkManager.getInstance(context.applicationContext).enqueueUniqueWork(WORK, ExistingWorkPolicy.REPLACE, request)
        } catch (e: Exception) {
            Log.w(TAG, "Couldn't hold the app for a watch request", e)
        }
    }

    /** The request's reply (or error) went to the watch. */
    fun end() {
        inFlight.update { (it - 1).coerceAtLeast(0) }
    }
}

/** The job behind [WatchTurns]: it only waits, so the process stays un-frozen. */
class WatchTurnHold(context: Context, params: WorkerParameters) : CoroutineWorker(context, params) {
    override suspend fun doWork(): Result {
        withTimeoutOrNull(WatchTurns.MAX_HOLD_MS) { WatchTurns.inFlight.first { it == 0 } }
        if (WatchTurns.inFlight.value > 0) {
            // Something never ended (a lost reply): don't hold the next request hostage to it.
            WatchTurns.inFlight.value = 0
        }
        return Result.success()
    }

    /** Below Android 12 an expedited job runs as a foreground service and needs a notification. */
    override suspend fun getForegroundInfo(): ForegroundInfo {
        val nm = applicationContext.getSystemService(NotificationManager::class.java)
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O && nm.getNotificationChannel(CHANNEL_ID) == null) {
            nm.createNotificationChannel(
                NotificationChannel(CHANNEL_ID, applicationContext.getString(R.string.channel_watch_requests), NotificationManager.IMPORTANCE_MIN)
            )
        }
        val notification = NotificationCompat.Builder(applicationContext, CHANNEL_ID)
            .setSmallIcon(android.R.drawable.stat_notify_sync)
            .setContentTitle(applicationContext.getString(R.string.watch_request_running))
            .setPriority(NotificationCompat.PRIORITY_MIN)
            .setSilent(true)
            .build()
        return if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q) {
            ForegroundInfo(NOTIFICATION_ID, notification, ServiceInfo.FOREGROUND_SERVICE_TYPE_DATA_SYNC)
        } else {
            ForegroundInfo(NOTIFICATION_ID, notification)
        }
    }

    private companion object {
        const val CHANNEL_ID = "watch_requests"
        const val NOTIFICATION_ID = 7_301
    }
}
