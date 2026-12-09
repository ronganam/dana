package io.github.ronganam.dana.data.wear

import io.github.ronganam.dana.data.network.TaskSnooze
import io.github.ronganam.dana.data.network.ServerConfig
import io.github.ronganam.dana.protocol.ReminderHandled
import io.github.ronganam.dana.protocol.ShopRequest
import io.github.ronganam.dana.protocol.SnoozeRequest
import io.github.ronganam.dana.protocol.SuggestionAction
import io.github.ronganam.dana.protocol.SuggestionActionReply
import io.github.ronganam.dana.protocol.TaskActionReply
import io.github.ronganam.dana.protocol.TaskStatusRequest
import io.github.ronganam.dana.protocol.WatchAnswer
import io.github.ronganam.dana.protocol.WearApprovalPrompt
import io.github.ronganam.dana.protocol.WearConversationList
import io.github.ronganam.dana.protocol.WearConversationRef
import io.github.ronganam.dana.protocol.WearExtension
import io.github.ronganam.dana.protocol.WearOption
import io.github.ronganam.dana.protocol.WearPairRequest
import io.github.ronganam.dana.protocol.WearPaths
import io.github.ronganam.dana.protocol.WearReply
import io.github.ronganam.dana.protocol.WearRunAction
import io.github.ronganam.dana.protocol.WearSelection
import io.github.ronganam.dana.protocol.WearSendMessage
import io.github.ronganam.dana.protocol.WearSession
import io.github.ronganam.dana.protocol.WearTaskItem
import io.github.ronganam.dana.protocol.WearThreadMessage
import io.github.ronganam.dana.protocol.WearToolCall
import android.content.Context
import android.util.Log
import io.github.ronganam.dana.data.network.ApiService
import io.github.ronganam.dana.data.network.ChatApi
import io.github.ronganam.dana.data.network.RunAction
import io.github.ronganam.dana.data.network.RunEvent
import io.github.ronganam.dana.data.models.ApprovalWords
import io.github.ronganam.dana.data.models.ChatMessage
import io.github.ronganam.dana.data.chat.ToolStep
import io.github.ronganam.dana.data.chat.toolStepWords
import io.github.ronganam.dana.data.models.SelectionOption
import io.github.ronganam.dana.data.models.SelectionRequest
import io.github.ronganam.dana.data.sync.SubmitResult
import io.github.ronganam.dana.data.sync.TaskActionQueue
import com.google.android.gms.wearable.MessageEvent
import com.google.android.gms.wearable.Wearable
import com.google.android.gms.wearable.WearableListenerService
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.launch
import okhttp3.*
import okhttp3.MediaType.Companion.toMediaTypeOrNull
import okhttp3.RequestBody.Companion.toRequestBody
import okio.ByteString.Companion.toByteString
import java.util.concurrent.TimeUnit

class WearMessageListenerService : WearableListenerService() {

    private companion object {
        const val TAG = "WearMessageListener"

        /** Wearable data-layer messages cap at 4 KB; keep tool names bounded. */
        const val MAX_WEAR_TOOL_CALLS = 25

        /**
         * Leave headroom under the 4 KB envelope for the surrounding JSON.
         * The LLM's final answer is unbounded, so it is the field that must be
         * trimmed — a single oversize reply otherwise fails to send entirely and
         * the watch sits waiting forever.
         */
        const val MAX_RESPONSE_CHARS = 1500
        const val MAX_SELECTION_OPTIONS = 6
        const val MAX_OPTION_CHARS = 80
        /** An approval's exact words on the watch; longer ones are cut and answered on the phone. */
        const val MAX_APPROVAL_BODY_CHARS = 600

        /** Byte budget safely under the 4 KB data-layer message envelope. */
        const val MAX_PAYLOAD_BYTES = 3800

        /** At most one partial-reply update to the watch per this interval. */
        const val PARTIAL_INTERVAL_MS = 400L

        /**
         * A watch turn goes to Dana's shared thread unless it names a
         * conversation picked from the watch's list (`conversation`); the
         * session id older watch builds send is ignored (they made up their own).
         */
        const val THREAD = "main"
        const val DEVICE = "watch"
        /** Where the owner said it (server `docs/agent-actions.md`, "Input and surface"). */
        const val SURFACE = "watch"

        /** How much of the thread the watch gets when it opens. */
        const val THREAD_TURNS = 12
        const val MAX_THREAD_MESSAGE_CHARS = 280

        const val BUSY_TEXT = "Dana is still answering the last request. Try again when she's done."
    }

