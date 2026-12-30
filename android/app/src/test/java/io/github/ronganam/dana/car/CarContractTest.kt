package io.github.ronganam.dana.car

import io.github.ronganam.dana.data.network.ApiJson
import io.github.ronganam.dana.data.network.ApiService
import io.github.ronganam.dana.data.network.CarApi
import io.github.ronganam.dana.data.network.FollowupAnswerBody
import io.github.ronganam.dana.data.network.FollowupApi
import io.github.ronganam.dana.data.network.FollowupReplyBody
import io.github.ronganam.dana.data.network.ChatApi
import io.github.ronganam.dana.data.network.LoopsApi
import io.github.ronganam.dana.data.network.MessageOrigin
import io.github.ronganam.dana.data.network.Surface
import io.github.ronganam.dana.ui.viewmodels.ScreenRef
import kotlinx.coroutines.runBlocking
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
import okhttp3.mockwebserver.MockResponse
import okhttp3.mockwebserver.MockWebServer
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test
import java.util.concurrent.TimeUnit

/**
 * Contract tests against the server's captured fixtures (`server/tests/fixtures/reply_push_web.json`,
 * `loops_web.json`), plus the HTTP request bodies of [FollowupApi] and [CarApi].
 */
class CarContractTest {

    @Test
    fun theStartOfADriveIsWhatTheServerSends() = runBlocking {
        val text = javaClass.classLoader!!.getResource("car_start_web.json")!!.readText()
        MockWebServer().use { server ->
            server.enqueue(MockResponse().setBody(text))
            server.start()
            val got = ApiService(server.url("").toString().trimEnd('/'), "t").car.start()
            assertTrue(got.aloud && got.say.isNotBlank())
            assertEquals("POST /api/car/start HTTP/1.1", server.takeRequest().requestLine)
        }
    }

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
    fun loopsFixtureDecodesWhoWaitsWithTheirNumber() {
        val text = javaClass.classLoader!!.getResource("loops_web.json")!!.readText()
        val loops = LoopsApi.parse(ApiJson.parseToJsonElement(text).jsonObject.getValue("list").toString()).loops
        val mine = loops.filter { it.onMe }
        assertEquals("Dor Example", mine.single().who)
        assertTrue("a loop with a known number carries it", loops.any { !it.phone.isNullOrBlank() })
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
    fun theCarSaysWhereItSpeaksFromAndWhatItAnswers() {
        val wsReq = CarApi.voiceRequest("https://dana.example", "secret", "main")
        assertEquals("https://dana.example/api/assistant/voice_stream?session_id=main&device=phone&surface=car", wsReq.url.toString())
        assertEquals("Bearer secret", wsReq.header("Authorization"))

        val stop = ApiJson.parseToJsonElement(ChatApi.voiceStop("main", 16_000, ScreenRef("loop", "l1"), null, confirmed = true, answering = "call_1")).jsonObject
        assertEquals("true", stop["confirmed"]!!.jsonPrimitive.content)
        assertEquals("call_1", stop["answering"]!!.jsonPrimitive.content)
        assertEquals("loop", stop["screen"]!!.jsonObject["kind"]!!.jsonPrimitive.content)
        val plain = ApiJson.parseToJsonElement(ChatApi.voiceStop("main", 16_000, null, null, answering = "")).jsonObject
        assertFalse("confirmed" in plain || "answering" in plain)

        val body = ChatApi.messageBody("yes", "main", null, "phone", origin = MessageOrigin(MessageOrigin.SPOKEN, Surface.CAR), answering = "call_1")
        assertEquals("spoken", body["input"]!!.jsonPrimitive.content)
        assertEquals("car", body["surface"]!!.jsonPrimitive.content)
        assertEquals("call_1", body["answering"]!!.jsonPrimitive.content)
    }

    @Test
    fun onlyAWaitingApprovalIsOne() {
        fun state(status: String, more: String = "") = ChatApi.parseState("""{"status": "$status", "pending_approval": {"tool_name": "x", "tool_call_id": "c1"}$more}""")
        assertEquals("c1", state("waiting_approval").waitingApproval!!.toolCallId)
        assertNull("a step limit", state("iterations_exceeded").waitingApproval)
        assertNull("a question with choices", state("awaiting_selection", """, "selection_request": {"prompt": "Which?", "options": [{"label": "A"}]}""").waitingApproval)
        assertEquals("a yes left open", "left_open", ChatApi.parseEvent("""{"type":"ignored","text":"ok","message_seq":null,"reason":"left_open"}""")!!.reason)
    }

    @Test
    fun aCarEventCarriesWhatToOpen() {
        val e = ChatApi.parseEvent("""{"type":"car","action":"navigate","uri":"geo:32.1,34.8","label":"Home","seq":7}""")!!
        assertEquals("navigate" to "geo:32.1,34.8", e.action to e.uri)
        assertEquals("Home", e.label)
        assertEquals(42, ChatApi.parseEvent("""{"type":"ignored","text":"pass the salt","message_seq":42}""")!!.messageSeq)
    }
}
