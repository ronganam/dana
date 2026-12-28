package io.github.ronganam.dana.widgets

import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.content.IntentFilter
import android.util.Log
import androidx.core.content.ContextCompat
import androidx.core.content.edit
import androidx.glance.appwidget.GlanceAppWidgetManager
import io.github.ronganam.dana.data.models.NowPayload
import io.github.ronganam.dana.data.network.NowApi
import io.github.ronganam.dana.push.IdeasShade
import io.github.ronganam.dana.data.network.ServerConfig
import io.github.ronganam.dana.ui.theme.ThemeSettings
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.Job
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.launch
import java.io.File
import java.time.Instant
import java.time.LocalDateTime
import java.time.ZoneId

/**
 * What the day's widgets draw from: the last day heard, when that was, the minute they are drawn for, what was just
 * answered here ([gone]) and the answer waiting for its second tap ([armed]).
 */
data class WidgetState(
    val payload: NowPayload? = null, val readAt: LocalDateTime? = null, val now: LocalDateTime = LocalDateTime.now(),
    val gone: Map<String, Long> = emptyMap(), val armed: String? = null, val kept: Map<String, Kept> = emptyMap()
) {
    val needs: List<WidgetDay.Need> get() = WidgetDay.needs(payload, gone.keys)
    val moment: WidgetDay.Moment get() = WidgetDay.moment(payload, now, readAt)
    val look: WidgetLook get() = WidgetLook.of(moment.tone, ThemeSettings.mode)
}

/**
 * The day on the home screen (docs/widgets.md). The last `GET /api/now` is kept whole in a file, so the widgets work
 * offline and after a restart, and are drawn anew for the minute it is: at every fifth minute and whenever something
 * begins or ends while the screen is on ([watch]: the system's own minute tick, which costs nothing with the screen
 * off), and read again when the phone is unlocked and the day is older than [STALE_MIN].
 */
object WidgetStore {
    private const val TAG = "WidgetStore"
    private const val STALE_MIN = 3L
    private const val REDRAW_EVERY_MIN = 5
    /** An answer given here is left out until the server's list has had time to follow. */
    private const val GONE_MS = 120_000L
    private const val ARMED_MS = 6_000L

    private val scope = CoroutineScope(SupervisorJob() + Dispatchers.Default)
    private val _state = MutableStateFlow(WidgetState())
    val state: StateFlow<WidgetState> = _state
    @Volatile private var loaded = false
    @Volatile private var watching = false
    private var readJob: Job? = null
    private var armedJob: Job? = null

    private fun file(context: Context) = File(context.filesDir, "widget_now.json")

    /** Read the kept day once per process; every widget calls it before it draws. */
    @Synchronized
    fun load(context: Context) {
        ThemeSettings.load(context)
        if (!loaded) {
            loaded = true
            val f = file(context)
            val payload = runCatching { if (f.exists()) NowApi.parse(f.readText()) else null }
                .onFailure { Log.w(TAG, "Kept day unreadable", it) }.getOrNull()
            _state.value = _state.value.copy(payload = payload, readAt = if (payload == null) null else LocalDateTime.ofInstant(Instant.ofEpochMilli(f.lastModified()), ZoneId.systemDefault()), kept = KeptStore.load(context))
        }
        tick()
    }

    private fun tick() { _state.value = _state.value.let { s -> s.copy(now = LocalDateTime.now(), gone = s.gone.filterValues { System.currentTimeMillis() - it < GONE_MS }) } }

    /** The day as the server just said it ([raw], asked for at [askedAt]), kept and drawn. */
    suspend fun heard(context: Context, raw: String, askedAt: Long): NowPayload {
        val payload = NowApi.parse(raw)
        IdeasShade.inStep(context, payload, askedAt)
        load(context)
        runCatching { file(context).writeText(raw) }.onFailure { Log.w(TAG, "Day not kept", it) }
        ThemeSettings.follow(context, payload.line?.moment?.tone)
        _state.value = _state.value.copy(payload = payload, readAt = LocalDateTime.now())
        return payload
    }

