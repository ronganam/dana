package io.github.ronganam.dana.push

import io.github.ronganam.dana.data.network.ApiJson
import io.github.ronganam.dana.data.network.ApiService
import io.github.ronganam.dana.push.SayAnswers.Outcome
import kotlinx.coroutines.runBlocking
import kotlinx.serialization.json.JsonObject
import okhttp3.mockwebserver.MockResponse
import okhttp3.mockwebserver.MockWebServer
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Test

/** Something Dana said unasked, on a push (server docs/speak.md, "The push"): its buttons, their answer and where a tap goes. */
class SaysTest {
    private fun event(json: String) = ApiJson.parseToJsonElement(json) as JsonObject

    @Test
    fun `the push's answers become at most three buttons, in the server's words`() {
        // The push as the server sends it (`server/tests/test_speak.py`).
        val push = event(javaClass.classLoader!!.getResource("say_push_web.json")!!.readText())["with_link"] as JsonObject
        val say = Say.from(push)!!
        assertEquals("s1", say.id)
        val words = listOf("useful" to "Useful", "knew" to "I knew", "less" to "Less like this")
        assertEquals(words, say.answers.map { it.answer to it.label })
        // One without words is no button, and there is no room for a fourth.
        assertEquals(words, Say.from(event("""{"say":{"id":"s1","answers":[{"answer":"useful","label":"Useful"},{"answer":"knew"},{"answer":"knew","label":"I knew"},
            {"answer":"less","label":"Less like this"},{"answer":"later","label":"Later"}]}}"""))!!.answers.map { it.answer to it.label })
        assertNull("an ordinary notification has none", Say.from(event("""{"title":"Digest","text":"3 new"}""")))
        assertNull(Say.from(event("""{"say":{"answers":[]}}""")))
    }

    @Test
    fun `an answer is taken, refused for good, or kept for another try`() = runBlocking {
        val server = MockWebServer().apply { start() }
        val api = ApiService(server.url("/").toString().trimEnd('/'), "token").now
        server.enqueue(MockResponse().setBody("""{"ok":true,"message":"Good to know","undo_id":"u1"}"""))
        assertEquals(Outcome.Taken("Good to know"), SayAnswers.attempt(api, "5f0c", "useful"))
        val sent = server.takeRequest()
        assertEquals("POST /api/says/5f0c", "${sent.method} ${sent.path}")
        assertEquals("""{"answer":"useful"}""", sent.body.readUtf8())
        server.enqueue(MockResponse().setResponseCode(409).setBody("""{"ok":false,"error":"You already answered this"}"""))
        assertEquals(Outcome.Refused("You already answered this"), SayAnswers.attempt(api, "5f0c", "less"))
        server.enqueue(MockResponse().setResponseCode(503))
        assertEquals(Outcome.Later, SayAnswers.attempt(api, "5f0c", "less"))
        server.shutdown()
        assertEquals("the server is out of reach", Outcome.Later, SayAnswers.attempt(api, "5f0c", "less"))
    }

    @Test
    fun `a tap stays inside the app`() {
        assertEquals(LiveActivities.Open.Screen("money"), LiveActivities.inApp("/money"))
        assertEquals(LiveActivities.Open.Screen("screens/matters/open"), LiveActivities.inApp("/screens/matters/open"))
        assertEquals(LiveActivities.Open.Screen("loops"), LiveActivities.inApp("/loops"))
        assertEquals(LiveActivities.Open.Screen("loops/l1"), LiveActivities.inApp("/loops/l1"))
        assertEquals(LiveActivities.Open.Screen("now/note:abc"), LiveActivities.inApp("/now/note:abc"))
        listOf("https://evil.example/x", "//evil.example/x", "/israel_rail", "", null).forEach { assertNull(it, LiveActivities.inApp(it)) }
    }
}