    /** Truncate to a character budget without splitting surrogate pairs. */
    private fun clamp(text: String, maxChars: Int): String =
        if (text.length <= maxChars) text else text.take(maxChars - 1) + "…"

    /** Bound the selection list so a verbose prompt cannot blow the payload. */
    private fun clampOptions(options: List<SelectionOption>): List<WearOption> =
        options.take(MAX_SELECTION_OPTIONS).map { WearOption(clamp(it.label, MAX_OPTION_CHARS), clamp(it.value, MAX_OPTION_CHARS)) }

    /**
     * The waiting call with its approval card in words (server `docs/agent-actions.md` → "The approval card"), the
     * same words as every surface. A body too long for the watch is cut and marked, so the watch offers only "no".
     */
    private fun approvalFor(toolName: String, callId: String, card: ApprovalWords?): WearApprovalPrompt {
        val body = card?.body.orEmpty()
        val cut = body.length > MAX_APPROVAL_BODY_CHARS || body.endsWith("…")
        return WearApprovalPrompt(
            toolName = toolName, toolCallId = callId,
            title = clamp(card?.title.orEmpty(), MAX_OPTION_CHARS * 2), bodyLabel = clamp(card?.bodyLabel.orEmpty(), MAX_OPTION_CHARS),
            body = clamp(body, MAX_APPROVAL_BODY_CHARS), yes = clamp(card?.yes.orEmpty(), 24), no = clamp(card?.no.orEmpty(), 24),
            cut = cut,
        )
    }

    private fun selectionFor(sel: SelectionRequest) =
        WearSelection(prompt = clamp(sel.prompt, MAX_OPTION_CHARS * 2), multiple = sel.multiple, options = clampOptions(sel.options))

    private val job = SupervisorJob()
    private val scope = CoroutineScope(Dispatchers.IO + job)

    @Volatile private var activeWebSocket: WebSocket? = null
    private var activeNodeId: String? = null
    /** The conversation the voice turn in flight goes to (the thread unless the watch picked another). */
    @Volatile private var activeConversation: String = THREAD

    /** The conversation a request's payload names ([WearConversationRef]); the thread for an older watch's bare id. */
    private fun conversationOf(data: ByteArray): String =
        WearConversationRef.decode(String(data))?.conversation?.takeIf { it.isNotBlank() } ?: THREAD

    private fun getApiService(): ApiService = ServerConfig.load(this).api()

