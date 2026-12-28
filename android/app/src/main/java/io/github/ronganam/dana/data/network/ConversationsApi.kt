package io.github.ronganam.dana.data.network

import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.put
import io.github.ronganam.dana.data.chat.Conversation
import io.github.ronganam.dana.data.chat.ConversationPage
import kotlinx.serialization.Serializable

@Serializable
private data class WaitingWire(val kind: String = "", val title: String = "")

@Serializable
private data class ConversationWire(
    val sessionId: String = "",
    val thread: Boolean = false,
    val title: OptString = null,
    val snippet: OptString = null,
    val lastFrom: OptString = null,
    val status: String = "idle",
    val needsYou: Boolean = false,
    val waiting: WaitingWire? = null,
    val updatedAt: OptString = null,
    val source: String = "app",
    val contextKind: OptString = null,
) {
    fun toModel(): Conversation? = sessionId.takeIf { it.isNotBlank() }?.let {
        Conversation(
            id = sessionId, isThread = thread, title = title.orEmpty(), snippet = snippet.orEmpty(),
            lastFrom = lastFrom.orEmpty(), status = status, needsYou = needsYou && waiting != null,
            waitingKind = waiting?.kind.orEmpty(), waitingTitle = waiting?.title.orEmpty(),
            updatedAt = ChatApi.parseServerTimestamp(updatedAt), source = source, contextKind = contextKind,
        )
    }
}

@Serializable
private data class ConversationPageWire(val conversations: LenientList<ConversationWire> = emptyList(), val hasMore: Boolean = false)

/**
 * Every conversation of the user, from any device (`GET /api/conversations`,
 * server `docs/agent-actions.md` → "Every conversation, from every client"):
 * the shared thread first, then the rest newest first.
 */
class ConversationsApi(private val http: ApiClient) {

    /** [limit] sessions after [offset] (the thread comes first on the first page only). */
    /** A chat about something of the user's (`POST /api/chat/context`): its session. */
    suspend fun about(kind: String, id: String): String =
        http.post("/api/chat/context", buildJsonObject { put("kind", kind); put("id", id) }, "Couldn't open the chat").text("session_id")
            ?: throw java.io.IOException("No session")

    suspend fun list(limit: Int = PAGE, offset: Int = 0): ConversationPage =
        parse(http.text(http.request("/api/conversations?limit=$limit&offset=$offset"), "Couldn't load your conversations", "{}"))

    companion object {
        const val PAGE = 30

        /** A `GET /api/conversations` answer. */
        fun parse(text: String): ConversationPage {
            val w = ApiJson.decodeFromString(ConversationPageWire.serializer(), text.ifBlank { "{}" })
            return ConversationPage(w.conversations.mapNotNull { it.toModel() }, w.hasMore)
        }
    }
}
