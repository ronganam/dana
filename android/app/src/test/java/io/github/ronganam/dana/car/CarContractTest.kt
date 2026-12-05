package io.github.ronganam.dana.car

import io.github.ronganam.dana.data.network.ApiJson
import io.github.ronganam.dana.data.network.ApiService
import io.github.ronganam.dana.data.network.CarApi
import io.github.ronganam.dana.data.network.FollowupAnswerBody
import io.github.ronganam.dana.data.network.FollowupApi
import io.github.ronganam.dana.data.network.FollowupReplyBody
import kotlinx.coroutines.runBlocking
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
import okhttp3.mockwebserver.MockResponse
import okhttp3.mockwebserver.MockWebServer
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertTrue
import org.junit.Test
import java.util.concurrent.TimeUnit

/**
 * Contract tests against the server's captured fixtures (`server/tests/fixtures/reply_push_web.json`,
 * `car_home_web.json`, `loops_web.json`), plus the HTTP request bodies of [FollowupApi] and [CarApi].
 */
class CarContractTest {

    @Test
    fun replyPushFixtureDecodesAnswerAndApproval() {
        val text = javaClass.classLoader!!.getResource("reply_push_web.json")!!.readText()
        val root = ApiJson.parseToJsonElement(text).jsonObject

        val answer = FollowupApi.parseReply(root.getValue("answer"))
        assertNotNull(answer)
        assertEquals("answer", answer!!.kind)
        assertEquals("main", answer.sessionId)
        assertEquals("msg_assistant_4", answer.messageId)
        assertEquals("when does the pharmacy close?", answer.asked)
        assertEquals("The pharmacy closes at 20:00. Bring the card.", answer.text)
        assertEquals(listOf("reply"), answer.actions)
        assertEquals("tok_example", answer.actionToken)
        assertFalse(answer.isApproval)

        val approval = FollowupApi.parseReply(root.getValue("approval"))
        assertNotNull(approval)
        assertEquals("approval", approval!!.kind)
        assertEquals("Go ahead?", approval.title)
        assertEquals("call_1", approval.callId)
        assertEquals(listOf("approve", "deny", "reply"), approval.actions)
        assertEquals("tok_example", approval.actionToken)
        assertTrue(approval.isApproval)
        val card = approval.card
        assertNotNull(card)
        assertEquals("Go ahead?", card!!.question)
        assertEquals(listOf("Text" to "on my way"), card.details)
    }

    @Test
    fun carHomeFixtureDecodesPhrasesAndRun() {
        val text = javaClass.classLoader!!.getResource("car_home_web.json")!!.readText()
        val root = ApiJson.parseToJsonElement(text).jsonObject

        val phrases = CarApi.parseHome(root.getValue("home").toString())
        assertEquals(1, phrases.size)
        val p = phrases.single()
        assertEquals("a1b2c3d4e5f6", p.id)
        assertEquals("open the garage", p.phrase)
        assertEquals("Open cover cover.garage", p.does)
        assertEquals("call_ha_service", p.tool)
        assertEquals("Garage opening.", p.reply)
        assertEquals(0, p.timesUsed)

        val run = CarApi.parseRun(root.getValue("run").toString())
        assertTrue(run.ok)
        assertEquals("Garage opening.", run.reply)
        assertEquals(1, run.undos.size)
        assertEquals("u_example", run.undos.single().id)
        assertEquals("Close the garage", run.undos.single().label)
    }

    @Test
    fun loopsFixtureDecodesOpenLoops() {
        val text = javaClass.classLoader!!.getResource("loops_web.json")!!.readText()
        val list = ApiJson.parseToJsonElement(text).jsonObject.getValue("list").toString()
        val loops = CarApi.parseLoops(list)
        assertEquals(3, loops.size)
        val mine = loops.filter { it.waitingOnMe }
        assertEquals(1, mine.size)
        assertEquals("Dor Example", mine.single().who)
        assertEquals("Reply to Dor Example", mine.single().title)
    }