    /**
     * Folds a run's event stream into the compact JSON reply the watch shows.
     *
     * The watch cannot hold an open HTTP connection through the data layer, so
     * it gets one snapshot when the run finishes instead of live events. The
     * payload is deliberately small (Wearable data-layer messages cap at
     * 4 KB), carrying only what the watch UI renders:
     *
     *   status, response, transcription, tool_calls[], pending_approval,
     *   selection_request, extend_summary
     */
    private inner class WearReplyFolder {
        private val toolNames = ArrayList<WearToolCall>()
        private val toolIds = ArrayList<String>()
        private var response = ""
        private var status = "completed"
        private var transcription: String? = null
        private var pendingApproval: WearApprovalPrompt? = null
        private var selectionRequest: WearSelection? = null
        private var extendSummary: WearExtension? = null

        fun onEvent(event: RunEvent) {
            when (event.type) {
                "transcription" -> transcription = event.text
                // Capped so a long run cannot overflow the 4 KB message limit.
                "tool_start" -> if (toolNames.size < MAX_WEAR_TOOL_CALLS) {
                    toolNames += WearToolCall(toolName = event.name, label = toolStepWords(event.name, ToolStep.State.Running))
                    toolIds += event.id
                }
                // The step in the state's words: done in the past, failed as "Couldn't …" with why.
                "tool_end" -> toolIds.lastIndexOf(event.id).takeIf { it >= 0 }?.let { i ->
                    val name = toolNames[i].toolName.orEmpty()
                    toolNames[i] = if (event.ok) toolNames[i].copy(label = toolStepWords(name, ToolStep.State.Done))
                    else toolNames[i].copy(
                        label = toolStepWords(name, ToolStep.State.Failed), failed = true,
                        error = clamp(event.error.orEmpty(), MAX_OPTION_CHARS),
                    )
                }
                "final" -> response = clamp(event.content, MAX_RESPONSE_CHARS)
                "error" -> {
                    status = "error"
                    response = if (event.code == "session_busy") BUSY_TEXT
                        else clamp(event.message, MAX_RESPONSE_CHARS)
                }
                "cancelled" -> response = "Stopped."
                "approval_required" -> {
                    status = "pending_approval"
                    pendingApproval = approvalFor(event.name, event.id, event.card)
                }
                "selection_required" -> event.selection?.let {
                    status = "awaiting_selection"
                    selectionRequest = selectionFor(it)
                }
                "iterations_exceeded" -> {
                    status = "iterations_exceeded"
                    extendSummary = WearExtension(event.summary)
                }
                "state" -> event.state?.let { st ->
                    status = st.status
                    st.extendSummary.takeIf { it.isNotEmpty() }?.let {
                        extendSummary = WearExtension(it)
                    }
                    // A prompt we missed on the event stream still reaches the watch.
                    st.pendingApproval?.let { pa ->
                        status = "pending_approval"
                        pendingApproval = approvalFor(pa.toolName ?: "Tool Execution", pa.toolCallId, pa.card)
                    }
                    st.selection?.let { sel ->
                        status = "awaiting_selection"
                        selectionRequest = selectionFor(sel)
                    }
                }
            }
        }

        fun build(): WearReply = fitPayload(
            WearReply(
                status = status,
                response = response,
                transcription = transcription,
                toolCalls = toolNames.toList(),
                pendingApproval = pendingApproval,
                selection = selectionRequest,
                extension = extendSummary
            )
        )
    }

    /**
     * Pushes a run's progress to the watch while it streams, ahead of the
     * folded final reply: the transcript the moment the server has it
     * (`{"transcription"}`), then the reply text so far
     * (`{"partial_response"}`, at most every [PARTIAL_INTERVAL_MS]). Watches
     * that predate this ignore both frames until the final one.
     */
    private inner class WearLiveForwarder(private val nodeId: String, private val path: String) {
        private val text = StringBuilder()
        private var lastSentAt = 0L
        private var sentLength = 0

        fun onEvent(event: RunEvent) {
            when (event.type) {
                "transcription" -> event.text.takeIf { it.isNotEmpty() }?.let {
                    send(WearReply(transcription = it))
                }
                // A new LLM step (or a retried one) starts its text over.
                "step_start", "retry" -> {
                    text.setLength(0)
                    sentLength = 0
                }
                "text_delta" -> {
                    text.append(event.delta)
                    val now = android.os.SystemClock.uptimeMillis()
                    if (text.length > sentLength && now - lastSentAt >= PARTIAL_INTERVAL_MS) {
                        lastSentAt = now
                        sentLength = text.length
                        send(WearReply(partialResponse = clamp(text.toString(), MAX_RESPONSE_CHARS)))
                    }
                }
            }
        }

        private fun send(frame: WearReply) = sendReply(nodeId, path, frame.encode().toByteArray())
    }

