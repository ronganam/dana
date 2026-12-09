package io.github.ronganam.dana.chat

import io.github.ronganam.dana.data.chat.Conversation
import io.github.ronganam.dana.data.chat.ConversationPage
import io.github.ronganam.dana.data.chat.ConversationWords
import io.github.ronganam.dana.data.network.ConversationsApi
import io.github.ronganam.dana.ui.viewmodels.ConversationListState
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

/**
 * The conversation list (`GET /api/conversations`): the server's captured
 * payload (`server/tests/fixtures/conversations_web.json`) decodes into the
 * models, a row's words, and paging in [ConversationListState].
 */
class ConversationsTest {

    private fun fixture() = ConversationsApi.parse(javaClass.classLoader!!.getResource("conversations_web.json")!!.readText())

    @Test
    fun fixtureDecodes() {
        val page = fixture()
        assertFalse(page.hasMore)
        val ids = page.items.map { it.id }
        assertEquals(listOf("main", "tg_4242", "web_k3j9x2qa", "6f1c2b9e-1111-4222-8333-944455556666", "watch-7", "raycast-mx1-abc"), ids)
        val main = page.items[0]
        assertTrue(main.isThread)
        assertEquals("Dana", main.title)
        assertEquals("dana", main.lastFrom)
        assertEquals(1796374900_000L, main.updatedAt)
        val tg = page.items[1]
        assertEquals("telegram", tg.source)
        assertTrue(tg.needsYou)
        assertEquals("approval", tg.waitingKind)
        assertTrue(tg.waitingTitle.isNotBlank())
        val fromCall = page.items[3]
        assertEquals("context", fromCall.source)
        assertEquals("call", fromCall.contextKind)
        assertEquals("idle", fromCall.status)
    }

    @Test
    fun rowWordsSayWhatItWaitsForAndWhereItCameFrom() {
        val byId = fixture().items.associateBy { it.id }
        val tg = byId.getValue("tg_4242")
        assertEquals(ConversationWords.Line(tg.waitingTitle, true), ConversationWords.line(tg))
        assertEquals("Telegram · 2 h ago", ConversationWords.meta(tg) { "2 h ago" })
        assertEquals(ConversationWords.Line("Stopped at its step limit", true), ConversationWords.line(byId.getValue("web_k3j9x2qa")))
        assertEquals(ConversationWords.Line("Asks: Which list?", true), ConversationWords.line(byId.getValue("watch-7")))
        assertEquals("Watching", ConversationWords.source(byId.getValue("watch-7")))
        val call = byId.getValue("6f1c2b9e-1111-4222-8333-944455556666")
        assertEquals("From a call", ConversationWords.source(call))
        assertEquals(ConversationWords.Line("You: What did Maya ask for?", false), ConversationWords.line(call))
        assertEquals(ConversationWords.Line("Dentist at 9:30 and lunch with Maya.", false), ConversationWords.line(byId.getValue("main")))
        assertEquals(3, ConversationWords.waiting(fixture().items))
        assertEquals(ConversationWords.Line("Working…", false), ConversationWords.line(Conversation("x", status = "running", snippet = "hi")))
        assertEquals("A chat", ConversationWords.title(Conversation("x")))
    }

    @Test
    fun pagesAppendWithoutDuplicatesAndKeepTheThreadFirst() {
        val first = ConversationPage(listOf(Conversation("main", isThread = true), Conversation("a"), Conversation("b")), hasMore = true)
        var state = ConversationListState().with(first, append = false)
        assertTrue(state.loaded)
        assertEquals(2, state.offset)
        // "b" moved down between pages; it isn't shown twice.
        state = state.with(ConversationPage(listOf(Conversation("b"), Conversation("c")), hasMore = false), append = true)
        assertEquals(listOf("main", "a", "b", "c"), state.items.map { it.id })
        assertFalse(state.hasMore)
        assertEquals("main", state.thread?.id)
        assertEquals(listOf("a", "b", "c"), state.others.map { it.id })
        // A refresh replaces the list.
        state = state.with(ConversationPage(listOf(Conversation("main", isThread = true), Conversation("d", title = "Trip")), false), append = false)
        assertEquals(listOf("main", "d"), state.items.map { it.id })
        assertEquals("Trip", state.titleOf("d"))
        assertNull(state.titleOf("a"))
    }
}
