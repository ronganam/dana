package io.github.ronganam.dana.data.wear

import io.github.ronganam.dana.data.gate.GateButton
import io.github.ronganam.dana.data.network.TaskSnooze
import io.github.ronganam.dana.data.network.ServerConfig
import io.github.ronganam.dana.protocol.ReminderHandled
import io.github.ronganam.dana.protocol.ShopRequest
import io.github.ronganam.dana.protocol.ReminderTaken
import io.github.ronganam.dana.protocol.SnoozeRequest
import io.github.ronganam.dana.protocol.SuggestionAction
import io.github.ronganam.dana.protocol.SuggestionActionReply
import io.github.ronganam.dana.protocol.TaskActionReply
import io.github.ronganam.dana.protocol.TaskStatusRequest
import io.github.ronganam.dana.protocol.WatchAlert
import io.github.ronganam.dana.protocol.WatchAnswer
import io.github.ronganam.dana.protocol.WatchGate
import io.github.ronganam.dana.protocol.WatchTalk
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
import android.util.Log
import io.github.ronganam.dana.data.network.ApiService
import io.github.ronganam.dana.data.network.ChatApi
import io.github.ronganam.dana.data.network.RunAction
import io.github.ronganam.dana.data.network.RunEvent
import io.github.ronganam.dana.data.models.ApprovalWords
import io.github.ronganam.dana.data.models.ChatMessage
import io.github.ronganam.dana.data.chat.ToolStep
import io.github.ronganam.dana.data.chat.isInternalStep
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
import okio.ByteString.Companion.toByteString

class WearMessageListenerService : WearableListenerService() {

    internal companion object {
        const val TAG = "WearMessageListener"

        /** The day the watch shows is read again when it asks and the last reading is older than this. */
        const val SNAPSHOT_FRESH_MS = 5 * 60_000L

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

        /** The same for the words so far while the user talks. */
        const val HEARD_INTERVAL_MS = 250L

        /** A dropped run stream is followed again this many times. */
        const val FOLLOW_ATTEMPTS = 3
        /** How long a voice turn whose socket dropped while transcribing waits for its run to show up. */
        const val RECOVER_WAIT_MS = 30_000L
        const val RECOVER_POLL_MS = 1_500L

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
        const val UNREACHABLE_TEXT = "Your phone couldn't reach Dana. Try again."
        const val LOST_TEXT = "Dana didn't get that. Try again."
        const val CARD_ONLY_TEXT = "A connected app asks for this: open it in Dana on your phone and read it all to answer it."

        /**
         * The voice turn in flight, for the whole process: Play services
         * destroys this service between messages and makes a new one for the
         * next, which must still find the socket (its audio and stop frame were
         * dropped), and destroying one must not end the turn.
         */
        @Volatile private var voiceTurn: VoiceTurn? = null

        /** Truncate to a character budget without splitting surrogate pairs. */
        private fun clamp(text: String, maxChars: Int): String =
            if (text.length <= maxChars) text else text.take(maxChars - 1) + "…"

        /**
         * The waiting call with its approval card in words (server `docs/agent-actions.md` → "The approval card"), the
         * same words as every surface. A body too long for the watch is cut and marked, so the watch offers only "no";
         * so is a connected app's request (its card's `asker`, also on a chat session's pending approval), which is
         * approved only on its card on the phone (the server refuses an approve of it from the watch too): the watch
         * shows who asks ([WearApprovalPrompt.asker]), its no and Open on phone.
         */
        internal fun approvalFor(toolName: String, callId: String, card: ApprovalWords?): WearApprovalPrompt {
            val body = card?.body.orEmpty()
            val cut = body.length > MAX_APPROVAL_BODY_CHARS || body.endsWith("…") || card?.byApp == true
            return WearApprovalPrompt(
                toolName = toolName, toolCallId = callId,
                title = clamp(card?.title.orEmpty(), MAX_OPTION_CHARS * 2), bodyLabel = clamp(card?.bodyLabel.orEmpty(), MAX_OPTION_CHARS),
                body = clamp(body, MAX_APPROVAL_BODY_CHARS), yes = clamp(card?.yes.orEmpty(), 24), no = clamp(card?.no.orEmpty(), 24),
                cut = cut, asker = clamp(card?.asker?.trim().orEmpty(), MAX_OPTION_CHARS),
            )
        }
    }

