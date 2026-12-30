package io.github.ronganam.dana.car

import android.app.PendingIntent
import android.content.Context
import android.os.Handler
import android.os.Looper
import android.util.Log
import androidx.car.app.connection.CarConnection
import androidx.car.app.notification.CarAppExtender
import androidx.core.app.NotificationCompat
import androidx.core.app.NotificationManagerCompat
import androidx.core.content.edit
import io.github.ronganam.dana.R
import io.github.ronganam.dana.data.network.ServerConfig
import io.github.ronganam.dana.push.DanaConversation
import io.github.ronganam.dana.push.LiveActivities
import io.github.ronganam.dana.push.Shade
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.Job
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch
import java.time.LocalTime
import java.time.ZoneId

/**
 * The start of a drive: when Android Auto connects, one card on the car's screen with what this drive
 * can use ([CarBriefRules]: approvals, the next event, who waits), which opens the Drive tab. It is for the
 * car alone: on the phone it is silent and goes after [SHOWN_MS] or with the drive, and it is no line of the conversation with
 * Dana, where every drive's stayed (up to 10.25). Quiet
 * when there is nothing, when Dana is already open there, and at most once an hour. A car park has no
 * reception, so it tries again after 20 seconds and after a minute.
 */
object CarBrief {
    private const val TAG = "CarBrief"
    private const val PREF_LAST_AT = "car_brief_last_at"
    private const val PREF_CLEARED = "car_brief_cleared"
    private const val NOTIFICATION_TAG = "car-brief"
    private const val SHOWN_MS = 3 * 60_000L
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
        if (!ServerConfig.load(app).isConfigured) return
        if (!CarBriefRules.due(ServerConfig.prefs(app).getLong(PREF_LAST_AT, 0L), System.currentTimeMillis())) return
        job?.cancel()
        job = scope.launch {
            for (wait in TRIES_MS) {
                delay(wait)
                val read = try { CarData.refresh(app) } catch (e: Exception) { if (e is kotlinx.coroutines.CancellationException) throw e; false }
                if (!read) continue
                val s = CarData.snapshot.value
                val now = System.currentTimeMillis()
                val facts = CarBriefRules.facts(s.now, s.loops, LocalTime.now(), now, ZoneId.systemDefault())
                if (facts.isEmpty || CarPresence.sessionOpen) return@launch
                ServerConfig.prefs(app).edit { putLong(PREF_LAST_AT, now) }
                show(app, format(app, facts))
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

    private fun format(context: Context, facts: BriefFacts): String = listOfNotNull(
        facts.event?.let { (title, at) -> context.getString(R.string.car_brief_event, title, at) },
        facts.approvals.takeIf { it > 0 }?.let { context.resources.getQuantityString(R.plurals.car_brief_approvals, it, it) },
        facts.people.takeIf { it.isNotEmpty() }?.let { context.getString(R.string.car_brief_people, it.joinToString(", ")) },
    ).joinToString(" ")
}
