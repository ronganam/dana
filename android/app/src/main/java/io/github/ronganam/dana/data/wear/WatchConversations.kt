package io.github.ronganam.dana.data.wear

import io.github.ronganam.dana.data.chat.ConversationPage
import io.github.ronganam.dana.data.chat.ConversationWords
import io.github.ronganam.dana.protocol.WearConversation
import io.github.ronganam.dana.protocol.WearConversationList

/**
 * The watch's conversation list from `GET /api/conversations`: the same words
 * as the phone's sheet ([ConversationWords]), clamped and trimmed to one
 * data-layer message (4 KB): the shared one first, then the newest, the
 * oldest dropped first when it doesn't fit.
 */
object WatchConversations {
    /** How many the watch asks for and shows: a glance, not an archive. */
    const val COUNT = 10
    const val MAX_TITLE_CHARS = 60
    const val MAX_LINE_CHARS = 90
    const val MAX_PAYLOAD_BYTES = 3800

    private fun clamp(text: String, max: Int): String = if (text.length <= max) text else text.take(max - 1).trimEnd() + "…"

    fun forWatch(page: ConversationPage): WearConversationList {
        val rows = page.items.take(COUNT + 1).mapTo(ArrayList()) { c ->
            WearConversation(
                id = c.id,
                title = clamp(if (c.isThread) "Dana" else ConversationWords.title(c), MAX_TITLE_CHARS),
                line = clamp(ConversationWords.line(c).text, MAX_LINE_CHARS),
                source = ConversationWords.source(c),
                needsYou = c.needsYou,
                thread = c.isThread,
                updatedAt = c.updatedAt ?: 0L,
            )
        }
        var out = WearConversationList(rows.toList())
        while (rows.size > 1 && out.byteSize() > MAX_PAYLOAD_BYTES) {
            rows.removeAt(rows.size - 1)
            out = WearConversationList(rows.toList())
        }
        return out
    }
}
