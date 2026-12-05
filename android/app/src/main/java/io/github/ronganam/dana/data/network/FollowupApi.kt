package io.github.ronganam.dana.data.network

import io.github.ronganam.dana.data.models.ApprovalWords
import io.github.ronganam.dana.data.models.DanaReply
import io.github.ronganam.dana.data.models.FollowupStarted
import io.github.ronganam.dana.data.network.ApiClient.Companion.jsonBody
import kotlinx.serialization.Serializable
import kotlinx.serialization.json.JsonElement
import kotlinx.serialization.json.JsonObject

@Serializable
private data class DanaReplyWire(
    val kind: String = "answer",
    val runId: String = "",
    val sessionId: String = "main",
    val sessionTitle: String = "",
    val messageId: String = "",
    val title: String = "",
    val text: String = "",
    val asked: String = "",
    val callId: String = "",
    val card: ApprovalWords? = null,
    val options: TextList = emptyList(),
    val actions: TextList = emptyList(),
    val actionToken: String = "",
    val tokenExpiresAt: String = "",
    val open: String = "",
    val createdAt: String = "",
) {
    fun toModel() = DanaReply(
        kind, runId, sessionId.ifBlank { "main" }, sessionTitle, messageId, title.ifBlank { "Dana" }, text, asked, callId, card,
        options.filter(String::isNotBlank), actions, actionToken, tokenExpiresAt, open, createdAt
    )
}

/**
 * `POST /api/followup/reply`'s body. [input] `spoken` | `typed`; [surface] `car` when Android Auto
 * is connected, else `app` (server core/thread.py `SURFACES`). The token and the session both go:
 * with this device's credentials the server reads [sessionId], without them the token.
 */
@Serializable
data class FollowupReplyBody(
    val token: String,
    val sessionId: String,
    val text: String,
    val input: String,
    val surface: String,
    val device: String = "phone",
)

/** `POST /api/followup/answer`'s body: [action] `approve` | `deny` for the call [callId]. */
@Serializable
data class FollowupAnswerBody(
    val token: String,
    val sessionId: String,
    val callId: String,
    val action: String,
    val device: String = "phone",
)

@Serializable
private data class StartedWire(val sessionId: String = "", val runId: String = "")

/**
 * Answering a follow-up push (server `core/followup_api.py`). Both throw [ApiException] with the
 * server's error code as its message (`session_busy`, `gone`, `invalid`, `unauthorized`) or
 * [java.io.IOException] when unreachable.
 */
class FollowupApi(private val http: ApiClient) {

    /** Continue the session with the user's reply. */
    suspend fun reply(body: FollowupReplyBody): FollowupStarted =
        start("/api/followup/reply", jsonBody(FollowupReplyBody.serializer(), body))

    /** Approve / deny the call the session waits on. */
    suspend fun answer(body: FollowupAnswerBody): FollowupStarted =
        start("/api/followup/answer", jsonBody(FollowupAnswerBody.serializer(), body))

    private suspend fun start(path: String, body: okhttp3.RequestBody): FollowupStarted {
        val r = http.result(http.request(path) { post(body) })
        if (!r.ok) throw ApiException(r.code, r.error.ifBlank { "HTTP ${r.code}" })
        val w = ApiJson.decodeFromJsonElement(StartedWire.serializer(), r.json())
        return FollowupStarted(w.sessionId, w.runId)
    }

    companion object {
        /** The `dana_reply` push's data; null without text or a run (nothing to show). */
        fun parseReply(json: JsonElement): DanaReply? =
            runCatching { ApiJson.decodeFromJsonElement(DanaReplyWire.serializer(), json as JsonObject).toModel() }.getOrNull()
                ?.takeIf { it.text.isNotBlank() || it.title.isNotBlank() }
    }
}