    /** Draw what depends on the time or the day. */
    suspend fun redraw(context: Context) {
        load(context)
        DanaWidgetsImpl.updateDay(context)
    }

    fun redrawSoon(context: Context) { scope.launch { redraw(context) } }

    /** Read the day again and draw it, once for calls that come together. */
    @Synchronized
    fun refresh(context: Context, after: Long = 600) {
        readJob?.cancel()
        readJob = scope.launch {
            delay(after)
            try {
                val config = ServerConfig.load(context)
                val askedAt = System.currentTimeMillis()
                if (config.isConfigured) heard(context, config.api().now.nowText(), askedAt)
            } catch (e: CancellationException) {
                throw e
            } catch (e: Exception) {
                Log.d(TAG, "Day not read: ${e.message}")
            }
            redraw(context)
        }
    }

    /** [key] was answered here. */
    suspend fun answered(context: Context, key: String) {
        _state.value = _state.value.let { it.copy(gone = it.gone + (key to System.currentTimeMillis()), armed = null) }
        redraw(context)
    }

    /** It did not go: it is asked again. */
    fun notAnswered(context: Context, key: String) {
        _state.value = _state.value.let { it.copy(gone = it.gone - key) }
        redrawSoon(context)
    }

    /** The first tap on Send: for a few seconds the button asks for the second one. */
    suspend fun arm(context: Context, key: String) {
        _state.value = _state.value.copy(armed = key)
        redraw(context)
        armedJob?.cancel()
        armedJob = scope.launch {
            delay(ARMED_MS)
            if (_state.value.armed == key) { _state.value = _state.value.copy(armed = null); redraw(context) }
        }
    }

    fun kept(change: (Map<String, Kept>) -> Map<String, Kept>): Map<String, Kept> {
        _state.value = _state.value.let { it.copy(kept = change(it.kept)) }
        return _state.value.kept
    }

    /** Another pairing: nothing of the old one stays. */
    fun forget(context: Context) {
        file(context).delete()
        KeptStore.forget(context)
        loaded = true
        _state.value = WidgetState()
    }

    private val receiver = object : BroadcastReceiver() {
        override fun onReceive(context: Context, intent: Intent) {
            val app = context.applicationContext
            scope.launch {
                if (!DanaWidgetsImpl.anyDay(app)) return@launch
                val s = _state.value
                val now = LocalDateTime.now()
                when (intent.action) {
                    Intent.ACTION_TIME_TICK ->
                        if (now.minute % REDRAW_EVERY_MIN == 0 || WidgetDay.changed(s.payload, s.now, now)) redraw(app)
                    Intent.ACTION_SCREEN_ON -> if (s.now.plusMinutes(1).isBefore(now)) redraw(app)
                    else -> {   // unlocked, or the clock or its zone was changed
                        if (s.now.plusMinutes(1).isBefore(now)) redraw(app)
                        if (s.readAt?.plusMinutes(STALE_MIN)?.isAfter(now) != true) { refresh(app, after = 0); KeptStore.refreshAll(app) }
                    }
                }
            }
        }
    }

    /** Follow the clock while the screen is on. Registered with the unlock watcher, by the process Android keeps bound. */
    @Synchronized
    fun watch(context: Context) {
        if (watching) return
        val filter = IntentFilter().apply {
            addAction(Intent.ACTION_TIME_TICK); addAction(Intent.ACTION_SCREEN_ON); addAction(Intent.ACTION_USER_PRESENT)
            addAction(Intent.ACTION_TIME_CHANGED); addAction(Intent.ACTION_TIMEZONE_CHANGED)
        }
        // USER_PRESENT comes from SystemUI, which a not-exported receiver never hears; all of them are protected broadcasts.
        runCatching { ContextCompat.registerReceiver(context.applicationContext, receiver, filter, ContextCompat.RECEIVER_EXPORTED); watching = true }
            .onFailure { Log.w(TAG, "Couldn't follow the clock", it) }
    }
}
