package io.github.ronganam.dana.data.network

import io.github.ronganam.dana.data.network.ApiClient.Companion.enc
import kotlinx.serialization.Serializable
import kotlinx.serialization.json.JsonObject
import okhttp3.Request

/** What Dana says as a drive starts: [say] in the user's language, made to be heard (empty: nothing), [aloud] false to only show it. */
@Serializable
data class CarStart(val say: String = "", val aloud: Boolean = false)

class CarStartApi internal constructor(private val http: ApiClient) {
    /** Android Auto connected. Asking counts as telling: what is in the answer isn't told again on the next drive (`car_start_web.json`). */
    suspend fun start(): CarStart =
        http.jsonOrThrow(http.request("/api/car/start") { post(ApiClient.jsonBody(JsonObject(emptyMap()))) }, "Couldn't ask for the drive", CarStart.serializer())
}

/** What only the car sends (phone flavor `car/`, docs/car.md). */
object CarApi {
    /** The voice WebSocket for the car (`/api/assistant/voice_stream`, surface `car`): 16 kHz mono PCM, then [ChatApi.voiceStop]. */
    fun voiceRequest(serverUrl: String, apiToken: String, sessionId: String = "main"): Request {
        val url = serverUrl.replaceFirst("http", "ws") +
            "/api/assistant/voice_stream?session_id=${enc(sessionId)}&device=phone&surface=${Surface.CAR}"
        return Request.Builder().url(url).bearerAuth(apiToken).build()
    }
}
