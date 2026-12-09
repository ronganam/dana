package io.github.ronganam.dana.data.wear

import io.github.ronganam.dana.data.chat.Conversation
import io.github.ronganam.dana.data.chat.ConversationPage
import io.github.ronganam.dana.data.network.ConversationsApi
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

/** The phone words the watch's conversation list from `GET /api/conversations` (the server's fixture) and fits it in one message. */
class WatchConversationsTest {

    @Test
    fun fixtureBecomesTheWatchList() {
        val page = ConversationsApi.parse(javaClass.classLoader!!.getResource("conversations_web.json")!!.readText())
        val list = WatchConversations.forWatch(page)
        assertEquals(page.items.map { it.id }, list.items.map { it.id })
        val main = list.items[0]
        assertTrue(main.thread)
        assertEquals("Dana", main.title)
        assertEquals("Shared", main.source)
        val tg = list.items[1]
        assertTrue(tg.needsYou)
        assertEquals("Telegram", tg.source)
        assertEquals(page.items[1].waitingTitle, tg.line)
        assertEquals("Asks: Which list?", list.items.single { it.id == "watch-7" }.line)
        assertTrue(list.items.all { it.line.length <= WatchConversations.MAX_LINE_CHARS })
    }

    @Test
    fun aLongListIsTrimmedToOneMessageKeepingTheNewest() {
        val long = "א".repeat(400)
        val items = listOf(Conversation("main", isThread = true, title = "Dana")) +
            (1..40).map { Conversation("s$it", title = long, snippet = long) }
        val list = WatchConversations.forWatch(ConversationPage(items, hasMore = true))
        assertTrue(list.byteSize() <= WatchConversations.MAX_PAYLOAD_BYTES)
        assertEquals("main", list.items.first().id)
        assertEquals("s1", list.items[1].id)
        assertTrue(list.items.size <= WatchConversations.COUNT + 1)
        assertTrue(list.items.all { it.title.length <= WatchConversations.MAX_TITLE_CHARS })
    }
}
