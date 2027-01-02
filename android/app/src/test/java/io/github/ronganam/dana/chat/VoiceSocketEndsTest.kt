package io.github.ronganam.dana.chat

import io.github.ronganam.dana.data.network.Reachability
import io.github.ronganam.dana.data.network.ServerConfig
import io.github.ronganam.dana.data.network.ServerStatusMonitor
import io.github.ronganam.dana.data.voice.PcmStream
import io.github.ronganam.dana.data.voice.VoiceInput
import io.github.ronganam.dana.testing.FakeContext
import io.github.ronganam.dana.testing.LocalServer
import io.github.ronganam.dana.testing.ResourceTexts
import io.github.ronganam.dana.testing.freshServerStatus
import io.github.ronganam.dana.ui.viewmodels.ChatController
import io.github.ronganam.dana.ui.viewmodels.ControllerContext
import io.github.ronganam.dana.ui.viewmodels.UserMessages
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.cancel
import okhttp3.WebSocket
import okhttp3.WebSocketListener
import okhttp3.mockwebserver.MockResponse
import org.json.JSONObject
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Before
import org.junit.Rule
import org.junit.Test
import org.junit.rules.TemporaryFolder
import java.util.concurrent.TimeUnit

/** A spoken turn whose socket ends before the server said how it went. */
class VoiceSocketEndsTest {
    @get:Rule val tmp = TemporaryFolder()
    @get:Rule val server = LocalServer()
    private val scope = CoroutineScope(SupervisorJob() + Dispatchers.Default)
    private lateinit var chat: ChatController
    @Volatile private var onAudio: (WebSocket) -> Unit = {}
    @Volatile private var onStop: (WebSocket) -> Unit = {}
    @Volatile private var stopped = false

    @Before
    fun setUp() {
        val context = FakeContext(tmp.newFolder())
        ServerConfig.save(context, server.url, "robin")
        server.answer = { path ->
            when {
                path.contains("voice_stream") -> MockResponse().withWebSocketUpgrade(object : WebSocketListener() {
                    override fun onMessage(webSocket: WebSocket, bytes: okio.ByteString) = onAudio(webSocket)
                    override fun onMessage(webSocket: WebSocket, text: String) { stopped = true; onStop(webSocket) }
                })
                // A run that goes on until it is stopped.
                path.startsWith("/api/assistant/message") -> MockResponse().setBody("data: " + JSONObject().put("type", "text_delta")
                    .put("iteration", 1).put("delta", "An old answer").put("run_id", "run_old").put("seq", 1) + "\n\n" + ": x\n".repeat(4000)).throttleBody(200, 200, TimeUnit.MILLISECONDS)
                else -> MockResponse().setBody("{}")
            }
        }
        ServerStatusMonitor.configure(context, server.url)
        LocalServer.until("the server is found") { ServerStatusMonitor.status.value.reachability == Reachability.ONLINE }
        VoiceInput.source = {
            object : PcmStream {
                override fun read(buffer: ByteArray): Int {
                    Thread.sleep(40)
                    for (i in buffer.indices step 2) {
                        val v = if ((i / 2) % 2 == 0) 6000 else -6000
                        buffer[i] = v.toByte(); buffer[i + 1] = (v shr 8).toByte()
                    }
                    return buffer.size
                }
                override fun close() {}
            }
        }
        chat = ChatController(ControllerContext(scope, UserMessages(), ResourceTexts) { ServerConfig.load(context).api() }, context, ServerConfig.prefs(context),
            serverUrl = { server.url }, apiToken = { "robin" }, onSessionChanged = {}, endRealtimeCall = {})
        chat.startNewSession()
    }

    @After
    fun tearDown() {
        VoiceInput.source = null
        chat.release()
        scope.cancel()
        freshServerStatus()
    }

    private fun talk() {
        chat.startVoiceRecording()
        LocalServer.until("listening") { chat.isRecording.value }
        Thread.sleep(500)
    }

    @Test
    fun `a socket the server closes without a word ends the turn`() {
        onStop = { it.close(1000, null) }
        talk()
        chat.stopVoiceRecording()
        LocalServer.until("the stop") { stopped }
        LocalServer.until("the turn ends") { !chat.isStreaming.value }
        assertTrue(chat.chatStatusText.value, chat.chatStatusText.value.startsWith("Your voice didn't reach Dana"))
    }

    @Test
    fun `a socket closed after the turn says nothing`() {
        onStop = {
            it.send(JSONObject().put("type", "error").put("code", "x").put("message", "No model").toString())
            it.send(JSONObject().put("type", "state").put("state", JSONObject().put("status", "idle")).toString())
            it.close(1000, null)
        }
        talk()
        chat.stopVoiceRecording()
        LocalServer.until("the turn ends") { stopped && !chat.isStreaming.value }
        Thread.sleep(300)
        assertFalse(chat.chatStatusText.value, chat.chatStatusText.value.startsWith("Your voice didn't reach Dana"))
    }

    @Test
    fun `a socket that dies while the user talks does not follow the last run`() {
        chat.sendChatMessage("an old question")
        LocalServer.until("the old run") { chat.isStreaming.value && chat.chatMessages.value.any { it.message.contains("old") && !it.isUser } }
        chat.stopAssistant()
        LocalServer.until("stopped") { !chat.isStreaming.value }
        server.asked.clear()
        onAudio = { it.cancel() }
        chat.startVoiceRecording()
        LocalServer.until("the recording ends") { !chat.isRecording.value }
        assertEquals(emptyList<String>(), server.asked.filter { it.contains("/stream?") })
        assertFalse(chat.isStreaming.value)
    }

    @Test
    fun `closing in the middle of a sentence sends nothing`() {
        onAudio = { it.send(JSONObject().put("type", "transcription_partial").put("text", "Remind me to").toString()) }
        talk()
        LocalServer.until("the words") { chat.chatMessages.value.any { it.message == "Remind me to" } }
        chat.cancelVoiceRecording()
        Thread.sleep(300)
        assertFalse(stopped)
        assertFalse(chat.isRecording.value)
        assertFalse(chat.isStreaming.value)
        assertTrue(chat.chatMessages.value.none { it.message == "Remind me to" })
    }

    @Test
    fun `closing after the sentence lets its turn go on`() {
        talk()
        chat.stopVoiceRecording()
        LocalServer.until("the stop") { stopped }
        chat.cancelVoiceRecording()
        assertTrue(chat.isStreaming.value)
    }

    @Test
    fun `closing while listening leaves the answer that is still coming`() {
        chat.sendChatMessage("an old question")
        LocalServer.until("the old run") { chat.isStreaming.value && chat.chatMessages.value.any { it.message.contains("old") && !it.isUser } }
        talk()
        chat.cancelVoiceRecording()
        assertFalse(stopped)
        assertTrue(chat.isStreaming.value)
    }
}