    /** Consume an assistant SSE stream on behalf of the watch; one folded reply. */
    private suspend fun runAssistantStream(
        live: WearLiveForwarder? = null,
        block: suspend (onEvent: (RunEvent) -> Unit) -> Unit
    ): WearReply {
        val folder = WearReplyFolder()
        try {
            block { event ->
                live?.onEvent(event)
                folder.onEvent(event)
            }
        } catch (e: io.github.ronganam.dana.data.network.SessionBusyException) {
            // Another device's request is still running in the shared thread.
            return WearReply(status = "completed", response = BUSY_TEXT)
        } catch (e: Exception) {
            Log.e(TAG, "Assistant stream for watch failed", e)
            return WearReply(status = "error", response = e.message ?: "Stream failed")
        }
        return folder.build()
    }

    /** The chat model picked on the phone, so watch requests use it too. */
    private fun chatModel(): String? =
        ServerConfig.prefs(this).getString("chat_model", null)?.ifEmpty { null }

    /**
     * Guarantee the reply fits the data-layer envelope. Tool history is the most
     * expendable field, so it is dropped first; the answer text is trimmed only
     * if the payload still does not fit.
     */
    private fun fitPayload(reply: WearReply): WearReply {
        var payload = reply
        if (payload.byteSize() <= MAX_PAYLOAD_BYTES) return payload

        val tools = payload.toolCalls.orEmpty().toMutableList()
        while (tools.isNotEmpty() && payload.byteSize() > MAX_PAYLOAD_BYTES) {
            tools.removeAt(tools.size - 1)
            payload = payload.copy(toolCalls = tools.toList())
        }
        if (payload.byteSize() <= MAX_PAYLOAD_BYTES) return payload

        val response = payload.response.orEmpty()
        var keep = response.length
        while (keep > 0 && payload.byteSize() > MAX_PAYLOAD_BYTES) {
            keep -= 80
            payload = payload.copy(response = clamp(response, keep.coerceAtLeast(0)))
        }
        // Last: an approval's words, marked cut so the watch answers it only with "no".
        payload.pendingApproval?.takeIf { payload.byteSize() > MAX_PAYLOAD_BYTES && it.body.isNotEmpty() }?.let { pa ->
            payload = payload.copy(pendingApproval = pa.copy(body = clamp(pa.body, 160), cut = true))
        }
        if (payload.byteSize() > MAX_PAYLOAD_BYTES) {
            Log.w(TAG, "Assistant payload still over budget after trimming: ${payload.byteSize()}B")
        }
        return payload
    }

    /**
     * The thread's latest turns, small enough for one data-layer message:
     * id, text (clamped), who said it, tool name. Oldest turns go first
     * when it doesn't fit.
     */
    private fun slimThread(
        messages: List<ChatMessage>,
        sessionId: String = THREAD,
        pending: WearApprovalPrompt? = null,
        selection: WearSelection? = null,
        extension: WearExtension? = null,
    ): WearReply {
        val slim = messages.mapTo(ArrayList(messages.size)) { m ->
            WearThreadMessage(
                id = m.id,
                isUser = m.isUser,
                message = clamp(m.message, MAX_THREAD_MESSAGE_CHARS),
                toolCall = m.toolCall?.let {
                    val step = ToolStep.of(m.id, it)
                    WearToolCall(
                        toolName = it.toolName, label = step.label, failed = step.state == ToolStep.State.Failed,
                        error = clamp(step.reason.orEmpty(), MAX_OPTION_CHARS),
                    )
                }
            )
        }
        fun build() = WearReply(sessionId = sessionId, messages = slim.toList(), pendingApproval = pending, selection = selection, extension = extension)
        var out = build()
        while (slim.size > 1 && out.byteSize() > MAX_PAYLOAD_BYTES) {
            slim.removeAt(0)
            out = build()
        }
        return out
    }