    /** Bound the selection list so a verbose prompt cannot blow the payload. */
    private fun clampOptions(options: List<SelectionOption>): List<WearOption> =
        options.take(MAX_SELECTION_OPTIONS).map { WearOption(clamp(it.label, MAX_OPTION_CHARS), clamp(it.value, MAX_OPTION_CHARS)) }

    /**
     * The pick the run waits for; a connected app's names the app ([WearSelection.asker]): it is picked only on
     * its card on the phone (the server refuses a pick of it from the watch too: `card_only`).
     */
    private fun selectionFor(sel: SelectionRequest) =
        WearSelection(prompt = clamp(sel.prompt, MAX_OPTION_CHARS * 2), multiple = sel.multiple, options = clampOptions(sel.options),
            asker = clamp(sel.asker, MAX_OPTION_CHARS), toolCallId = sel.toolCallId)

    private val job = SupervisorJob()
    private val scope = CoroutineScope(Dispatchers.IO + job)

    /**
     * One watch voice turn: the socket to the server, whether its stop frame
     * went out (the server then runs the turn whatever happens to the socket),
     * the run it started, and whether the watch already got its answer. The
     * audio that comes while its chat is still being made ([open] false) waits.
     */
    private class VoiceTurn(val nodeId: String, @Volatile var conversation: String) {
        @Volatile var socket: WebSocket? = null
        @Volatile var stopSent = false
        private var open = false
        private var stopAsked = false
        private val waiting = ArrayDeque<okio.ByteString>()

        fun audio(bytes: okio.ByteString) = synchronized(this) { if (open) socket?.send(bytes) else waiting.add(bytes) }

        /** The socket is there: what was said meanwhile goes first. True when the user was already done talking. */
        fun opened(): Boolean = synchronized(this) {
            open = true
            while (waiting.isNotEmpty()) socket?.send(waiting.removeFirst())
            stopAsked
        }

        /** The user is done talking; false: the stop goes out when the socket is there. */
        fun mayStop(): Boolean = synchronized(this) { stopAsked = true; open }

