package io.github.ronganam.dana.car

import android.content.Context
import android.os.SystemClock
import android.util.Log
import io.github.ronganam.dana.data.models.HomeControls
import io.github.ronganam.dana.data.models.HomeTile
import io.github.ronganam.dana.data.models.Loop
import io.github.ronganam.dana.data.models.NowPayload
import io.github.ronganam.dana.data.models.ZoneItem
import io.github.ronganam.dana.data.network.ApiException
import io.github.ronganam.dana.data.network.HomeApi
import io.github.ronganam.dana.data.network.LoopsApi
import io.github.ronganam.dana.data.network.NowApi
import io.github.ronganam.dana.data.network.ServerConfig
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.async
import kotlinx.coroutines.coroutineScope
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.update
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.withContext
import java.io.File

/** What the car's tabs show. [loaded]: something was read, from the server or kept; [offline]: the last try failed. */
data class CarSnapshot(
    val now: NowPayload? = null,
    val loops: List<Loop> = emptyList(),
    val home: HomeControls? = null,
    val zones: List<ZoneItem> = emptyList(),
    val loaded: Boolean = false,
    val offline: Boolean = false,
)

/**
 * The car's reads, kept for a start without reception (an underground car park): the last answers in
 * memory and in the app's cache folder, for the server they came from. Each of the four stands alone:
 * one that fails keeps what it had, one the user doesn't have (403, 404) is empty.
 */
object CarData {
    private const val TAG = "CarData"
    private val state = MutableStateFlow(CarSnapshot())
    val snapshot: StateFlow<CarSnapshot> = state
    private val refreshing = Mutex()
    private var owner = ""
    /** What just went, by when: a read that was already on its way still has it. */
    private val gone = java.util.concurrent.ConcurrentHashMap<String, Long>()
    @Volatile private var tappedAt = 0L

    /** Read everything again; what was kept shows until then. False when the server could not be asked. */
    suspend fun refresh(context: Context): Boolean {
        val app = context.applicationContext
        val cfg = ServerConfig.load(app)
        if (!cfg.isConfigured) { state.value = CarSnapshot(); owner = ""; return false }
        if (!refreshing.tryLock()) return true
        try {
            val asked = SystemClock.elapsedRealtime()
            gone.entries.removeIf { it.value < asked - GONE_MS }
            // Kept answers are this pairing's only: another server or user starts empty.
            val key = Integer.toHexString((cfg.url + " " + cfg.token).hashCode())
            if (owner != key) {
                owner = key
                state.value = CarSnapshot()
                val kept = withContext(Dispatchers.IO) { Part.entries.associateWith { read(app, key, it) } }
                if (kept.values.any { it != null }) state.value = kept.entries.fold(CarSnapshot(loaded = true)) { s, (part, text) -> text?.let { s.with(part, it) } ?: s }
            }
            val api = cfg.api()
            val answers = coroutineScope {
                Part.entries.map { part ->
                    async {
                        part to runCatching {
                            when (part) {
                                Part.NOW -> api.now.nowText()
                                Part.LOOPS -> api.loops.waitingText()
                                Part.HOME -> api.home.carText()
                                Part.ZONES -> api.tasks.zonesText()
                            }
                        }
                    }
                }.map { it.await() }
            }
            var reached = false
            val texts = mutableListOf<Pair<Part, String>>()
            for ((part, answer) in answers) {
                val e = answer.exceptionOrNull()
                if (e is CancellationException) throw e
                val text = answer.getOrNull() ?: if (e is ApiException && (e.code == 403 || e.code == 404)) part.empty else null
                if (text == null) { Log.i(TAG, "No ${part.name}: ${e?.message}"); continue }
                reached = true
                // A tile switched since this was asked is newer than the answer.
                if (part != Part.HOME || tappedAt < asked) texts += part to text
                withContext(Dispatchers.IO) { write(app, key, part, text) }
            }
            state.update { s ->
                val read = texts.fold(s) { all, (part, text) -> all.with(part, text) }.copy(loaded = s.loaded || reached, offline = !reached)
                gone.filterValues { it >= asked - LAG_MS }.keys.fold(read) { all, id -> all.without(id) }
            }
            return reached
        } finally {
            refreshing.unlock()
        }
    }

    /** A Home button's state after it was tapped. */
    fun put(tile: HomeTile) {
        tappedAt = SystemClock.elapsedRealtime()
        state.update { s -> s.home?.let { h -> s.copy(home = h.copy(pinned = h.pinned.map { if (it.entityId == tile.entityId) tile else it })) } ?: s }
    }

    /** Someone was answered: they leave the list at once. */
    fun answered(loopId: String) = gone("loop:$loopId")

    /** Something was answered or done: its row leaves at once ([id]: a Now item's, a task's, `held:` a request's, `loop:` a person's). */
    fun gone(id: String) {
        gone[id] = SystemClock.elapsedRealtime()
        state.update { it.without(id) }
    }

    private fun CarSnapshot.without(id: String): CarSnapshot = copy(
        loops = loops.filterNot { "loop:${it.id}" == id },
        now = now?.copy(
            items = now.items.filterNot { it.id == id || it.ref?.let { r -> r.type == "task" && r.id == id } == true },
            held = now.held.filterNot { "held:${it.id}" == id },
            line = now.line?.let { l -> l.copy(ahead = l.ahead.map { p -> p.copy(items = p.items.filterNot { i -> i.ref?.type == "task" && i.ref.id == id }) }) },
        ),
    )

    /** A read asked this long after something went may still have it: the server answers from what it had. */
    private const val LAG_MS = 2_000L
    private const val GONE_MS = 60_000L

    private enum class Part(val empty: String) { NOW("{}"), LOOPS("{}"), HOME("{}"), ZONES("[]") }

    /** One answer laid in; one that can't be read keeps what was there. */
    private fun CarSnapshot.with(part: Part, text: String): CarSnapshot = runCatching {
        when (part) {
            Part.NOW -> copy(now = NowApi.parse(text))
            Part.LOOPS -> copy(loops = LoopsApi.parse(text).loops)
            Part.HOME -> copy(home = HomeApi.parse(text))
            Part.ZONES -> copy(zones = io.github.ronganam.dana.data.network.TasksApi.parseZones(text))
        }
    }.getOrElse { Log.w(TAG, "Unreadable $part", it); this }

    private fun file(context: Context, key: String, part: Part) = File(File(context.cacheDir, "car"), "$key-${part.name.lowercase()}.json")

    private fun read(context: Context, key: String, part: Part): String? =
        runCatching { file(context, key, part).takeIf { it.exists() }?.readText() }.getOrNull()

    private fun write(context: Context, key: String, part: Part, text: String) {
        runCatching { file(context, key, part).also { it.parentFile?.mkdirs() }.writeText(text) }.onFailure { Log.w(TAG, "Couldn't keep $part", it) }
    }
}