    override fun onMessageReceived(messageEvent: MessageEvent) {
        super.onMessageReceived(messageEvent)
        val path = messageEvent.path
        val nodeId = messageEvent.sourceNodeId
        val data = messageEvent.data

        // Voice frames are handled right here, in arrival order: launching
        // each on the IO pool could reorder audio chunks or run one before
        // the socket exists (it was then dropped). WebSocket calls only queue.
        when (path) {
            WearPaths.VOICE_START -> {
                startVoiceWebSocket(nodeId, conversationOf(data))
                Log.d(TAG, "Handled message path: $path from node: $nodeId")
                return
            }
            WearPaths.VOICE_CHUNK -> {
                activeWebSocket?.send(data.toByteString())
                return
            }
            WearPaths.VOICE_CANCEL -> {
                // The watch stopped listening without speech: drop the
                // stream instead of asking for a reply to silence.
                activeWebSocket?.close(1000, "Cancelled on watch")
                activeWebSocket = null
                return
            }
            WearPaths.VOICE_STOP -> {
                stopVoiceWebSocket()
                return
            }
        }

        scope.launch {
            try {
                when (path) {
                    // One conversation: the watch's menu and old builds' session lists see just the thread.
                    WearPaths.GET_SESSIONS, WearPaths.GET_RECENT_SESSIONS -> {
                        val one = WearSession.encodeList(listOf(WearSession(THREAD, "Dana")))
                        sendReply(nodeId, WearPaths.response(WearPaths.GET_SESSIONS), one.toByteArray())
                    }
                    // The watch's list: every conversation from any device, the shared one first.
                    WearPaths.GET_CONVERSATIONS -> {
                        val list = try {
                            WatchConversations.forWatch(getApiService().conversations.list(WatchConversations.COUNT, 0))
                        } catch (e: Exception) {
                            Log.w(TAG, "Conversations for the watch failed", e)
                            WearConversationList(error = e.message ?: "Couldn't load the conversations")
                        }
                        sendReply(nodeId, WearPaths.response(WearPaths.GET_CONVERSATIONS), list.encode().toByteArray())
                    }
                    // The latest messages of the thread (or of the conversation the watch picked), with what it waits for.
                    WearPaths.GET_SESSION_DETAIL -> {
                        val id = conversationOf(data)
                        val state = if (id == THREAD) getApiService().chat.thread(THREAD_TURNS) else getApiService().chat.session(id)
                        val pending = state.pendingApproval?.let { approvalFor(it.toolName ?: "Tool Execution", it.toolCallId, it.card) }
                        val detail = slimThread(
                            state.messages.takeLast(THREAD_TURNS), id, pending, state.selection?.let { selectionFor(it) },
                            state.extendSummary.takeIf { it.isNotEmpty() && state.status == "iterations_exceeded" }?.let { WearExtension(it) },
                        )
                        sendReply(nodeId, WearPaths.response(WearPaths.GET_SESSION_DETAIL), fitPayload(detail).encode().toByteArray())
                    }
                    // Older watch builds create a session per conversation; nothing to create now.
                    WearPaths.CREATE_SESSION -> {
                        sendReply(nodeId, WearPaths.response(WearPaths.CREATE_SESSION), WearReply(sessionId = THREAD).encode().toByteArray())
                    }
                    WearPaths.SEND_MESSAGE -> {
                        val msg = WearSendMessage.decode(String(data)) ?: throw IllegalArgumentException("No message")
                        val responseJson = runAssistantStream(WearLiveForwarder(nodeId, WearPaths.response(WearPaths.SEND_MESSAGE))) { onEvent ->
                            getApiService().chat.send(
                                msg.message, msg.conversation.orEmpty().ifBlank { THREAD }, chatModel(), onEvent, device = DEVICE,
                                origin = io.github.ronganam.dana.data.network.MessageOrigin(
                                    msg.input.ifEmpty { io.github.ronganam.dana.data.network.MessageOrigin.SPOKEN },
                                    SURFACE
                                )
                            )
                        }
                        sendReply(nodeId, WearPaths.response(WearPaths.SEND_MESSAGE), responseJson.encode().toByteArray())
                    }
                    WearPaths.APPROVE_ACTION -> {
                        val asked = WearRunAction.decode(String(data)) ?: throw IllegalArgumentException("Unreadable action")
                        val action = RunAction(
                            sessionId = asked.conversation.orEmpty().ifBlank { THREAD },
                            action = asked.action,
                            device = DEVICE,
                            toolCallId = asked.toolCallId?.takeIf { it.isNotEmpty() },
                            selection = asked.selection
                        )
                        val responseJson = runAssistantStream(WearLiveForwarder(nodeId, WearPaths.response(WearPaths.APPROVE_ACTION))) { onEvent ->
                            getApiService().chat.act(action, onEvent)
                        }
                        sendReply(nodeId, WearPaths.response(WearPaths.APPROVE_ACTION), responseJson.encode().toByteArray())
                    }
                    WearPaths.GET_TASKS -> {
                        val tasks = getApiService().tasks.tasks()
                        val items = tasks.map { task ->
                            WearTaskItem(
                                id = task.id, title = task.title, description = task.description ?: "",
                                priority = task.priority, dueDate = task.dueDate ?: "", status = task.status,
                                groupName = task.groupName ?: "", groupEmoji = task.groupEmoji ?: ""
                            )
                        }
                        sendReply(nodeId, WearPaths.response(WearPaths.GET_TASKS), WearTaskItem.encodeList(items).toByteArray())
                    }
                    WearPaths.UPDATE_TASK_STATUS -> {
                        val req = TaskStatusRequest.decode(String(data)) ?: throw IllegalArgumentException("Unreadable task status")
                        // Queued and retried if the server is unreachable.
                        val result = TaskActionQueue.setStatus(applicationContext, req.taskId, req.status)
                        val reply = TaskActionReply(success = result != SubmitResult.REJECTED, queued = result == SubmitResult.QUEUED)
                        sendReply(nodeId, WearPaths.response(WearPaths.UPDATE_TASK_STATUS), reply.encode().toByteArray())
                    }
                    WearPaths.SNOOZE_TASK -> {
                        // Any snooze kind the watch offers: time (minutes),
                        // place (location + event), car (action) or wake.
                        val req = SnoozeRequest.decode(String(data)) ?: throw IllegalArgumentException("Unreadable snooze")
                        val result = TaskActionQueue.snooze(applicationContext, req.taskId, TaskSnooze(req.type, req.minutes, req.location, req.event, req.action))
                        val reply = TaskActionReply(success = result != SubmitResult.REJECTED, queued = result == SubmitResult.QUEUED)
                        sendReply(nodeId, WearPaths.response(WearPaths.SNOOZE_TASK), reply.encode().toByteArray())
                    }
                    WearPaths.SUGGESTION_ACTION -> {
                        // Accept / Dismiss from the watch's "Waiting on you" tile.
                        val req = SuggestionAction.decode(String(data)) ?: throw IllegalArgumentException("Unreadable suggestion action")
                        val id = req.id
                        val ok = if (req.action == "accept") {
                            getApiService().calls.accept(id); true
                        } else getApiService().calls.dismiss(id)
                        sendReply(nodeId, WearPaths.response(WearPaths.SUGGESTION_ACTION), SuggestionActionReply(ok, id).encode().toByteArray())
                        io.github.ronganam.dana.DanaWidgets.refresh(applicationContext)
                    }
                    WearPaths.SHOPPING_ACTION -> {
                        // Tick / untick / add from the watch: the same path as a tap on the phone.
                        val request = ShopRequest.decode(String(data)) ?: throw IllegalArgumentException("Unreadable shopping action")
                        val outcome = io.github.ronganam.dana.data.shopping.ShoppingWatch.handle(applicationContext, request)
                        sendReply(nodeId, WearPaths.response(WearPaths.SHOPPING_ACTION), outcome.encode().toByteArray())
                    }
                    WearPaths.GET_WAITING -> {
                        // The watch opened Live / Waiting on you: read both fresh and send the snapshot.
                        WatchLiveBridge.refresh(applicationContext, send = true, force = true)
                    }
                    WearPaths.WAITING_ACTION -> {
                        // Approve / Deny / an activity's answer from the watch, with the phone's credentials.
                        val request = WatchAnswer.decode(String(data)) ?: throw IllegalArgumentException("Unreadable answer")
                        val reply = WatchLiveBridge.answer(applicationContext, request)
                        sendReply(nodeId, WearPaths.response(WearPaths.WAITING_ACTION), reply.encode().toByteArray())
                    }
                    WearPaths.PAIR_WATCH -> {
                        // A code of kind "watch" that the watch redeems itself (its own device and token).
                        val request = WearPairRequest.decode(String(data)) ?: WearPairRequest()
                        val offer = WatchPairingOffer.offer(ServerConfig.load(applicationContext), request)
                        sendReply(nodeId, WearPaths.response(WearPaths.PAIR_WATCH), offer.encode().toByteArray())
                    }
                    WearPaths.REMINDER_HANDLED_ON_WATCH -> {
                        ReminderHandled.decode(String(data))?.let { WearReminderBridge.dismissOnPhone(applicationContext, it.taskId) }
                    }
                }
                Log.d("WearMessageListener", "Handled message path: $path from node: $nodeId")
            } catch (e: Exception) {
                Log.e("WearMessageListener", "Error handling message path: $path", e)
                sendReply(nodeId, WearPaths.RESPONSE_ERROR, WearReply(error = e.message ?: "Unknown error").encode().toByteArray())
            }
        }
    }

