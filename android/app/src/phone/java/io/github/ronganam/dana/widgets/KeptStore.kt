package io.github.ronganam.dana.widgets

import android.content.Context
import android.util.Log
import androidx.core.content.edit
import androidx.work.Constraints
import androidx.work.CoroutineWorker
import androidx.work.ExistingWorkPolicy
import androidx.work.NetworkType
import androidx.work.OneTimeWorkRequestBuilder
import androidx.work.WorkManager
import androidx.work.WorkerParameters
import androidx.work.workDataOf
import io.github.ronganam.dana.data.answerui.AnswerBlock
import io.github.ronganam.dana.data.network.ApiClient
import io.github.ronganam.dana.data.network.ApiException
import io.github.ronganam.dana.data.network.ApiJson
import io.github.ronganam.dana.data.network.LenientList
import io.github.ronganam.dana.data.network.ServerConfig
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch
import kotlinx.serialization.Serializable
import kotlinx.serialization.builtins.MapSerializer
import kotlinx.serialization.builtins.serializer
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.put
import java.time.Duration
import java.time.OffsetDateTime
import java.time.ZoneId
import java.time.format.DateTimeFormatter

/** One kept answer as the server sends it (server docs/kept.md; fixture `kept_web.json`). */
@Serializable
data class Kept(
    val id: String = "", val ask: String = "", val title: String = "", val state: String = WORKING, val error: String = "",
    val blocks: LenientList<AnswerBlock> = emptyList(), val at: String? = null
) {
    /** What this app can draw of it. */
    fun drawable() = copy(blocks = blocks.mapNotNull { it.shown() })

    /** When it was read, said only once that is worth knowing: "14:05", or the day of an older one. */
    fun atWords(now: OffsetDateTime = OffsetDateTime.now()): String? {
        val t = runCatching { OffsetDateTime.parse(at) }.getOrNull() ?: return null
        if (Duration.between(t, now).toMinutes() < 90) return null
        val local = t.atZoneSameInstant(ZoneId.systemDefault())
        return local.format(DateTimeFormatter.ofPattern(if (local.toLocalDate() == now.toLocalDate()) "HH:mm" else "d MMM"))
    }

    companion object { const val WORKING = "working"; const val READY = "ready"; const val FAILED = "failed" }
}

class KeptApi(private val http: ApiClient) {
    suspend fun ask(words: String): Kept = read(http.post("/api/kept", buildJsonObject { put("ask", words) }, "Couldn't ask Dana"))
    suspend fun get(id: String): Kept = read(http.jsonOrThrow(http.request("/api/kept/${ApiClient.enc(id)}"), "Couldn't read it"))
    suspend fun delete(id: String): Boolean = http.send(http.request("/api/kept/${ApiClient.enc(id)}") { delete() })
    private fun read(json: kotlinx.serialization.json.JsonElement): Kept = ApiJson.decodeFromJsonElement(Kept.serializer(), json).drawable()
}

/** Which answer each widget keeps (by its widget id), with its last answer for offline. */
object KeptStore {
    private const val TAG = "KeptStore"
    private const val KEY = "kept_widgets"
    private val scope = CoroutineScope(SupervisorJob() + Dispatchers.Default)
    private val format = MapSerializer(String.serializer(), Kept.serializer())

    fun load(context: Context): Map<String, Kept> = ServerConfig.prefs(context).getString(KEY, null)
        ?.let { runCatching { ApiJson.decodeFromString(format, it) }.getOrNull() }.orEmpty().mapValues { it.value.drawable() }

    private fun change(context: Context, by: (Map<String, Kept>) -> Map<String, Kept>) {
        WidgetStore.load(context)
        val all = WidgetStore.kept(by)
        ServerConfig.prefs(context).edit { putString(KEY, ApiJson.encodeToString(format, all)) }
    }

    fun forget(context: Context) = ServerConfig.prefs(context).edit(commit = true) { remove(KEY) }

    /** Widget [widget] keeps the answer to [words] from now on; what it kept before is let go. Throws when it couldn't be asked. */
    suspend fun ask(context: Context, widget: Int, words: String) {
        WidgetStore.load(context)
        val api = KeptApi(ServerConfig.load(context).api().http)
        val before = WidgetStore.state.value.kept["$widget"]
        val kept = api.ask(words)
        change(context) { it + ("$widget" to kept) }
        DanaWidgetsImpl.updateKept(context)
        before?.let { old -> runCatching { api.delete(old.id) }.onFailure { if (it is CancellationException) throw it } }
        KeptWorker.start(context, first = true)
    }

    fun refreshAll(context: Context) { if (WidgetStore.state.value.kept.isNotEmpty()) KeptWorker.start(context, first = false) }

    /** Read every kept answer again; true while one is still being found out. */
    suspend fun read(context: Context): Boolean {
        WidgetStore.load(context)
        val api = KeptApi(ServerConfig.load(context).api().http)
        WidgetStore.state.value.kept.forEach { (widget, old) ->
            val now = try {
                api.get(old.id)
            } catch (e: ApiException) {
                if (e.code == 404) old.copy(state = Kept.FAILED, error = "Dana doesn't keep this one any more. Tap to ask again.", blocks = emptyList()) else return@forEach
            } catch (e: CancellationException) {
                throw e
            } catch (e: Exception) {
                Log.d(TAG, "Not read: ${e.message}"); return@forEach
            }
            change(context) { all -> if (all[widget]?.id == old.id) all + (widget to now) else all }
        }
        DanaWidgetsImpl.updateKept(context)
        return WidgetStore.state.value.kept.values.any { it.state == Kept.WORKING }
    }

    /** The widgets [ids] were taken off the home screen: their answers are not kept for anybody. */
    fun removed(context: Context, ids: IntArray) {
        val app = context.applicationContext
        scope.launch {
            WidgetStore.load(app)
            val gone = ids.map { "$it" }.mapNotNull { WidgetStore.state.value.kept[it] }
            change(app) { all -> all - ids.map { "$it" }.toSet() }
            val api = KeptApi(ServerConfig.load(app).api().http)
            gone.forEach { k -> runCatching { api.delete(k.id) }.onFailure { Log.d(TAG, "Not deleted: ${it.message}") } }
        }
    }
}

/** Reads the kept answers; right after a question, until its answer is there. */
class KeptWorker(context: Context, params: WorkerParameters) : CoroutineWorker(context, params) {
    override suspend fun doWork(): Result {
        val until = System.currentTimeMillis() + if (inputData.getBoolean(FIRST, false)) WAIT_MS else 0
        while (KeptStore.read(applicationContext) && System.currentTimeMillis() < until) delay(2_500)
        return Result.success()
    }

    companion object {
        private const val FIRST = "first"
        private const val WAIT_MS = 120_000L

        fun start(context: Context, first: Boolean) {
            WorkManager.getInstance(context).enqueueUniqueWork("dana_kept", if (first) ExistingWorkPolicy.REPLACE else ExistingWorkPolicy.KEEP,
                OneTimeWorkRequestBuilder<KeptWorker>().setInputData(workDataOf(FIRST to first))
                    .setConstraints(Constraints.Builder().setRequiredNetworkType(NetworkType.CONNECTED).build()).build())
        }
    }
}
