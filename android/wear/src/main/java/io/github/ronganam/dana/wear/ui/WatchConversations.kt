package io.github.ronganam.dana.wear.ui

import io.github.ronganam.dana.protocol.WatchTalk
import io.github.ronganam.dana.protocol.WearConversation
import io.github.ronganam.dana.protocol.WearConversationList
import io.github.ronganam.dana.protocol.WearConversationRef

/**
 * The watch's conversation list (side menu → Conversations): what the phone
 * sent ([WearConversationList], worded there from `GET /api/conversations`),
 * whether it is on its way, and why it isn't there.
 */
data class WatchConversationsState(
    val rows: List<WearConversation> = emptyList(),
    val loading: Boolean = false,
    val error: String? = null,
    val loaded: Boolean = false,
) {
    /** How many wait for the user (an approval, a choice, the step limit). */
    val needYou: Int get() = rows.count { it.needsYou }

    fun loading(): WatchConversationsState = copy(loading = true, error = null)

    /** The phone's answer: the rows, or its error (the rows already shown stay). */
    fun answered(list: WearConversationList): WatchConversationsState =
        if (list.error != null) copy(loading = false, error = list.error)
        else WatchConversationsState(rows = list.items, loading = false, error = null, loaded = true)

    fun failed(reason: String): WatchConversationsState = copy(loading = false, error = reason)

    fun titleOf(id: String): String? = rows.firstOrNull { it.id == id }?.title?.takeIf { it.isNotBlank() }
}

/** The pure rules of picking a conversation on the watch (tested in `WatchConversationsTest`). */
object WatchConversationRules {
    const val THREAD_ID = "main"

    fun isThread(id: String): Boolean = id.isBlank() || id == THREAD_ID

    /**
     * A row's one line: what it waits for when it needs you, else where it came
     * from and its latest words ("Telegram · You: on my way"); the shared one
     * just its words.
     */
    fun supporting(row: WearConversation): String = when {
        row.needsYou -> row.line
        row.thread -> row.line
        row.line.isBlank() -> row.source
        row.source.isBlank() -> row.line
        else -> "${row.source} · ${row.line}"
    }

    /** What the watch sends as `conversation` for [id]: nothing for the shared thread (its wire stays as it was). */
    fun wire(id: String): String? = if (isThread(id)) null else id

    /** The payload naming [id] (a conversation's detail, a voice turn; "" = the shared thread); [talk]: a voice turn that starts a chat about it. */
    fun ref(id: String, talk: WatchTalk? = null): ByteArray = WearConversationRef(wire(id).orEmpty(), talk).encode().toByteArray()

    /**
     * Whether a detail reply for [replyId] belongs on the screen showing [shownId]
     * (a reply for a conversation left meanwhile is dropped; an older phone names none).
     */
    fun belongs(replyId: String?, shownId: String): Boolean =
        replyId.isNullOrBlank() || (isThread(replyId) && isThread(shownId)) || replyId == shownId
}