        @Volatile var runId: String? = null
        @Volatile var lastSeq = 0
        private val answered = java.util.concurrent.atomic.AtomicBoolean(false)
        val isAnswered: Boolean get() = answered.get()
        /** True once, for whoever answers the watch first. */
        fun claimAnswer(): Boolean = answered.compareAndSet(false, true)
    }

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
                "tool_start" -> if (toolNames.size < MAX_WEAR_TOOL_CALLS && !isInternalStep(event.name)) {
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
                    extendSummary = WearExtension(event.summary, event.id)
                }
                "state" -> event.state?.let { st ->
                    status = st.status
                    st.extendSummary.takeIf { it.isNotEmpty() }?.let {
                        extendSummary = WearExtension(it, st.pendingApproval?.toolCallId.orEmpty())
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
     * folded final reply: the words so far while the user talks (`{"heard"}`, at
     * most every [HEARD_INTERVAL_MS]), the transcript the moment the server has it
     * (`{"transcription"}`), then the reply text so far
     * (`{"partial_response"}`, at most every [PARTIAL_INTERVAL_MS]). Watches
     * that predate this ignore both frames until the final one.
     */
    private inner class WearLiveForwarder(private val nodeId: String, private val path: String) {
        private val text = StringBuilder()
        private var lastSentAt = 0L
        private var sentLength = 0
        private var heardSentAt = 0L

        fun onEvent(event: RunEvent) {
            when (event.type) {
                "transcription_partial" -> {
                    val now = android.os.SystemClock.uptimeMillis()
                    if (event.text.isNotBlank() && now - heardSentAt >= HEARD_INTERVAL_MS) {
                        heardSentAt = now
                        // The newest words are the ones to see.
                        send(WearReply(heard = event.text.takeLast(MAX_RESPONSE_CHARS)))
                    }
                }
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

    /**
     * Consume an assistant SSE stream on behalf of the watch; one folded reply.
     * The app is held awake meanwhile ([WatchTurns]); a stream that drops after
     * the run started is followed on ([ChatApi.attach]) instead of failing,
     * since the run goes on on the server.
     */
    private suspend fun runAssistantStream(
        conversation: String,
        live: WearLiveForwarder? = null,
        block: suspend (onEvent: (RunEvent) -> Unit) -> Unit
    ): WearReply {
        val folder = WearReplyFolder()
        var runId: String? = null
        var lastSeq = 0
        var gotState = false
        val onEvent: (RunEvent) -> Unit = { event ->
            event.runId?.takeIf { it.isNotEmpty() }?.let { runId = it }
            event.seq?.let { lastSeq = it }
            if (event.type == "state") gotState = true
            live?.onEvent(event)
            folder.onEvent(event)
        }
        WatchTurns.begin(applicationContext)
        try {
            try {
                block(onEvent)
            } catch (e: java.io.IOException) {
                val run = runId
                if (run == null || gotState) throw e
                Log.w(TAG, "Watch request's stream dropped; following run $run", e)
                followRun(conversation, run) { lastSeq }.invoke(onEvent)
            }
        } catch (e: io.github.ronganam.dana.data.network.SessionBusyException) {
            // Another device's request is still running in the shared thread.
            return WearReply(status = "completed", response = BUSY_TEXT)
        } catch (e: io.github.ronganam.dana.data.network.AnswerRefusedException) {
            // A connected app's request answered from the watch (an older watch), or a prompt that no longer waits: the server's sentence.
            return WearReply(status = "completed", response = e.sentence.ifBlank { CARD_ONLY_TEXT })
        } catch (e: kotlinx.coroutines.CancellationException) {
            throw e
        } catch (e: Exception) {
            Log.e(TAG, "Assistant stream for watch failed", e)
            return WearReply(status = "error", response = watchError(e))
        } finally {
            WatchTurns.end()
        }
        return folder.build()
    }

    /** Follow [runId] after its stream dropped, retrying a dropped follow a few times. */
    private fun followRun(conversation: String, runId: String, lastSeq: () -> Int): suspend ((RunEvent) -> Unit) -> Unit = { onEvent ->
        var attempt = 0
        while (true) {
            try {
                getApiService().chat.attach(conversation, runId, lastSeq(), onEvent)
                break
            } catch (e: java.io.IOException) {
                if (++attempt >= FOLLOW_ATTEMPTS) throw e
                kotlinx.coroutines.delay(1_000L * attempt)
            }
        }
    }

    /** A failure in words for the watch: never an exception's bare message (often null). */
    private fun watchError(e: Exception): String = when (e) {
        is java.io.IOException -> UNREACHABLE_TEXT
        else -> e.message?.takeIf { it.isNotBlank() && it != "null" } ?: LOST_TEXT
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
        val slim = messages.filterNot { isInternalStep(it.toolCall?.toolName.orEmpty()) }.mapTo(ArrayList(messages.size)) { m ->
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
                val talk = WearConversationRef.decode(String(data))?.talk
                if (talk == null) startVoiceWebSocket(newVoiceTurn(nodeId, conversationOf(data))) else talkAbout(newVoiceTurn(nodeId, THREAD), talk)
                Log.d(TAG, "Handled message path: $path from node: $nodeId")
                return
            }
            WearPaths.VOICE_CHUNK -> {
                voiceTurn?.audio(data.toByteString())
                return
            }
            WearPaths.VOICE_CANCEL -> {
                // The watch stopped listening without speech: drop the
                // stream instead of asking for a reply to silence.
                voiceTurn?.let { turn ->
                    voiceTurn = null
                    turn.socket?.close(1000, "Cancelled on watch")
                    if (turn.claimAnswer()) WatchTurns.end()
                }
                return
            }
            WearPaths.VOICE_STOP -> {
                stopVoiceWebSocket()
                return
            }
            WearPaths.GATE_OPEN -> {
                WatchGate.decode(String(data))?.let { GateButton.pressed(applicationContext, it.id) }
                return
            }
            WearPaths.ALERT_HANDLED_ON_WATCH -> {
                // "Got it" on the watch: the phone stops buzzing at once.
                WatchAlert.decode(String(data))?.let { io.github.ronganam.dana.push.LiveAlert.stop(applicationContext, it.id) }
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
                            state.extendSummary.takeIf { it.isNotEmpty() && state.status == "iterations_exceeded" }?.let { WearExtension(it, state.pendingApproval?.toolCallId.orEmpty()) },
                        )
                        sendReply(nodeId, WearPaths.response(WearPaths.GET_SESSION_DETAIL), fitPayload(detail).encode().toByteArray())
                    }
                    // Older watch builds create a session per conversation; nothing to create now.
                    WearPaths.CREATE_SESSION -> {
                        sendReply(nodeId, WearPaths.response(WearPaths.CREATE_SESSION), WearReply(sessionId = THREAD).encode().toByteArray())
                    }
                    WearPaths.SEND_MESSAGE -> {
                        val msg = WearSendMessage.decode(String(data)) ?: throw IllegalArgumentException("No message")
                        val conversation = msg.conversation.orEmpty().ifBlank { THREAD }
                        val responseJson = runAssistantStream(conversation, WearLiveForwarder(nodeId, WearPaths.response(WearPaths.SEND_MESSAGE))) { onEvent ->
                            getApiService().chat.send(
                                msg.message, msg.conversation.orEmpty().ifBlank { THREAD }, chatModel(), onEvent, device = DEVICE,
                                origin = io.github.ronganam.dana.data.network.MessageOrigin(
                                    msg.input.ifEmpty { io.github.ronganam.dana.data.network.MessageOrigin.SPOKEN },
                                    SURFACE
                                )
                            )
                        }
                        sendReply(nodeId, WearPaths.response(WearPaths.SEND_MESSAGE), responseJson.encode().toByteArray())
                        tellAsked(nodeId, conversation, responseJson)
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
                        val responseJson = runAssistantStream(action.sessionId, WearLiveForwarder(nodeId, WearPaths.response(WearPaths.APPROVE_ACTION))) { onEvent ->
                            getApiService().chat.act(action, onEvent = onEvent)
                        }
                        sendReply(nodeId, WearPaths.response(WearPaths.APPROVE_ACTION), responseJson.encode().toByteArray())
                        tellAsked(nodeId, action.sessionId, responseJson)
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
                        reminderTaken(nodeId, req.taskId, req.status, result)
                    }
                    WearPaths.SNOOZE_TASK -> {
                        // Any snooze kind the watch offers: time (minutes),
                        // place (location + event), car (action) or wake.
                        val req = SnoozeRequest.decode(String(data)) ?: throw IllegalArgumentException("Unreadable snooze")
                        val result = TaskActionQueue.snooze(applicationContext, req.taskId, TaskSnooze(req.type, req.minutes, req.location, req.event, req.action))
                        val reply = TaskActionReply(success = result != SubmitResult.REJECTED, queued = result == SubmitResult.QUEUED)
                        sendReply(nodeId, WearPaths.response(WearPaths.SNOOZE_TASK), reply.encode().toByteArray())
                        reminderTaken(nodeId, req.taskId, "", result)
                    }
                    WearPaths.SUGGESTION_ACTION -> {
                        // Accept / Dismiss from the watch's tile (no list of needs).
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
                        // The watch opened Live / Needs you: read both fresh and send the snapshot.
                        WatchLiveBridge.refresh(applicationContext, send = true, force = true)
                        // The day with its events and reminders is the widgets' snapshot: read again when it isn't fresh.
                        if (WatchLiveBridge.snapshotAge(applicationContext) > SNAPSHOT_FRESH_MS) io.github.ronganam.dana.DanaWidgets.refresh(applicationContext)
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
                sendReply(nodeId, WearPaths.RESPONSE_ERROR, WearReply(error = watchError(e)).encode().toByteArray())
            }
        }
    }

    /** A new voice turn takes the place of the last one. */
    private fun newVoiceTurn(nodeId: String, conversation: String): VoiceTurn {
        voiceTurn?.let { old ->
            old.socket?.close(1000, "Superseded by a new voice turn")
            if (old.claimAnswer()) WatchTurns.end()
        }
        WatchTurns.begin(applicationContext)
        return VoiceTurn(nodeId, conversation).also { voiceTurn = it }
    }

    /**
     * A voice turn that starts a chat about something (a card of the watch): the chat is made first, the watch hears which
     * one it is (what is said next goes there too), then the turn goes on in it.
     */
    private fun talkAbout(turn: VoiceTurn, talk: WatchTalk) {
        scope.launch {
            try {
                turn.conversation = getApiService().conversations.about(talk.kind, talk.id)
                sendReply(turn.nodeId, WearPaths.RESPONSE_VOICE_STREAM, WearReply(sessionId = turn.conversation, talk = talk).encode().toByteArray())
                // Cancelled, or another turn began meanwhile.
                if (!turn.isAnswered && voiceTurn === turn) startVoiceWebSocket(turn)
            } catch (e: kotlinx.coroutines.CancellationException) {
                throw e
            } catch (e: Exception) {
                Log.w(TAG, "No chat about ${talk.kind}: ${e.javaClass.simpleName}")
                answerVoice(turn, WearReply(error = watchError(e)))
            }
        }
    }

    /**
     * A voice turn from the watch: PCM goes up the socket, the run's events
     * come down and are folded into one reply. The socket is closed once the
     * reply is out (one socket per turn: a socket left open broke later and
     * its failure reached the watch as an error after the answer). If it
     * drops after the stop frame went out, the server runs the turn anyway, so
     * the run is followed over SSE instead ([recoverVoiceTurn]).
     */
    private fun startVoiceWebSocket(turn: VoiceTurn) {
        val config = ServerConfig.load(this)
        val request = config.api().chat.voiceRequest(config.url, config.token, turn.conversation, chatModel(), DEVICE, SURFACE)

        val client = io.github.ronganam.dana.data.network.HttpClients.wearProxyWebSocket

        // The socket streams the run's events; the watch gets one folded reply.
        val folder = WearReplyFolder()
        val live = WearLiveForwarder(turn.nodeId, WearPaths.RESPONSE_VOICE_STREAM)
        turn.socket = client.newWebSocket(request, object : WebSocketListener() {
            override fun onMessage(webSocket: WebSocket, text: String) {
                if (turn.isAnswered) return
                val event = ChatApi.parseEvent(text) ?: return
                event.runId?.takeIf { it.isNotEmpty() }?.let { turn.runId = it }
                event.seq?.let { turn.lastSeq = it }
                live.onEvent(event)
                when (event.type) {
                    "no_speech" -> {
                        answerVoice(turn, WearReply(status = "completed", response = "I couldn't hear anything.", transcription = ""))
                        webSocket.close(1000, "No speech")
                    }
                    "state" -> {
                        folder.onEvent(event)
                        answerVoice(turn, folder.build())
                        webSocket.close(1000, "Turn done")
                    }
                    else -> folder.onEvent(event)
                }
            }

            override fun onFailure(webSocket: WebSocket, t: Throwable, response: Response?) {
                if (turn.isAnswered || voiceTurn !== turn) return // answered, cancelled or superseded
                Log.w(TAG, "Voice socket for the watch dropped (stop sent: ${turn.stopSent}, run ${turn.runId}): ${t::class.simpleName}: ${t.message}")
                turn.socket = null
                if (turn.stopSent) {
                    scope.launch { recoverVoiceTurn(turn, folder, live) }
                } else {
                    answerVoice(turn, WearReply(error = UNREACHABLE_TEXT))
                }
            }
        })
        if (turn.opened()) sendVoiceStop(turn)
    }

    private fun stopVoiceWebSocket() {
        val turn = voiceTurn ?: return
        if (turn.mayStop()) sendVoiceStop(turn)
    }

    private fun sendVoiceStop(turn: VoiceTurn) {
        val ws = turn.socket
        if (ws == null || !ws.send(ChatApi.voiceStop(turn.conversation, 16000, null, null))) {
            // The socket is gone before the stop went out: nothing reached Dana.
            if (!turn.isAnswered) answerVoice(turn, WearReply(error = UNREACHABLE_TEXT))
            return
        }
        turn.stopSent = true
    }

    /** Send the watch the turn's one answer (only the first counts) and let the app rest. */
    private fun answerVoice(turn: VoiceTurn, reply: WearReply) {
        if (!turn.claimAnswer()) return
        sendReply(turn.nodeId, WearPaths.RESPONSE_VOICE_STREAM, reply.encode().toByteArray())
        tellAsked(turn.nodeId, turn.conversation, reply)
        if (voiceTurn === turn) voiceTurn = null
        WatchTurns.end()
    }

    /**
     * The socket dropped after the stop frame: the server transcribes and runs
     * the turn regardless. Follow its run when it is known; before the run
     * started (still transcribing), wait for it to appear in the conversation.
     * The watch gets the run's reply, or the conversation's latest turns when
     * the run finished unseen, rather than an error for a request Dana did.
     */
    private suspend fun recoverVoiceTurn(turn: VoiceTurn, folder: WearReplyFolder, live: WearLiveForwarder) {
        val onEvent: (RunEvent) -> Unit = { event ->
            event.seq?.let { turn.lastSeq = it }
            live.onEvent(event)
            folder.onEvent(event)
        }
        try {
            val known = turn.runId
            if (known != null) {
                followRun(turn.conversation, known) { turn.lastSeq }.invoke(onEvent)
                answerVoice(turn, folder.build())
                return
            }
            val api = getApiService()
            suspend fun state() = if (turn.conversation == THREAD) api.chat.thread(THREAD_TURNS) else api.chat.session(turn.conversation)
            val before = state().messages.lastOrNull()?.id
            val deadline = android.os.SystemClock.uptimeMillis() + RECOVER_WAIT_MS
            while (android.os.SystemClock.uptimeMillis() < deadline && !turn.isAnswered) {
                val now = state()
                val active = now.activeRunId?.takeIf { it.isNotEmpty() }
                if (active != null) {
                    turn.runId = active
                    turn.lastSeq = 0
                    followRun(turn.conversation, active) { turn.lastSeq }.invoke(onEvent)
                    answerVoice(turn, folder.build())
                    return
                }
                if (now.messages.lastOrNull()?.id != before) {
                    // It ran and finished between two looks: show where the conversation is.
                    answerVoice(turn, slimThread(now.messages.takeLast(THREAD_TURNS), turn.conversation))
                    return
                }
                kotlinx.coroutines.delay(RECOVER_POLL_MS)
            }
            answerVoice(turn, WearReply(error = LOST_TEXT))
        } catch (e: kotlinx.coroutines.CancellationException) {
            throw e
        } catch (e: Exception) {
            Log.e(TAG, "Couldn't recover the watch's voice turn", e)
            answerVoice(turn, WearReply(error = watchError(e)))
        }
    }

    /**
     * The request the watch made waits for the owner's OK: told on a path of its own, which wakes the watch's app
     * when its screen is gone (the reply reaches only an open one), so it buzzes and shows the card.
     */
    private fun tellAsked(nodeId: String, conversation: String, reply: WearReply) {
        val approval = WatchLiveBridge.askedOnWatch(conversation, reply.pendingApproval ?: return)
        sendReply(nodeId, WearPaths.APPROVAL_ASKED, approval.encode().toByteArray())
    }

    /** The server has it: the watch hears when, and a list read from now on knows of it. A queued one is heard of with a later read. */
    private fun reminderTaken(nodeId: String, taskId: String, status: String, result: SubmitResult) {
        if (result == SubmitResult.QUEUED) return
        sendReply(nodeId, WearPaths.REMINDER_TAKEN, ReminderTaken(taskId, status, System.currentTimeMillis()).encode().toByteArray())
        io.github.ronganam.dana.DanaWidgets.refresh(applicationContext)
    }

    private fun sendReply(nodeId: String, path: String, data: ByteArray) {
        Wearable.getMessageClient(applicationContext).sendMessage(nodeId, path, data)
            .addOnFailureListener { e ->
                Log.e("WearMessageListener", "Failed to send reply to watch: $path", e)
            }
    }

    // No onDestroy teardown: a voice turn outlives this instance (see [voiceTurn]),
    // and the requests on [scope] finish and answer the watch on their own.
}
