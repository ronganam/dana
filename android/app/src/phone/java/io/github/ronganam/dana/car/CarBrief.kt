package io.github.ronganam.dana.car

import android.app.PendingIntent
import android.content.Context
import android.os.Handler
import android.os.Looper
import android.os.SystemClock
import android.util.Log
import androidx.car.app.connection.CarConnection
import androidx.car.app.notification.CarAppExtender
import androidx.core.app.NotificationCompat
import androidx.core.app.NotificationManagerCompat
import androidx.core.content.edit
import io.github.ronganam.dana.R
import io.github.ronganam.dana.data.network.ApiService
import io.github.ronganam.dana.data.network.ServerConfig
import io.github.ronganam.dana.push.DanaConversation
import io.github.ronganam.dana.push.LiveActivities
import io.github.ronganam.dana.push.Shade
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.Job
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch

/**
 * The start of a drive: when Android Auto connects, the few words this drive can use, written by the server to be heard, in the
 * user's language (`POST /api/car/start`, server docs/speak.md "Said aloud"): said once over lowered music, and shown as one card on the
 * car's screen, which opens the Drive tab. The server leaves out what it told on another drive in the last hours, and says nothing
 * when there is nothing. The card is for the car alone: on the phone it is silent and goes after [SHOWN_MS] or with the drive.
 * A car park has no reception, so it tries again after 20 seconds and after a minute.
 */
object CarBrief {
    private const val TAG = "CarBrief"
    private const val PREF_CLEARED = "car_brief_cleared"
    private const val NOTIFICATION_TAG = "car-brief"
    private const val SHOWN_MS = 3 * 60_000L
    private const val SOUND_AFTER_MS = 6_000L
    private val TRIES_MS = listOf(0L, 20_000L, 40_000L)
    private val scope = CoroutineScope(SupervisorJob() + Dispatchers.Main)
    private var job: Job? = null
    @Volatile private var watching = false

    /** Watch Android Auto's projection state in the main process (app start and notification listener). */
    fun watch(context: Context) {
        if (watching) return
        val app = context.applicationContext
        // The briefs of all the drives before, one under the other in the conversation.
        ServerConfig.prefs(app).let { p ->
            if (!p.getBoolean(PREF_CLEARED, false)) {
                DanaConversation.clear(app, CarTalk.MAIN)
                p.edit { putBoolean(PREF_CLEARED, true) }
            }
        }
        Handler(Looper.getMainLooper()).post {
            if (watching) return@post
            watching = true
            var last: Int? = null
            runCatching {
                CarConnection(app).type.observeForever { type ->
                    val before = last
                    last = type
                    if (type == CarConnection.CONNECTION_TYPE_PROJECTION && before != type) onCarConnected(app)
                    if (type != CarConnection.CONNECTION_TYPE_PROJECTION) {
                        job?.cancel()
                        Shade.manager(app).cancel(NOTIFICATION_TAG, 1)
                    }
                }
            }.onFailure {
                watching = false
                Log.w(TAG, "Couldn't watch Android Auto connection", it)
            }
        }
    }

    private fun onCarConnected(app: Context) {
        val config = ServerConfig.load(app)
        if (!config.isConfigured) return
        job?.cancel()
        val since = SystemClock.elapsedRealtime()
        job = scope.launch {
            for (wait in TRIES_MS) {
                delay(wait)
                val brief = try { config.api().car.start() } catch (e: Exception) { if (e is CancellationException) throw e; continue }
                if (brief.say.isBlank()) return@launch
                if (!CarPresence.sessionOpen) show(app, brief.say)
                if (!brief.aloud) return@launch
                // The car takes the phone's sound a few seconds after it connects: before that the phone itself would speak.
                delay((SOUND_AFTER_MS - (SystemClock.elapsedRealtime() - since)).coerceAtLeast(0))
                CarSpeaker.once(app, brief.say)
                return@launch
            }
        }
    }

    private fun show(context: Context, text: String) {
        val title = context.getString(R.string.conversation_shortcut)
        // On the silent channel: the car's card alerts by its own importance.
        Shade.post(context, NOTIFICATION_TAG, 1, Shade.builder(context, Shade.KNOW).setContentTitle(title).setContentText(text)
            .setStyle(NotificationCompat.BigTextStyle().bigText(text)).setSilent(true).setLocalOnly(true).setAutoCancel(true).setTimeoutAfter(SHOWN_MS)
            .setContentIntent(PendingIntent.getActivity(context, NOTIFICATION_TAG.hashCode(), LiveActivities.openIntent(context, "/now/needs"),
                PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE))
            .extend(CarAppExtender.Builder().setContentTitle(title).setContentText(text)
                .setImportance(NotificationManagerCompat.IMPORTANCE_HIGH).setContentIntent(CarLinks.driveIntent(context)).build())
            .build(), null)
    }
}