    private fun startVoiceWebSocket(nodeId: String, conversation: String) {
        activeWebSocket?.close(1000, "Superseded by a new voice turn")
        activeWebSocket = null
        activeNodeId = nodeId
        activeConversation = conversation
        val config = ServerConfig.load(this)
        val request = config.api().chat.voiceRequest(config.url, config.token, conversation, chatModel(), DEVICE, SURFACE)

        val client = io.github.ronganam.dana.data.network.HttpClients.wearProxyWebSocket

        // The socket streams the run's events; the watch gets one folded reply.
        var folder = WearReplyFolder()
        var live = WearLiveForwarder(nodeId, WearPaths.RESPONSE_VOICE_STREAM)
        activeWebSocket = client.newWebSocket(request, object : WebSocketListener() {
            override fun onMessage(webSocket: WebSocket, text: String) {
                val event = ChatApi.parseEvent(text) ?: return
                live.onEvent(event)
                when (event.type) {
                    "no_speech" -> {
                        val reply = WearReply(status = "completed", response = "I couldn't hear anything.", transcription = "")
                        sendReply(nodeId, WearPaths.RESPONSE_VOICE_STREAM, reply.encode().toByteArray())
                    }
                    "state" -> {
                        folder.onEvent(event)
                        sendReply(nodeId, WearPaths.RESPONSE_VOICE_STREAM, folder.build().encode().toByteArray())
                        folder = WearReplyFolder()
                        live = WearLiveForwarder(nodeId, WearPaths.RESPONSE_VOICE_STREAM)
                    }
                    else -> folder.onEvent(event)
                }
            }

            override fun onFailure(webSocket: WebSocket, t: Throwable, response: Response?) {
                Log.e("WearMessageListener", "Proxy Voice WebSocket Failure: ${t.message}", t)
                val current = activeWebSocket
                if (current != null && current !== webSocket) return // a superseded turn's socket
                sendReply(nodeId, WearPaths.RESPONSE_VOICE_STREAM, WearReply(error = "Voice connection failed: " + t.message).encode().toByteArray())
                activeWebSocket = null
            }
        })
    }

    private fun stopVoiceWebSocket() {
        val ws = activeWebSocket ?: return
        try {
            ws.send(ChatApi.voiceStop(activeConversation, 16000, null, null))
        } catch (e: Exception) {
            Log.e("WearMessageListener", "Error sending stop event to WebSocket", e)
        }
    }

    private fun sendReply(nodeId: String, path: String, data: ByteArray) {
        Wearable.getMessageClient(applicationContext).sendMessage(nodeId, path, data)
            .addOnFailureListener { e ->
                Log.e("WearMessageListener", "Failed to send reply to watch: $path", e)
            }
    }

    override fun onDestroy() {
        super.onDestroy()
        activeWebSocket?.close(1000, "Service destroyed")
    }
}
