package io.github.ronganam.dana.chat

import io.github.ronganam.dana.data.chat.ChatHistoryCodec
import io.github.ronganam.dana.data.network.ApiJson
import io.github.ronganam.dana.data.network.ChatApi
import kotlinx.serialization.json.jsonArray
import kotlinx.serialization.json.jsonObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertTrue
import org.junit.Test

/** Every frame of the server's golden run stream (`server/tests/fixtures/golden.sse`) and `thread_web.json` read cleanly. */
class RunEventContractTest {
    private val frames = javaClass.classLoader!!.getResource("golden.sse")!!.readText()
        .lineSequence().filter { it.startsWith("data:") }.map { it.removePrefix("data:").trim() }.toList()

    @Test
    fun everyFrameParses() {
        val events = frames.map { assertNotNull(it, ChatApi.parseEvent(it)); ChatApi.parseEvent(it)!! }
        assertEquals("run_start", events.first().type)
        assertEquals("Balanced", events.first().model?.label)
        val seqs = events.mapNotNull { it.seq }
        assertEquals((1..seqs.size).toList(), seqs)
        val runId = events.first().runId
        assertTrue(runId != null && events.dropLast(1).all { it.runId == runId })
        val ends = events.filter { it.type == "tool_end" }
        assertTrue("each lookup took its ~300 ms", ends.size == 2 && ends.all { (it.durationMs ?: 0L) in 300L..2000L })
        assertTrue(ends.all { it.ok })
        assertEquals("Both lookups done.", events.single { it.type == "final" }.content)
        val state = events.last().state!!
        assertEquals("idle", state.status)
        assertEquals("Both lookups done.", state.messages.last().message)
        assertEquals(emptyList<Any>(), state.undos)
    }

    @Test
    fun threadFixtureParsesInputSurfaceAndIgnoredSpeech() {
        val root = ApiJson.parseToJsonElement(
            javaClass.classLoader!!.getResource("thread_web.json")!!.readText()
        ).jsonObject

        val ignoredEvent = ChatApi.parseEvent(root["ignored_event"]!!.toString())
        assertNotNull(ignoredEvent)
        assertEquals("ignored", ignoredEvent!!.type)
        assertEquals("and the weather tomorrow in the north", ignoredEvent.text)
        assertEquals(5, ignoredEvent.messageSeq)
        assertEquals("sounds like a conversation", ignoredEvent.reason)

        val rawMsgs = root["state_messages"]!!.jsonArray.toString()
        val decoded = ChatHistoryCodec.decode(rawMsgs)
        assertEquals(3, decoded.size)
        assertEquals(listOf(1, 3, 5), decoded.map { it.seq })
        assertEquals(listOf("typed", "typed", "spoken"), decoded.map { it.input })
        assertEquals(listOf("app", "app", "overlay"), decoded.map { it.surface })
        assertFalse(decoded[0].ignored)
        assertFalse(decoded[1].ignored)
        assertTrue(decoded[2].ignored)

        // Round-trips through the device cache without dropping seq / input / surface / ignored.
        val roundTripped = ChatHistoryCodec.decode(ChatHistoryCodec.encode(decoded))
        assertEquals(decoded.map { it.seq }, roundTripped.map { it.seq })
        assertEquals(decoded.map { it.input }, roundTripped.map { it.input })
        assertEquals(decoded.map { it.surface }, roundTripped.map { it.surface })
        assertEquals(decoded.map { it.ignored }, roundTripped.map { it.ignored })
    }
}