    @Test
    fun followupReplyAndAnswerSendExpectedWireBodies() {
        MockWebServer().use { server ->
            server.enqueue(MockResponse().setBody("""{"ok":true,"session_id":"main","run_id":"r1"}"""))
            server.enqueue(MockResponse().setBody("""{"ok":true,"session_id":"main","run_id":"r2"}"""))
            server.start()
            val api = ApiService(server.url("").toString().trimEnd('/'), "tok")

            val r1 = runBlocking {
                api.followup.reply(FollowupReplyBody("act_tok", "main", "and Friday?", input = "spoken", surface = "car"))
            }
            assertEquals("r1", r1.runId)
            val req1 = server.takeRequest(5, TimeUnit.SECONDS)!!
            assertEquals("/api/followup/reply", req1.path)
            val j1 = ApiJson.parseToJsonElement(req1.body.readUtf8()) as JsonObject
            assertEquals("act_tok", j1["token"]!!.jsonPrimitive.content)
            assertEquals("main", j1["session_id"]!!.jsonPrimitive.content)
            assertEquals("and Friday?", j1["text"]!!.jsonPrimitive.content)
            assertEquals("spoken", j1["input"]!!.jsonPrimitive.content)
            assertEquals("car", j1["surface"]!!.jsonPrimitive.content)
            assertEquals("phone", j1["device"]!!.jsonPrimitive.content)

            val r2 = runBlocking {
                api.followup.answer(FollowupAnswerBody("act_tok", "main", "call_1", "approve"))
            }
            assertEquals("r2", r2.runId)
            val req2 = server.takeRequest(5, TimeUnit.SECONDS)!!
            assertEquals("/api/followup/answer", req2.path)
            val j2 = ApiJson.parseToJsonElement(req2.body.readUtf8()) as JsonObject
            assertEquals("act_tok", j2["token"]!!.jsonPrimitive.content)
            assertEquals("main", j2["session_id"]!!.jsonPrimitive.content)
            assertEquals("call_1", j2["call_id"]!!.jsonPrimitive.content)
            assertEquals("approve", j2["action"]!!.jsonPrimitive.content)
            assertEquals("phone", j2["device"]!!.jsonPrimitive.content)
        }
    }

    @Test
    fun carVoiceRequestAndSpokenFallbackCarryCarSurface() {
        val wsReq = CarApi.voiceRequest("https://dana.example", "secret", "main")
        assertEquals("https://dana.example/api/assistant/voice_stream?session_id=main&device=phone&surface=car",
            wsReq.url.toString())
        assertEquals("Bearer secret", wsReq.header("Authorization"))

        val parsed = CarApi.parseCarEvent("""{"type":"ignored","text":"pass the salt","message_seq":42}""")
        assertNotNull(parsed)
        assertEquals("ignored", parsed!!.first.type)
        assertEquals(42, parsed.second)

        MockWebServer().use { server ->
            server.enqueue(MockResponse().setBody("data: {\"type\":\"final\",\"content\":\"Eight.\"}\n\ndata: {\"type\":\"state\",\"state\":{\"status\":\"idle\"}}\n\n"))
            server.start()
            val api = ApiService(server.url("").toString().trimEnd('/'), "tok")
            val types = mutableListOf<String>()
            runBlocking {
                api.car.sendSpoken("when does it close?", "main") { ev, _ -> types += ev.type }
            }
            assertEquals(listOf("final", "state"), types)
            val req = server.takeRequest(5, TimeUnit.SECONDS)!!
            assertEquals("/api/assistant/message", req.path)
            val body = ApiJson.parseToJsonElement(req.body.readUtf8()) as JsonObject
            assertEquals("spoken", body["input"]!!.jsonPrimitive.content)
            assertEquals("car", body["surface"]!!.jsonPrimitive.content)
            assertEquals("phone", body["device"]!!.jsonPrimitive.content)
        }
    }
}
