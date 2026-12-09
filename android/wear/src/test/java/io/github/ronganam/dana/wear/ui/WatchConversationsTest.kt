package io.github.ronganam.dana.wear.ui

import io.github.ronganam.dana.protocol.WearConversation
import io.github.ronganam.dana.protocol.WearConversationList
import io.github.ronganam.dana.protocol.WearConversationRef
import org.junit.Assert.assertArrayEquals
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

/** The watch's conversation list: its state, a row's line, and which conversation a request names. */
class WatchConversationsTest {
    private val thread = WearConversation("main", "Dana", "Dentist at 9:30", "Shared", thread = true, updatedAt = 1L)
    private val tg = WearConversation("tg_1", "Tell Gal I'm late", "Send a WhatsApp to Gal?", "Telegram", needsYou = true)
    private val web = WearConversation("web_k3", "Plan the trip", "You: what about Sunday?", "Web")

    @Test
    fun answeredListCountsWhatNeedsYou() {
        val state = WatchConversationsState().loading().answered(WearConversationList(listOf(thread, tg, web)))
        assertTrue(state.loaded)
        assertFalse(state.loading)
        assertEquals(1, state.needYou)
        assertEquals("Plan the trip", state.titleOf("web_k3"))
        assertNull(state.titleOf("gone"))
    }

    @Test
    fun anErrorKeepsTheRowsShown() {
        val shown = WatchConversationsState().answered(WearConversationList(listOf(thread, web)))
        val failed = shown.loading().answered(WearConversationList(error = "Server unreachable"))
        assertEquals(listOf("main", "web_k3"), failed.rows.map { it.id })
        assertEquals("Server unreachable", failed.error)
        assertEquals("Phone not found", WatchConversationsState().failed("Phone not found").error)
    }

    @Test
    fun aRowSaysWhatItWaitsForElseWhereFromAndItsWords() {
        assertEquals("Send a WhatsApp to Gal?", WatchConversationRules.supporting(tg))
        assertEquals("Web · You: what about Sunday?", WatchConversationRules.supporting(web))
        assertEquals("Dentist at 9:30", WatchConversationRules.supporting(thread))
        assertEquals("Raycast", WatchConversationRules.supporting(WearConversation("r", "Regex", "", "Raycast")))
    }

    @Test
    fun theThreadGoesOnTheWireAsBeforeAndOthersByTheirId() {
        assertNull(WatchConversationRules.wire("main"))
        assertNull(WatchConversationRules.wire(""))
        assertEquals("tg_1", WatchConversationRules.wire("tg_1"))
        assertEquals(WearConversationRef("tg_1"), WearConversationRef.decode(String(WatchConversationRules.ref("tg_1"))))
        assertArrayEquals(WearConversationRef("").encode().toByteArray(), WatchConversationRules.ref("main"))
    }

    @Test
    fun aDetailForAConversationLeftMeanwhileIsDropped() {
        assertTrue(WatchConversationRules.belongs("tg_1", "tg_1"))
        assertTrue(WatchConversationRules.belongs("main", "main"))
        assertTrue("an older phone names none", WatchConversationRules.belongs(null, "tg_1"))
        assertFalse(WatchConversationRules.belongs("main", "tg_1"))
        assertFalse(WatchConversationRules.belongs("tg_1", "main"))
    }
}
