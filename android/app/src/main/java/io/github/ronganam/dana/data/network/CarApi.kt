package io.github.ronganam.dana.data.network

import io.github.ronganam.dana.data.network.ApiClient.Companion.enc
import okhttp3.Request

/** What only the car sends (phone flavor `car/`, docs/car.md). */
object CarApi {
    /** The voice WebSocket for the car (`/api/assistant/voice_stream`, surface `car`): 16 kHz mono PCM, then [ChatApi.voiceStop]. */
    fun voiceRequest(serverUrl: String, apiToken: String, sessionId: String = "main"): Request {
        val url = serverUrl.replaceFirst("http", "ws") +
            "/api/assistant/voice_stream?session_id=${enc(sessionId)}&device=phone&surface=${Surface.CAR}"
        return Request.Builder().url(url).bearerAuth(apiToken).build()
    }
}
