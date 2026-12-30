package io.github.ronganam.dana.calls

import io.github.ronganam.dana.data.models.CallTurn
import io.github.ronganam.dana.data.models.PhoneCall
import io.github.ronganam.dana.data.network.ApiJson
import io.github.ronganam.dana.ui.screens.calls.ChatSide
import io.github.ronganam.dana.ui.screens.calls.chatOf
import io.github.ronganam.dana.ui.screens.calls.said
import io.github.ronganam.dana.ui.viewmodels.CallsController.CallTranscript
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

/** An open call as a chat, from the server's own payload (server/tests/fixtures/call_web.json). */
class CallConversationTest {
    private val call = ApiJson.decodeFromString(PhoneCall.serializer(), javaClass.classLoader!!.getResource("call_web.json")!!.readText())

    @Test
    fun `a third voice names everyone on the other side`() {
        val chat = chatOf(call.turns)
        assertEquals(listOf(ChatSide.ME, ChatSide.THEM, ChatSide.THEM, ChatSide.NOTE, ChatSide.ME), chat.map { it.side })
        assertEquals(listOf(null, "Maya", "Gal", null, null), chat.map { it.name })
        assertEquals(listOf(false, false, true, false, false), chat.map { it.ownHue })
        assertTrue(call.copyText!!.startsWith("# Phone call: The kitchen quote"))
        assertFalse(call.canNameSpeakers)
    }

    @Test
    fun `two voices need no names over the bubbles`() {
        val chat = chatOf(call.turns.filter { it.who != "other" })
        assertTrue(chat.all { it.name == null })
        assertEquals("Maya", chat[1].speaker)
    }

    @Test
    fun `an older server's transcript shows as words`() {
        assertEquals(listOf(CallTurn(text = "Hello?"), CallTurn(text = "Hi")), CallTranscript("c", "Hello?\n\n Hi ").said())
        assertTrue(CallTranscript("c", null).said().isEmpty())
    }
}
