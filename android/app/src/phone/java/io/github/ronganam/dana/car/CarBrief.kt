package io.github.ronganam.dana.car

import android.content.Context
import android.os.Handler
import android.os.Looper
import android.util.Log
import androidx.car.app.connection.CarConnection
import androidx.core.content.edit
import io.github.ronganam.dana.R
import io.github.ronganam.dana.data.network.NowApi
import io.github.ronganam.dana.data.network.ServerConfig
import io.github.ronganam.dana.push.DanaConversation
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.async
import kotlinx.coroutines.coroutineScope
import kotlinx.coroutines.launch
import java.time.Instant
import java.time.ZoneId
import java.time.format.DateTimeFormatter
import java.util.concurrent.atomic.AtomicBoolean

/**
 * The car connection moment: when Android Auto connects (`CarConnection.CONNECTION_TYPE_PROJECTION`),
 * Dana checks for anything that matters for the drive (approvals waiting, car reminders, the next
 * calendar event within 2 hours, open loops due) and posts one short "Dana" conversation
 * notification so Android Auto can read it aloud — quiet when there is nothing, and at most once
 * an hour ([CarBriefRules]).
 */
object CarBrief {
    private const val TAG = "CarBrief"
    private const val PREF_LAST_AT = "car_brief_last_at"
    private val TIME_FMT = DateTimeFormatter.ofPattern("HH:mm")
    private val scope = CoroutineScope(SupervisorJob() + Dispatchers.IO)
    private val running = AtomicBoolean(false)
    @Volatile private var watching = false
    @Volatile private var lastType: Int? = null

    /** Watch Android Auto's projection state in the main process (app start and notification listener). */
    fun watch(context: Context) {
        if (watching) return
        val app = context.applicationContext
        Handler(Looper.getMainLooper()).post {
            if (watching) return@post
            watching = true
            runCatching {
                CarConnection(app).type.observeForever { type ->
                    val prev = lastType
                    lastType = type
                    if (type == CarConnection.CONNECTION_TYPE_PROJECTION && prev != CarConnection.CONNECTION_TYPE_PROJECTION) {
                        onCarConnected(app)
                    }
                }
            }.onFailure {
                watching = false
                Log.w(TAG, "Couldn't watch Android Auto connection", it)
            }
        }
    }

    /** Triggered when Android Auto projects (from [watch] or [DanaCarSession]). */
    fun onCarConnected(context: Context) {
        val app = context.applicationContext
        val cfg = ServerConfig.load(app)
        if (!cfg.isConfigured) return
        val nowMs = System.currentTimeMillis()
        val lastAt = ServerConfig.prefs(app).getLong(PREF_LAST_AT, 0L)
        if (!CarBriefRules.due(lastAt, nowMs)) return
        if (!running.compareAndSet(false, true)) return
        scope.launch {
            try {
                val api = cfg.api()
                val (nowPayload, tasks, events, loops) = coroutineScope {
                    val nowDef = async { runCatching { NowApi.parse(api.now.nowText()) }.getOrNull() }
                    val tasksDef = async { runCatching { api.tasks.tasksDueSoon() }.getOrDefault(emptyList()) }
                    val eventsDef = async { runCatching { api.tasks.calendarEvents() }.getOrDefault(emptyList()) }
                    val loopsDef = async { runCatching { api.car.openLoops() }.getOrDefault(emptyList()) }
                    Quad(nowDef.await(), tasksDef.await(), eventsDef.await(), loopsDef.await())
                }
                val zone = ZoneId.systemDefault()
                val facts = CarBriefRules.facts(nowPayload, tasks, events, loops, nowMs, zone)
                if (facts.isEmpty) return@launch
                val text = format(app, facts, zone)
                if (text.isBlank()) return@launch
                ServerConfig.prefs(app).edit { putLong(PREF_LAST_AT, nowMs) }
                DanaConversation.showLocal(app, "main", text, alert = true)
                Log.i(TAG, "Posted car brief")
            } catch (e: Exception) {
                Log.w(TAG, "Couldn't build car brief", e)
            } finally {
                running.set(false)
            }
        }
    }

    internal fun format(context: Context, facts: BriefFacts, zone: ZoneId): String = buildList {
        if (facts.approvals > 0) {
            add(context.resources.getQuantityString(R.plurals.car_brief_approvals, facts.approvals, facts.approvals))
        }
        facts.event?.let { (title, at) ->
            val time = TIME_FMT.format(Instant.ofEpochMilli(at).atZone(zone))
            add(context.getString(R.string.car_brief_event, title, time))
        }
        if (facts.carReminders.isNotEmpty()) {
            add(context.getString(R.string.car_brief_car, facts.carReminders.joinToString(", ")))
        }
        if (facts.waiting.isNotEmpty()) {
            add(context.getString(R.string.car_brief_loops, facts.waiting.joinToString(", ")))
        }
    }.joinToString(" ")

    private data class Quad<A, B, C, D>(val a: A, val b: B, val c: C, val d: D)
}
