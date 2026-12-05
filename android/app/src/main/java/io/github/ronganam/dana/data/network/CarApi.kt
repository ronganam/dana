package io.github.ronganam.dana.data.network

import io.github.ronganam.dana.data.chat.UndoAction
import io.github.ronganam.dana.data.models.CarPhrase
import io.github.ronganam.dana.data.models.OpenLoop
import io.github.ronganam.dana.data.models.PhraseRun
import io.github.ronganam.dana.data.network.ApiClient.Companion.enc
import io.github.ronganam.dana.data.network.ApiClient.Companion.jsonBody
import kotlinx.serialization.Serializable
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.intOrNull
import kotlinx.serialization.json.jsonPrimitive
import kotlinx.serialization.json.put
import okhttp3.Request

@Serializable
private data class PhraseWire(
    val id: String = "",
    val phrase: String = "",
    val does: String = "",
    val tool: String = "",
    val reply: String = "",
    val timesUsed: Int = 0,
) {
    fun toModel(): CarPhrase? = if (id.isBlank() || phrase.isBlank()) null else CarPhrase(id, phrase, does, tool, reply, timesUsed)
}

@Serializable
private data class CarHomeWire(val phrases: LenientList<PhraseWire> = emptyList())

@Serializable
private data class CarUndoWire(val id: String = "", val label: String = "")

@Serializable
private data class PhraseRunWire(val ok: Boolean = false, val reply: String = "", val error: String = "", val undos: LenientList<CarUndoWire> = emptyList()) {
    fun toModel() = PhraseRun(ok, reply.ifBlank { error }, undos.filter { it.id.isNotBlank() }.map { UndoAction(it.id, it.label.ifBlank { "Undo" }) })
}

@Serializable
private data class CarLoopWire(
    val id: String = "",
    val direction: String = "",
    val state: String = "",
    val who: String = "",
    val title: String = "",
    val deadline: OptString = null,
    val count: Int = 1,
    val nudged: Boolean = false,
) {
    fun toModel(): OpenLoop? = if (id.isBlank()) null else
        OpenLoop(id, direction == "waiting_on_me", who, title, deadline.orEmpty(), count, nudged)
}

@Serializable
private data class CarLoopsWire(val loops: LenientList<CarLoopWire> = emptyList())

/**
 * What the car reads beyond the other areas: its Home buttons (server core/actions_api.py) and the
 * open loops (addons/phone/loops_api.py; 403 `not_connected` without the phone add-on).
 * Throws [ApiException] / [java.io.IOException] like every area.
 */
class CarApi(private val http: ApiClient) {

    /** `GET /api/car/home`: the most used learned phrases that can run now. */
    suspend fun phrases(): List<CarPhrase> = parseHome(http.text(http.request("/api/car/home"), "Couldn't load Home", "{}"))

    /** `POST /api/shortcuts/{id}/run`: run the phrase's stored call now; 404 when it is no longer learned. */
    suspend fun run(id: String): PhraseRun {
        val r = http.result(http.request("/api/shortcuts/${enc(id)}/run") { post(ApiClient.jsonBody(kotlinx.serialization.json.JsonObject(emptyMap()))) })
        if (r.code == 404) throw ApiException(404, r.error.ifBlank { "That phrase is no longer learned." })
        if (!r.ok) throw ApiException(r.code, "Couldn't run it (HTTP ${r.code})")
        return parseRun(r.body)
    }

    /** `GET /api/loops?state=open`: open loops, proposals first, then oldest. */
    suspend fun openLoops(): List<OpenLoop> = parseLoops(http.text(http.request("/api/loops?state=open"), "Couldn't load open loops", "{}"))

    /**
     * Send a spoken car message (`POST /api/assistant/message` with `input: "spoken"`,
     * `surface: "car"`) when falling back to phone speech recognition, and follow its SSE run.
     */
    suspend fun sendSpoken(message: String, sessionId: String = "main", onFrame: (RunEvent, Int?) -> Unit) {
        val body = buildJsonObject {
            put("session_id", sessionId)
            put("message", message)
            put("device", "phone")
            put("input", "spoken")
            put("surface", "car")
        }
        follow(http.request("/api/assistant/message") { post(jsonBody(body)) }, onFrame)
    }

    /** Run a spoken message the speech check ignored (`POST /api/assistant/run_anyway`) and follow its SSE run. */
    suspend fun runAnyway(seq: Int, sessionId: String = "main", onFrame: (RunEvent, Int?) -> Unit) {
        val body = buildJsonObject {
            put("session_id", sessionId)
            put("seq", seq)
        }
        follow(http.request("/api/assistant/run_anyway") { post(jsonBody(body)) }, onFrame)
    }

    private suspend fun follow(request: Request, onFrame: (RunEvent, Int?) -> Unit) =
        http.stream(request, onError = { code, body ->
            if (code == 409) throw SessionBusyException(null)
            val msg = HttpResult(code, body.take(300)).error.ifEmpty { "HTTP $code" }
            throw ApiException(code, msg)
        }) { _, data ->
            parseCarEvent(data)?.let { (e, seq) -> onFrame(e, seq) }
        }

    companion object {
        /** The voice WebSocket for the car (`/api/assistant/voice_stream?session_id=...&device=phone&surface=car`). */
        fun voiceRequest(serverUrl: String, apiToken: String, sessionId: String = "main"): Request {
            val url = serverUrl.replaceFirst("http", "ws") +
                "/api/assistant/voice_stream?session_id=${enc(sessionId)}&device=phone&surface=car"
            return Request.Builder().url(url).bearerAuth(apiToken).build()
        }

        /** One stream or voice-socket frame plus `message_seq` for `ignored` events. */
        fun parseCarEvent(data: String): Pair<RunEvent, Int?>? {
            val event = ChatApi.parseEvent(data) ?: return null
            val seq = if (event.type == "ignored") {
                runCatching { (ApiJson.parseToJsonElement(data) as? JsonObject)?.get("message_seq")?.jsonPrimitive?.intOrNull }.getOrNull()
            } else null
            return event to seq
        }

        fun parseHome(text: String): List<CarPhrase> =
            ApiJson.decodeFromString(CarHomeWire.serializer(), text.ifBlank { "{}" }).phrases.mapNotNull { it.toModel() }

        fun parseRun(text: String): PhraseRun = ApiJson.decodeFromString(PhraseRunWire.serializer(), text.ifBlank { "{}" }).toModel()

        fun parseLoops(text: String): List<OpenLoop> =
            ApiJson.decodeFromString(CarLoopsWire.serializer(), text.ifBlank { "{}" }).loops.mapNotNull { it.toModel() }
    }
}
