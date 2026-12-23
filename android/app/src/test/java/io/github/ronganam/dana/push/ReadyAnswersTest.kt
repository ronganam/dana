package io.github.ronganam.dana.push

import io.github.ronganam.dana.data.network.ApiJson
import io.github.ronganam.dana.data.network.ApiService
import io.github.ronganam.dana.data.network.text
import kotlinx.coroutines.runBlocking
import kotlinx.serialization.json.JsonObject
import okhttp3.mockwebserver.MockResponse
import okhttp3.mockwebserver.MockWebServer
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

/** "… is waiting for your answer" (server docs/notifications.md, "Prepared answers"): which buttons it gets, and what pressing one sends. */
class ReadyAnswersTest {
    private fun json(s: String) = ApiJson.parseToJsonElement(s) as JsonObject

    /** The push as the server sends it (`addons/phone/tests/test_drafts.py`). */
    private val push = json(javaClass.classLoader!!.getResource("answer_push_web.json")!!.readText())

    @Test
    fun `the buttons send the texts the notification shows`() {
        val a = ReadyAnswer.from(push, push.text("text")!!)!!
        assertEquals(listOf("l1", "Noa", "2026-12-05T11:30:00+00:00"), listOf(a.loopId, a.to, a.madeAt))
        assertEquals(listOf("Yes" to "Yes, see you there", "No" to "Sorry, I can't"), a.options.map { ReadyAnswer.button(it, "Send") to it.text })
        assertEquals("the only answer", "Send", ReadyAnswer.button(ReadyAnswer.Option("Reply", "ok"), "Send"))
        assertNull(ReadyAnswer.from(json("""{"title":"Digest"}"""), "3 new"))
        assertNull("nothing says which answer it is", ReadyAnswer.from(json("""{"answer":{"loop_id":"l1","options":[]}}"""), ""))
    }

    @Test
    fun `words the notification does not show whole have no button`() {
        val text = push.text("text")!!
        assertTrue("not in it", ReadyAnswer.from(push, "Are you free tomorrow?")!!.options.isEmpty())
        assertTrue("too long to show", ReadyAnswer.from(push, text + "\n" + "word ".repeat(80))!!.options.isEmpty())
    }

    @Test
    fun `one tap is one request, and what stopped it is said`() = runBlocking {
        val server = MockWebServer().apply { start() }
        val api = ApiService(server.url("/").toString().trimEnd('/'), "token").now
        suspend fun press() = ReadyAnswers.send(api, "l1", "Yes, see you there", "2026-12-05T11:30:00+00:00", "Nobody knows")
        server.enqueue(MockResponse().setBody("""{"ok":true,"message":"Sent to Noa"}"""))
        assertEquals(ReadyAnswers.Result(true, "Sent to Noa"), press())
        assertEquals(json("""{"id":"loop:l1","action":"send_draft","args":{"loop_id":"l1","text":"Yes, see you there","made_at":"2026-12-05T11:30:00+00:00","brief":true}}"""),
            json(server.takeRequest().body.readUtf8()))
        server.enqueue(MockResponse().setResponseCode(409).setBody("""{"ok":false,"code":"answered","error":"You already answered Noa."}"""))
        assertEquals(ReadyAnswers.Result(true, "You already answered Noa."), press())
        server.enqueue(MockResponse().setResponseCode(409).setBody("""{"ok":false,"code":"moved_on","error":"Noa wrote more. Read it before you send."}"""))
        assertEquals(ReadyAnswers.Result(false, "Noa wrote more. Read it before you send."), press())
        server.enqueue(MockResponse().setResponseCode(503).setBody("""{"ok":false,"code":"maybe_sent","error":"It may have been sent. Look in the chat first."}"""))
        assertEquals(ReadyAnswers.Result(false, "It may have been sent. Look in the chat first."), press())
        assertEquals("never tried again by itself", 4, server.requestCount)
        server.shutdown()
        assertEquals("out of reach", ReadyAnswers.Result(false, "Nobody knows"), press())
    }
}
