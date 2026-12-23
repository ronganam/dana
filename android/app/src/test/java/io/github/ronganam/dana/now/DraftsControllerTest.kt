package io.github.ronganam.dana.now

import io.github.ronganam.dana.data.models.NowBlock
import io.github.ronganam.dana.data.network.ApiJson
import io.github.ronganam.dana.data.network.ApiService
import io.github.ronganam.dana.testing.ResourceTexts
import io.github.ronganam.dana.ui.screens.now.DraftModel
import io.github.ronganam.dana.ui.viewmodels.ControllerContext
import io.github.ronganam.dana.ui.viewmodels.DraftsController
import io.github.ronganam.dana.ui.viewmodels.UserMessages
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.cancel
import kotlinx.coroutines.launch
import kotlinx.serialization.json.JsonObject
import okhttp3.mockwebserver.MockResponse
import okhttp3.mockwebserver.MockWebServer
import okhttp3.mockwebserver.SocketPolicy
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Before
import org.junit.Test
import java.util.concurrent.CopyOnWriteArrayList
import java.util.concurrent.TimeUnit

/** Sending a prepared answer against a local server: what goes out, once, and what each refusal leaves in the field. */
class DraftsControllerTest {
    private lateinit var server: MockWebServer
    private lateinit var scope: CoroutineScope
    private lateinit var drafts: DraftsController
    private val said = CopyOnWriteArrayList<String>()
    /** Cards done: the server's message, or null when it was answered elsewhere. */
    private val done = CopyOnWriteArrayList<String?>()
    @Volatile private var moved = 0

    private val block = NowBlock.Draft(null, "l1", "Noa", "WhatsApp", listOf(NowBlock.Draft.Option("Yes", "Yes"), NowBlock.Draft.Option("No", "No")), emptyList(), "a")

    @Before
    fun setUp() {
        server = MockWebServer().apply { start() }
        scope = CoroutineScope(SupervisorJob() + Dispatchers.Default)
        val messages = UserMessages()
        scope.launch(Dispatchers.Unconfined) { messages.messages.collect { said += it } }
        scope.launch(Dispatchers.Unconfined) { messages.undoable.collect { said += it.text; it.onUndo() } }
        val api = ApiService(server.url("/").toString().trimEnd('/'), "token")
        drafts = DraftsController(ControllerContext(scope, messages, ResourceTexts) { api }, { _, r -> done += r?.message }, { moved++ })
    }

    @After
    fun tearDown() {
        scope.cancel()
        server.shutdown()
    }

    private fun answer(code: Int, body: String) = server.enqueue(MockResponse().setResponseCode(code).setBody(body))
    private fun until(what: String, check: () -> Boolean) {
        val end = System.nanoTime() + TimeUnit.SECONDS.toNanos(5)
        while (!check()) {
            assertTrue(what, System.nanoTime() < end)
            Thread.sleep(10)
        }
    }

    private fun body(): JsonObject = ApiJson.parseToJsonElement(server.takeRequest(5, TimeUnit.SECONDS)!!.body.readUtf8()) as JsonObject
    private fun shown() = DraftModel.text(block, drafts.edit("l1"))

    @Test
    fun `the words in the field go out once, and the card goes`() {
        server.enqueue(MockResponse().setBody("""{"ok":true,"message":"Sent to Noa"}""").setBodyDelay(200, TimeUnit.MILLISECONDS))
        drafts.type(block, " Yes, at 8 ")
        drafts.send(CARD, block)
        drafts.send(CARD, block)
        drafts.type(block, "too late")
        assertEquals("the field is as it was sent", " Yes, at 8 ", shown())
        until("sent") { done.isNotEmpty() }
        assertEquals("""{"id":"loops:open","action":"send_draft","args":{"loop_id":"l1","text":"Yes, at 8","made_at":"a"}}""", body().toString())
        assertEquals(1, server.requestCount)
        assertEquals(listOf<String?>("Sent to Noa"), done)
        assertNull(drafts.edit("l1"))
    }

    @Test
    fun `answered elsewhere says so and the card goes`() {
        answer(409, """{"ok":false,"error":"You already answered","code":"answered"}""")
        drafts.send(CARD, block)
        until("answered") { done.isNotEmpty() }
        assertEquals(listOf<String?>(null), done)
        assertEquals(listOf("You already answered"), said)
    }

    @Test
    fun `they wrote more - the new text is shown, not sent`() {
        answer(409, """{"ok":false,"error":"Noa wrote again","code":"moved_on","block":{"type":"draft","loop_id":"l1","to":"Noa","app":"WhatsApp",
            "made_at":"b","options":[{"label":"","text":"Nine is fine"}],"missing":[]}}""")
        drafts.type(block, "At 8")
        drafts.send(CARD, block)
        until("moved on") { moved == 1 }
        assertEquals("Nine is fine", shown())
        assertEquals("Noa wrote again", drafts.edit("l1")?.note?.text)
        assertFalse(drafts.edit("l1")!!.note!!.failed)
        assertTrue(done.isEmpty())
        assertEquals(1, server.requestCount)
    }

    @Test
    fun `no connection at all says so, and nothing went`() {
        server.shutdown()
        drafts.type(block, "At 8")
        drafts.send(CARD, block)
        until("failed") { drafts.edit("l1")?.note != null }
        assertEquals("Can't reach Dana. Your text is still here.", drafts.edit("l1")?.note?.text)
        assertEquals("At 8", shown())
    }

    @Test
    fun `a broken connection and a refusal keep every word`() {
        server.enqueue(MockResponse().setSocketPolicy(SocketPolicy.DISCONNECT_AT_START))
        server.enqueue(MockResponse().setSocketPolicy(SocketPolicy.DISCONNECT_AT_START))
        drafts.type(block, "At 8")
        drafts.send(CARD, block)
        until("failed") { drafts.edit("l1")?.note != null }
        assertEquals("Dana did not answer. It may have been sent. Look in the chat first.", drafts.edit("l1")?.note?.text)
        assertEquals("At 8", shown())
        assertTrue(DraftModel.canSend(block, drafts.edit("l1")))
    }

    @Test
    fun `write another, and Undo brings back what was typed`() {
        answer(200, """{"ok":true,"block":{"type":"draft","loop_id":"l1","to":"Noa","made_at":"b","options":[{"label":"Yes","text":"Sure"}]}}""")
        drafts.another(CARD, block)
        until("written") { shown() == "Sure" }
        assertEquals("redraft", body()["action"].toString().trim('"'))
        assertTrue("nothing typed, nothing to undo", said.isEmpty())

        answer(200, """{"ok":true,"block":{"type":"draft","loop_id":"l1","to":"Noa","made_at":"c","options":[{"label":"Yes","text":"Of course"}]}}""")
        drafts.type(block, "Sure, at 8")
        drafts.another(CARD, block)
        until("undone") { said.isNotEmpty() }  // the test's message host taps Undo at once
        assertEquals("Sure, at 8", shown())
    }

    private companion object {
        const val CARD = "loops:open"
    }
}
