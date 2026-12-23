package io.github.ronganam.dana.car

import android.content.Context
import android.os.Handler
import android.os.Looper
import android.util.Log
import androidx.car.app.connection.CarConnection
import androidx.core.content.edit
import io.github.ronganam.dana.R
import io.github.ronganam.dana.data.network.ServerConfig
import io.github.ronganam.dana.push.DanaConversation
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
 * can use ([CarBriefRules]: approvals, the next event, who waits), which opens the Drive tab. Quiet
 * when there is nothing, when Dana is already open there, and at most once an hour. A car park has no
 * reception, so it tries again after 20 seconds and after a minute.
 */
object CarBrief {
    private const val TAG = "CarBrief"
    private const val PREF_LAST_AT = "car_brief_last_at"
    private val TRIES_MS = listOf(0L, 20_000L, 40_000L)
    private val scope = CoroutineScope(SupervisorJob() + Dispatchers.Main)
    private var job: Job? = null
    @Volatile private var watching = false

    /** Watch Android Auto's projection state in the main process (app start and notification listener). */
    fun watch(context: Context) {
        if (watching) return
        val app = context.applicationContext
        Handler(Looper.getMainLooper()).post {
            if (watching) return@post
            watching = true
            var last: Int? = null
            runCatching {
                CarConnection(app).type.observeForever { type ->
                    val before = last
                    last = type
                    if (type == CarConnection.CONNECTION_TYPE_PROJECTION && before != type) onCarConnected(app)
                    if (type != CarConnection.CONNECTION_TYPE_PROJECTION) job?.cancel()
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
                DanaConversation.showLocal(app, CarTalk.MAIN, format(app, facts), alert = true, carIntent = CarLinks.driveIntent(app))
                return@launch
            }
        }
    }

    private fun format(context: Context, facts: BriefFacts): String = listOfNotNull(
        facts.event?.let { (title, at) -> context.getString(R.string.car_brief_event, title, at) },
        facts.approvals.takeIf { it > 0 }?.let { context.resources.getQuantityString(R.plurals.car_brief_approvals, it, it) },
        facts.people.takeIf { it.isNotEmpty() }?.let { context.getString(R.string.car_brief_people, it.joinToString(", ")) },
    ).joinToString(" ")
}
