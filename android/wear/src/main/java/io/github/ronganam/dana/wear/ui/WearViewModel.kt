package io.github.ronganam.dana.wear.ui

import io.github.ronganam.dana.protocol.WearConversationList
import io.github.ronganam.dana.protocol.WearPaths
import io.github.ronganam.dana.protocol.WearReply
import io.github.ronganam.dana.protocol.WearRunAction
import io.github.ronganam.dana.protocol.WearSendMessage
import io.github.ronganam.dana.protocol.WearToolCall
import android.annotation.SuppressLint
import android.content.Context
import android.media.AudioFormat
import android.media.AudioRecord
import android.media.MediaRecorder
import android.util.Log
import androidx.lifecycle.AndroidViewModel
import android.app.Application
import androidx.annotation.StringRes
import io.github.ronganam.dana.wear.R
import androidx.lifecycle.viewModelScope
import android.os.SystemClock
import io.github.ronganam.dana.wear.data.PhoneNode
import io.github.ronganam.dana.wear.data.WearPrefs
import io.github.ronganam.dana.wear.perf.WearPerf
import io.github.ronganam.dana.wear.speech.ReplySpeaker
import io.github.ronganam.dana.wear.speech.SpeakRule
import kotlinx.coroutines.channels.Channel
import kotlinx.coroutines.delay
import kotlinx.coroutines.withContext
import com.google.android.gms.wearable.MessageClient
import com.google.android.gms.wearable.MessageEvent
import com.google.android.gms.wearable.Wearable
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.launch
import io.github.ronganam.dana.protocol.WatchApproval
import io.github.ronganam.dana.protocol.WatchTalk
import io.github.ronganam.dana.wear.debug.DebugSamples
import io.github.ronganam.dana.wear.live.ApprovalAlert
import java.util.UUID

/**
 * The call the run waits on, in the approval card's words (server `docs/agent-actions.md` → "The approval card"):
 * [title] names the target, [body] the exact words under [bodyLabel], [yes] / [no] the buttons. [cut]: the words
 * were too long for the watch, so only [no] is offered.
 */
data class WearToolApproval(
    val toolName: String,
    val title: String = "",
    val bodyLabel: String = "",
    val body: String = "",
    val yes: String = "",
    val no: String = "",
    val cut: Boolean = false,
    /** The connected app it was asked for: approved only on its card on the phone (its no and Open on phone here). */
    val asker: String = "",
    /** The call this card shows, named by its answer. */
    val toolCallId: String = "",
) {
    /** No yes on the watch: the words were cut, or a connected app asks. */
    val phoneOnly: Boolean get() = cut || asker.isNotBlank()
}

/** A line of the thread; a tool step ([isToolCall]) carries its step words in [text], [failed] and why ([error]). */
data class WearChatMessage(
    val id: String,
    val text: String,
    val isUser: Boolean,
    val isToolCall: Boolean = false,
    val toolName: String? = null,
    val toolArgs: String? = null,
    val isStreaming: Boolean = false,
    val failed: Boolean = false,
    val error: String = "",
)

data class WearSelectionOption(
    val label: String,
    val value: String
)

data class WearSelectionRequest(
    val prompt: String,
    val options: List<WearSelectionOption>,
    val multiple: Boolean = false,
    /** The connected app it was asked for: picked only on its card on the phone (Cancel and Open on phone here). */
    val asker: String = "",
    val toolCallId: String = ""
) {
    val phoneOnly: Boolean get() = asker.isNotBlank()
}

/** A run that hit its step limit and is waiting on the user's decision. */
data class WearPendingExtension(
    val summary: String,
    val toolCallId: String = ""
)

/** An answer to what the conversation [session] waits for, naming the prompt the watch showed ([callId], empty from an older phone). */
internal fun answerTo(callId: String?, session: String, action: String, selection: List<Int>? = null) = WearRunAction(
    session, action, toolCallId = callId?.ifEmpty { null }, selection = selection, conversation = WatchConversationRules.wire(session)
)

/** What waits for the user after an answer to [answered] did not get to the phone: a newer card stays, else the same one again. */
internal fun <T> unsentCard(now: T?, answered: T?): T? = now ?: answered

class WearViewModel(app: Application) : AndroidViewModel(app), MessageClient.OnMessageReceivedListener {
    private fun str(@StringRes id: Int): String = getApplication<Application>().getString(id)


    private lateinit var appContext: Context
    private lateinit var prefs: WearPrefs

    private val _statusText = MutableStateFlow(str(R.string.status_ready))
    val statusText: StateFlow<String> = _statusText.asStateFlow()

    private val _isRecording = MutableStateFlow(false)
    val isRecording: StateFlow<Boolean> = _isRecording.asStateFlow()

    private val _lastAssistantResponse = MutableStateFlow(str(R.string.tap_mic_to_speak))
    val lastAssistantResponse: StateFlow<String> = _lastAssistantResponse.asStateFlow()

    /** Empty = nothing said yet: the screen shows the day (TodayBlock) above the mic. */
    private val _chatMessages = MutableStateFlow<List<WearChatMessage>>(emptyList())
    val chatMessages: StateFlow<List<WearChatMessage>> = _chatMessages.asStateFlow()

    private val _pendingApproval = MutableStateFlow<WearToolApproval?>(null)
    val pendingApproval: StateFlow<WearToolApproval?> = _pendingApproval.asStateFlow()

    private val _pendingSelection = MutableStateFlow<WearSelectionRequest?>(null)
    val pendingSelection: StateFlow<WearSelectionRequest?> = _pendingSelection.asStateFlow()

    private val _pendingExtension = MutableStateFlow<WearPendingExtension?>(null)
    val pendingExtension: StateFlow<WearPendingExtension?> = _pendingExtension.asStateFlow()

    private val _currentSessionId = MutableStateFlow("")
    val currentSessionId: StateFlow<String> = _currentSessionId.asStateFlow()

    private val _conversationTitle = MutableStateFlow<String?>(null)
    /** The title of the conversation picked from the list; null in the shared thread. */
    val conversationTitle: StateFlow<String?> = _conversationTitle.asStateFlow()

    private val _conversations = MutableStateFlow(WatchConversationsState())
    /** Side menu → Conversations: every conversation from any device, through the phone. */
    val conversations: StateFlow<WatchConversationsState> = _conversations.asStateFlow()

    private val _speakReplies = MutableStateFlow(true)
    val speakReplies: StateFlow<Boolean> = _speakReplies.asStateFlow()

    private var speaker: ReplySpeaker? = null
    /** Whether the current in-flight turn was spoken (only spoken turns are read aloud). */
    private var lastTurnWasSpoken = false

    private var initialized = false

    private var awaitingReplySince = 0L

    /**
     * A request is with the phone/server and its reply hasn't arrived yet.
     * Goes stale after [REPLY_STALE_MS] so a lost reply can't block
     * auto-listening forever.
     */
    private var awaitingReply: Boolean
        get() = awaitingReplySince > 0 && System.currentTimeMillis() - awaitingReplySince < REPLY_STALE_MS
        set(value) {
            awaitingReplySince = if (value) System.currentTimeMillis() else 0L
        }

    /**
     * The conversation: Dana's one shared thread (`main`) unless one was picked
     * from Conversations ([openConversation]). The phone bridge sends it with
     * `device: "watch"`, so the phone, the Mac and the watch all read the same
     * conversation.
     */
    private var conversation: String = THREAD_ID
    private val sessionId: String get() = conversation

    /**
     * What the next thing said starts a chat about ([talkAbout]); null once the phone said which conversation that is
     * ([conversation] is then that one), and in every other conversation.
     */
    private var talk: WatchTalk? = null

    /** Back to the shared thread (every way of starting over leads there). */
    private fun toThread() {
        talk = null
        conversation = THREAD_ID
        _conversationTitle.value = null
        _currentSessionId.value = THREAD_ID
    }

    fun initialize(context: Context) {
        if (initialized) return
        initialized = true
        appContext = context.applicationContext
        prefs = WearPrefs(appContext)
        speaker = ReplySpeaker(appContext)
        _speakReplies.value = prefs.speakReplies

        _chatMessages.value = emptyList()
        _lastAssistantResponse.value = str(R.string.tap_mic_to_speak)
        _statusText.value = str(R.string.status_ready)

        // Register message listener to receive phone replies
        Wearable.getMessageClient(appContext).addListener(this)
        DebugSamples.attachThread(::onMessage)
        PhoneNode.prefetch(appContext)

        // Answered from its notification, Needs you or the phone: its card goes here too.
        viewModelScope.launch {
            var shown: WatchApproval? = null
            ApprovalAlert.open.collect { now ->
                if (now == null && shown?.sessionId == sessionId) _pendingApproval.value = null
                shown = now
            }
        }

        // Tell the phone which watch-app version we run (for update
        // awareness), off the press-to-listen path.
        viewModelScope.launch {
            delay(5_000)
            io.github.ronganam.dana.wear.data.WearVersionPublisher.publish(appContext)
        }
    }

    private fun markActivity() {
        prefs.lastConversationActivityAt = System.currentTimeMillis()
    }

    /**
     * Whether the user is in the middle of a conversation: speaking, waiting
     * for a reply, answering a prompt, or the last exchange was moments ago.
     */
    private fun isMidConversation(): Boolean {
        if (_isRecording.value || awaitingReply) return true
        if (_pendingApproval.value != null || _pendingSelection.value != null || _pendingExtension.value != null) return true
        // Its card is about to open over this: no microphone under it.
        if (ApprovalAlert.unseen()) return true
        val idleFor = System.currentTimeMillis() - prefs.lastConversationActivityAt
        return prefs.lastConversationActivityAt > 0 && idleFor < CONVERSATION_IDLE_MS
    }

    /**
     * The app was opened (launched or brought back). Start listening in a new
     * conversation right away, unless the user is in the middle of one; then
     * keep it (and reload it if the app process was restarted).
     */
    fun onAppOpened(canListen: Boolean) {
        if (!initialized) return
        if (isMidConversation()) {
            if (_currentSessionId.value.isEmpty()) {
                // Fresh process: pick the conversation back up.
                toThread()
                _statusText.value = str(R.string.status_loading_chat)
                loadSessionHistory(THREAD_ID)
            }
            return
        }
        if (canListen) {
            startNewSessionAndListen(handsFree = true)
        } else {
            startNewChat()
        }
    }

    fun setSpeakReplies(enabled: Boolean) {
        if (!initialized) return
        prefs.speakReplies = enabled
        _speakReplies.value = enabled
        if (!enabled) speaker?.stop()
    }

    fun reloadConfiguration() {
        // Only refresh config from prefs — do NOT change session or load history
        _statusText.value = str(R.string.status_ready)
    }

    private fun getPhoneNodeId(onNone: () -> Unit = {}, action: (String) -> Unit) {
        PhoneNode.get(appContext) { nodeId ->
            if (nodeId != null) action(nodeId) else {
                _statusText.value = str(R.string.phone_not_found)
                onNone()
            }
        }
    }

    /** Sends [path] to the phone; a failed send drops the cached node id and calls [onFailed]. */
    private fun sendToPhone(path: String, data: ByteArray?, onFailed: () -> Unit = {}) {
        getPhoneNodeId(onFailed) { phoneId ->
            Wearable.getMessageClient(appContext).sendMessage(phoneId, path, data)
                .addOnFailureListener {
                    Log.w("WearViewModel", "Send $path failed", it)
                    PhoneNode.invalidate()
                    onFailed()
                }
        }
    }

    private fun loadSessionHistory(sessionId: String) {
        sendToPhone(WearPaths.GET_SESSION_DETAIL, WatchConversationRules.ref(sessionId))
    }

    /** Ask the phone for the conversation list (side menu → Conversations). */
    fun loadConversations() {
        if (!initialized) return
        _conversations.value = _conversations.value.loading()
        PhoneNode.get(appContext) { nodeId ->
            if (nodeId == null) {
                _conversations.value = _conversations.value.failed(str(R.string.phone_not_found))
                return@get
            }
            Wearable.getMessageClient(appContext).sendMessage(nodeId, WearPaths.GET_CONVERSATIONS, null)
                .addOnFailureListener {
                    PhoneNode.invalidate()
                    _conversations.value = _conversations.value.failed(str(R.string.phone_not_reachable))
                }
        }
    }

    /**
     * Open [id] from the list: its latest messages and what it waits for come
     * from the phone; what is said or answered next goes to it. The shared
     * thread is [showThread].
     */
    fun openConversation(id: String, title: String) {
        if (WatchConversationRules.isThread(id)) {
            showThread()
            return
        }
        speaker?.stop()
        lastTurnWasSpoken = false
        resetConversationState()
        talk = null
        conversation = id
        _conversationTitle.value = title.ifBlank { null }
        _currentSessionId.value = id
        markActivity()
        _statusText.value = str(R.string.status_loading_chat)
        loadSessionHistory(id)
    }

    /** Show the latest turns of the shared thread (from the phone, any device). */
    fun showThread() {
        speaker?.stop()
        lastTurnWasSpoken = false
        toThread()
        markActivity()
        _pendingApproval.value = null
        _statusText.value = str(R.string.status_loading_chat)
        loadSessionHistory(THREAD_ID)
    }

    /** A clean screen; the thread itself goes on (the server separates conversations by time). */
    fun startNewChat() {
        speaker?.stop()
        lastTurnWasSpoken = false
        toThread()
        resetConversationState()
        _lastAssistantResponse.value = str(R.string.tap_mic_to_speak)
        _statusText.value = str(R.string.status_ready)
    }

    /**
     * Start listening with a clean screen. Nothing is created on the phone or
     * the server: every turn goes to the shared thread.
     *
     * @param handsFree the turn was started by opening the app or the assist
     *   button rather than a tap on the mic: it ends by itself (see
     *   [startVoiceRecording]).
     */
    fun startNewSessionAndListen(handsFree: Boolean = true) {
        if (_isRecording.value) return // already listening (button pressed twice)
        // Mic first: every millisecond before the recorder runs loses words.
        toThread()
        if (awaitingReply) {
            _pendingApproval.value = null
            _pendingSelection.value = null
            _pendingExtension.value = null
        } else {
            resetConversationState()
        }
        startVoiceRecording(handsFree)
    }

    /**
     * Say something about [about] (a card, something Dana suggests): its title on a clean screen, and the microphone at once
     * ([listen]). The phone makes the chat that knows what it is about; what is said after that goes there too.
     */
    fun talkAbout(about: WatchTalk, listen: Boolean) {
        if (!initialized) return
        if (_isRecording.value) cancelVoiceRecording(str(R.string.status_ready))
        speaker?.stop()
        lastTurnWasSpoken = false
        toThread()
        resetConversationState()
        talk = about
        _conversationTitle.value = about.title.ifBlank { null }
        _statusText.value = str(R.string.tap_mic_to_talk)
        if (listen) startVoiceRecording(handsFree = true)
    }

    private fun resetConversationState() {
        awaitingReply = false
        _pendingApproval.value = null
        _pendingSelection.value = null
        _pendingExtension.value = null
        _lastAssistantResponse.value = str(R.string.say_something)
        _chatMessages.value = emptyList()
    }

    /** One push-to-talk utterance: mic capture → buffered chunks → phone. */
    private class VoiceTurn(val sessionId: String, val handsFree: Boolean, val talk: WatchTalk?) {
        /** PCM batches waiting for the phone; filled from the first mic frame. */
        val chunks = Channel<ByteArray>(Channel.UNLIMITED)
        @Volatile var stopRequested = false
        @Volatile var heardSpeech = false
        /** [WearPaths.VOICE_STOP] (send what was said) or [WearPaths.VOICE_CANCEL]. */
        @Volatile var endPath: String? = null
    }

    private var voiceTurn: VoiceTurn? = null

    /**
     * Starts the mic at once and streams to the phone as soon as its node id
     * is known; audio captured before that (node lookup, phone wake-up) is
     * buffered, not lost. Capture runs on its own urgent-audio thread, so the
     * main thread only flips state.
     *
     * @param handsFree the turn ends by itself: cancelled without sending if
     *   nothing loud enough is heard within [NO_SPEECH_TIMEOUT_MS] (opening
     *   the app just to read doesn't leave the mic streaming), and sent after
     *   [END_SILENCE_MS] of quiet following speech. A tap on the mic starts a
     *   turn that runs until the user taps Stop.
     */
    @SuppressLint("MissingPermission")
    fun startVoiceRecording(handsFree: Boolean = false) {
        if (_isRecording.value) return
        speaker?.stop()
        if (!handsFree) WearPerf.start("mic tap")
        _isRecording.value = true
        markActivity()
        _statusText.value = str(R.string.status_listening)

        val turn = VoiceTurn(sessionId, handsFree, talk)
        voiceTurn = turn
        Thread({ captureAudio(turn) }, "dana-mic").start()
        tick() // feedback at the press, while the mic opens
        viewModelScope.launch(Dispatchers.IO) { streamToPhone(turn) }
    }

    @SuppressLint("MissingPermission")
    private fun captureAudio(turn: VoiceTurn) {
        android.os.Process.setThreadPriority(android.os.Process.THREAD_PRIORITY_URGENT_AUDIO)
        var recorder: AudioRecord? = null
        try {
            val minBuffer = AudioRecord.getMinBufferSize(SAMPLE_RATE, AudioFormat.CHANNEL_IN_MONO, AudioFormat.ENCODING_PCM_16BIT)
            // Room for ~0.5 s so a busy moment can't overrun the recorder.
            recorder = AudioRecord(
                MediaRecorder.AudioSource.MIC,
                SAMPLE_RATE,
                AudioFormat.CHANNEL_IN_MONO,
                AudioFormat.ENCODING_PCM_16BIT,
                maxOf(minBuffer, SAMPLE_RATE)
            )
            check(recorder.state == AudioRecord.STATE_INITIALIZED) { "AudioRecord not initialized" }
            recorder.startRecording()
            WearPerf.mark("mic opened")

            val frame = ByteArray(FRAME_BYTES)
            var batch = java.io.ByteArrayOutputStream(BATCH_BYTES)
            val startedAt = SystemClock.uptimeMillis()
            var loudRun = 0
            var quietMs = 0L
            var first = true
            var firstFrameAt = 0L
            val levels = ArrayList<Int>(512)

            while (!turn.stopRequested) {
                val read = recorder.read(frame, 0, frame.size)
                if (read <= 0) {
                    if (read < 0) throw IllegalStateException("AudioRecord.read = $read")
                    continue
                }
                if (first) {
                    first = false
                    firstFrameAt = SystemClock.uptimeMillis()
                    WearPerf.mark("first audio frame")
                }
                batch.write(frame, 0, read)
                if (batch.size() >= BATCH_BYTES) {
                    turn.chunks.trySend(batch.toByteArray())
                    batch = java.io.ByteArrayOutputStream(BATCH_BYTES)
                }

                if (!turn.handsFree) continue
                val rms = pcmRms(frame, read)
                if (levels.size < 4000) levels += rms.toInt()
                // The haptic tick and the recorder's start-up transient
                // aren't speech.
                if (SystemClock.uptimeMillis() - firstFrameAt < SPEECH_GATE_MS) continue
                val loud = rms > SPEECH_RMS
                if (loud) {
                    loudRun++
                    quietMs = 0
                    if (!turn.heardSpeech && loudRun >= SPEECH_MIN_LOUD_FRAMES) {
                        turn.heardSpeech = true
                        WearPerf.mark("speech heard")
                    }
                } else {
                    loudRun = 0
                    if (turn.heardSpeech) quietMs += read * 1000L / (SAMPLE_RATE * 2)
                }
                val heardSpeech = turn.heardSpeech
                val elapsed = SystemClock.uptimeMillis() - startedAt
                when {
                    !heardSpeech && elapsed > NO_SPEECH_TIMEOUT_MS -> {
                        viewModelScope.launch { cancelVoiceRecording(str(R.string.heard_nothing)) }
                        break
                    }
                    heardSpeech && quietMs >= END_SILENCE_MS -> {
                        WearPerf.mark("end of speech")
                        viewModelScope.launch { stopVoiceRecording() }
                        break
                    }
                    elapsed > AUTO_LISTEN_MAX_MS -> {
                        viewModelScope.launch { stopVoiceRecording() }
                        break
                    }
                }
            }
            if (batch.size() > 0) turn.chunks.trySend(batch.toByteArray())
            if (levels.isNotEmpty()) {
                val sorted = levels.sorted()
                fun pct(p: Int) = sorted[(sorted.size - 1) * p / 100]
                WearPerf.note("voice turn levels: p10=${pct(10)} p50=${pct(50)} p90=${pct(90)} max=${sorted.last()} threshold=${SPEECH_RMS.toInt()} speech=${turn.heardSpeech} frames=${sorted.size} first=${levels.take(50).joinToString(",")}")
            }
        } catch (e: Exception) {
            Log.e("WearViewModel", "Voice recording error", e)
            turn.endPath = WearPaths.VOICE_CANCEL
            viewModelScope.launch {
                if (voiceTurn === turn) {
                    _statusText.value = str(R.string.status_mic_error)
                    _isRecording.value = false
                }
            }
        } finally {
            try {
                recorder?.stop()
            } catch (e: Exception) {
                android.util.Log.w("WearViewModel", "Recorder stop failed (nothing recorded?)", e)
            }
            recorder?.release()
            turn.chunks.close()
        }
    }

    /** Sends the turn's audio to the phone, in order, then how it ended. */
    private suspend fun streamToPhone(turn: VoiceTurn) {
        val client = Wearable.getMessageClient(appContext)
        val phoneId = PhoneNode.await(appContext)
        if (phoneId == null) {
            withContext(Dispatchers.Main) {
                if (voiceTurn === turn && _isRecording.value) cancelVoiceRecording(str(R.string.phone_not_found))
            }
            return
        }
        WearPerf.mark("phone node")
        try {
            client.sendMessage(phoneId, WearPaths.VOICE_START, WatchConversationRules.ref(turn.sessionId, turn.talk)).addOnFailureListener { PhoneNode.invalidate() }
            var sentAny = false
            for (chunk in turn.chunks) {
                if (turn.endPath == WearPaths.VOICE_CANCEL) continue // drain without sending
                client.sendMessage(phoneId, WearPaths.VOICE_CHUNK, chunk)
                if (!sentAny) {
                    sentAny = true
                    WearPerf.mark("first audio sent")
                }
            }
            client.sendMessage(phoneId, turn.endPath ?: WearPaths.VOICE_CANCEL, WatchConversationRules.ref(turn.sessionId))
        } catch (e: Exception) {
            Log.e("WearViewModel", "Streaming voice to phone failed", e)
        }
    }

    /** A short haptic tick when listening starts. */
    private fun tick() {
        try {
            appContext.getSystemService(android.os.Vibrator::class.java)
                ?.vibrate(android.os.VibrationEffect.createPredefined(android.os.VibrationEffect.EFFECT_TICK))
        } catch (e: Exception) {
            android.util.Log.w("WearViewModel", "No haptic tick", e)
        }
    }

    /**
     * The app left the screen. A recording app in the background only gets
     * silence, and an old turn left running kept the next open from
     * listening at all (it counted as "mid-conversation"): send what was
     * said, or drop a turn that heard nothing.
     */
    fun onAppHidden() {
        speaker?.stop()
        val turn = voiceTurn ?: return
        if (!_isRecording.value) return
        if (turn.heardSpeech || !turn.handsFree) stopVoiceRecording()
        else cancelVoiceRecording(str(R.string.tap_mic_to_talk))
    }

    /** Stop listening without sending anything to the assistant. */
    private fun cancelVoiceRecording(status: String) {
        if (!_isRecording.value) return
        _isRecording.value = false
        voiceTurn?.let {
            it.endPath = WearPaths.VOICE_CANCEL
            it.stopRequested = true
        }
        _chatMessages.value = HeardWords.drop(_chatMessages.value)
        _statusText.value = status
    }

    fun stopVoiceRecording() {
        if (!_isRecording.value) return
        WearPerf.mark("stop")
        _isRecording.value = false
        awaitingReply = true
        lastTurnWasSpoken = true
        if (prefs.speakReplies && !ReplySpeaker.silenced(appContext)) speaker?.prepare()
        markActivity()
        voiceTurn?.let {
            it.endPath = WearPaths.VOICE_STOP
            it.stopRequested = true
        }
        _statusText.value = str(R.string.status_processing_voice)
        armReplyWatchdog()
    }

    private var replyWatchdog: kotlinx.coroutines.Job? = null

    /**
     * Nothing at all from the phone for [REPLY_SILENCE_MS] after a turn was
     * sent (the phone asleep, out of reach, or the turn lost on the way): say
     * so and ask for the conversation, which shows Dana's answer if she gave
     * one. The first frame back for the turn cancels it.
     */
    private fun armReplyWatchdog() {
        replyWatchdog?.cancel()
        replyWatchdog = viewModelScope.launch {
            delay(REPLY_SILENCE_MS)
            if (!awaitingReply) return@launch
            _statusText.value = str(R.string.status_no_answer_yet)
            // A chat the phone never told of has nothing to load (and the shared thread isn't it).
            if (talk == null) loadSessionHistory(sessionId)
        }
    }

    fun sendTextMessage(text: String, spoken: Boolean = false) {
        if (text.isBlank()) return
        speaker?.stop()
        _statusText.value = str(R.string.status_thinking)
        awaitingReply = true
        lastTurnWasSpoken = spoken
        if (spoken && prefs.speakReplies && !ReplySpeaker.silenced(appContext)) speaker?.prepare()
        markActivity()

        val userMsg = WearChatMessage(UUID.randomUUID().toString(), text, true)
        _chatMessages.value = _chatMessages.value + userMsg

        armReplyWatchdog()
        sendToPhone(
            WearPaths.SEND_MESSAGE,
            WearSendMessage(sessionId, text, if (spoken) "spoken" else "typed", WatchConversationRules.wire(sessionId)).encode().toByteArray()
        )
    }

    fun approveAction(approved: Boolean) {
        // A connected app's request (or cut words) is approved only on its card on the phone: never send that yes.
        if (approved && _pendingApproval.value?.phoneOnly == true) return
        ApprovalAlert.answeredInChat(appContext, sessionId)
        _statusText.value = if (approved) str(R.string.status_executing) else str(R.string.status_denying)
        val card = _pendingApproval.value
        _pendingApproval.value = null
        awaitingReply = true
        markActivity()

        sendAction(answerTo(card?.toolCallId, sessionId, if (approved) "approve" else "deny"), _pendingApproval, card)
    }

    override fun onMessageReceived(messageEvent: MessageEvent) =
        onMessage(messageEvent.path, String(messageEvent.data))

    private fun onMessage(path: String, jsonString: String) {
        viewModelScope.launch {
            try {
                when (path) {
                    WearPaths.response(WearPaths.GET_SESSION_DETAIL) -> {
                        val detail = reply(jsonString) ?: return@launch
                        // A conversation left meanwhile: not this screen's.
                        if (!WatchConversationRules.belongs(detail.sessionId, sessionId)) return@launch
                        showReply(detail)
                        _statusText.value = str(R.string.status_ready)
                    }
                    WearPaths.response(WearPaths.GET_CONVERSATIONS) -> {
                        val list = WearConversationList.decode(jsonString) ?: WearConversationList(error = str(R.string.failed))
                        _conversations.value = _conversations.value.answered(list)
                        // The open conversation's title, when it changed or was missing.
                        if (!WatchConversationRules.isThread(sessionId)) {
                            _conversations.value.titleOf(sessionId)?.let { _conversationTitle.value = it }
                        }
                    }
                    WearPaths.response(WearPaths.CREATE_SESSION) -> {
                        // Arrives while listening has often already started;
                        // don't wipe a transcript or the "Listening" status.
                        if (!_isRecording.value && !awaitingReply) {
                            _lastAssistantResponse.value = str(R.string.new_conversation_ready)
                            _statusText.value = str(R.string.status_ready)
                        }
                    }
                    WearPaths.response(WearPaths.SEND_MESSAGE), WearPaths.response(WearPaths.APPROVE_ACTION), WearPaths.RESPONSE_VOICE_STREAM -> {
                        val json = reply(jsonString) ?: return@launch
                        if (json.error != null) {
                            when {
                                // The phone lost the turn while the mic still runs: stop talking into nothing.
                                _isRecording.value -> cancelVoiceRecording(json.error.orEmpty())
                                // An error after the answer arrived (an old phone build's dropped socket): the turn is done.
                                !awaitingReply -> Log.w("WearViewModel", "Late error after the reply: ${json.error}")
                                else -> {
                                    awaitingReply = false
                                    replyWatchdog?.cancel()
                                    _statusText.value = json.error.orEmpty()
                                }
                            }
                            return@launch
                        }
                        // The chat about a card is there: this turn, its approvals and what is said next are in it.
                        json.talk?.let {
                            if (it == talk) {
                                talk = null
                                conversation = json.sessionId ?: THREAD_ID
                                _currentSessionId.value = conversation
                            }
                            return@launch
                        }
                        // The words so far, only while the user talks: a late one never touches the message.
                        json.heard?.let {
                            if (_isRecording.value) {
                                WearPerf.mark("first words shown")
                                _chatMessages.value = HeardWords.show(_chatMessages.value, it)
                            }
                            return@launch
                        }
                        // Something came back for the turn: the phone has it (and follows the run to its end).
                        replyWatchdog?.cancel()
                        // Live frames from the phone bridge: the transcript as
                        // soon as the server has it, then the reply as it streams.
                        json.partialResponse?.let {
                            if (awaitingReply) showPartialReply(it)
                            return@launch
                        }
                        showReply(json)
                        // A bare transcription frame can precede the answer.
                        val isFinal = json.status != null || json.response != null || json.messages != null
                        if (!isFinal && !json.transcription.isNullOrEmpty()) {
                            _statusText.value = str(R.string.status_thinking)
                        }
                        if (isFinal) {
                            val replyText = json.response.orEmpty()
                            if (replyText.isNotEmpty()) {
                                WearPerf.mark("reply text shown")
                                val spoken = lastTurnWasSpoken
                                if (SpeakRule.shouldSpeak(prefs.speakReplies, spoken, ReplySpeaker.silenced(appContext), replyText)) {
                                    speaker?.speak(replyText)
                                }
                            }
                            lastTurnWasSpoken = false
                            awaitingReply = false
                            replyWatchdog?.cancel()
                            markActivity()
                            _statusText.value = str(R.string.status_ready)
                        }
                    }
                    WearPaths.RESPONSE_ERROR -> {
                        awaitingReply = false
                        replyWatchdog?.cancel()
                        val error = WearReply.decode(jsonString)?.error ?: str(R.string.failed)
                        _statusText.value = error
                    }
                }
            } catch (e: Exception) {
                Log.e("WearViewModel", "Error parsing response for path: $path", e)
            }
        }
    }

    /** The frame in [text]; null (logged) when it doesn't read. */
    private fun reply(text: String): WearReply? =
        WearReply.decode(text) ?: null.also { Log.e("WearViewModel", "Unreadable reply") }

    private fun showReply(reply: WearReply) {
        val thread = reply.messages.orEmpty().mapNotNull { m ->
            val id = m.id ?: UUID.randomUUID().toString()
            val toolCall = m.toolCall
            when {
                toolCall != null -> toolCard(id, toolCall)
                m.message.isNotEmpty() -> WearChatMessage(id = id, text = m.message, isUser = m.isUser)
                else -> null
            }
        }
        if (thread.isNotEmpty()) _chatMessages.value = thread

        // The live transcription (voice)
        val transcription = reply.transcription.orEmpty()
        if (transcription.isNotEmpty() || reply.status != null) _chatMessages.value = HeardWords.drop(_chatMessages.value)
        if (transcription.isNotEmpty()) {
            val currentList = _chatMessages.value
            // Only add if user's last message is not already matching this transcription
            WearPerf.mark("transcript shown")
            if (currentList.none { it.isUser && it.text == transcription }) {
                _chatMessages.value = currentList + WearChatMessage(
                    id = UUID.randomUUID().toString(),
                    text = transcription,
                    isUser = true
                )
            }
        }

        // The assistant's reply
        val respText = reply.response.orEmpty()
        if (respText.isNotEmpty()) {
            _lastAssistantResponse.value = respText
            val currentList = _chatMessages.value.filter { it.id != STREAMING_ID }
            if (currentList.isEmpty() || currentList.last().text != respText) {
                _chatMessages.value = currentList + WearChatMessage(
                    id = UUID.randomUUID().toString(),
                    text = respText,
                    isUser = false
                )
            }
        }

        // The tools the run used
        val toolCalls = reply.toolCalls.orEmpty()
        if (toolCalls.isNotEmpty()) {
            _chatMessages.value = _chatMessages.value + toolCalls.map { toolCard(UUID.randomUUID().toString(), it) }
        }

        // The phone bridge forwards prompts the run is blocked on; tool cards carry no approval.
        _pendingApproval.value = reply.pendingApproval?.let {
            WearToolApproval(it.toolName ?: str(R.string.action), it.title, it.bodyLabel, it.body, it.yes, it.no, it.cut, it.asker, it.toolCallId)
        }
        reply.selection?.let { sel ->
            _pendingSelection.value = WearSelectionRequest(
                prompt = sel.prompt ?: str(R.string.choose_an_option),
                options = sel.options.map { WearSelectionOption(label = it.label, value = it.value) },
                multiple = sel.multiple,
                asker = sel.asker,
                toolCallId = sel.toolCallId
            )
        } ?: run {
            if (reply.status != null) _pendingSelection.value = null
        }

        reply.extension?.let { ext ->
            _pendingExtension.value = WearPendingExtension(ext.summary, ext.toolCallId)
        } ?: run {
            if (reply.status != null) _pendingExtension.value = null
        }
    }

    /** A step line: the phone's words for it ("Checked the calendar", "Couldn't send …"), else the tool's name. */
    private fun toolCard(id: String, call: WearToolCall): WearChatMessage {
        val name = call.toolName ?: str(R.string.tool)
        return WearChatMessage(
            id = id, text = call.label.ifBlank { name }, isUser = false, isToolCall = true, toolName = name, toolArgs = name,
            failed = call.failed, error = call.error,
        )
    }

    /**
     * Send the answer to [card], which already left [pending]. When it does not
     * get to the phone the card comes back to be answered again; it is never
     * sent again by itself (an approval that did arrive must not run twice).
     */
    private fun <T> sendAction(action: WearRunAction, pending: MutableStateFlow<T?>, card: T?) {
        armReplyWatchdog()
        sendToPhone(WearPaths.APPROVE_ACTION, action.encode().toByteArray()) {
            if (action.sessionId != sessionId) return@sendToPhone
            pending.value = unsentCard(pending.value, card)
            awaitingReply = false
            replyWatchdog?.cancel()
            _statusText.value = str(R.string.phone_not_reachable)
        }
    }

    /**
     * Grant more iterations to a run that hit the step limit. Routed through
     * the phone bridge like every other assistant action.
     */
    fun extendIterations() {
        val card = _pendingExtension.value
        _pendingExtension.value = null
        awaitingReply = true
        markActivity()
        _statusText.value = str(R.string.status_continuing)

        sendAction(answerTo(card?.toolCallId, sessionId, "extend_iterations"), _pendingExtension, card)
    }

    /** Stop an over-budget run and settle the session. */
    fun declineIterations() {
        val card = _pendingExtension.value
        _pendingExtension.value = null
        awaitingReply = true
        markActivity()
        _statusText.value = str(R.string.status_wrapping_up)

        sendAction(answerTo(card?.toolCallId, sessionId, "decline_iterations"), _pendingExtension, card)
    }

    /** A pick ([indices]); an empty one cancels, which works for any pick. A connected app's is picked only on the phone. */
    fun submitSelection(indices: List<Int>) {
        val request = _pendingSelection.value ?: return
        if (request.phoneOnly && indices.isNotEmpty()) return
        _pendingSelection.value = null
        _statusText.value = str(R.string.status_submitting)
        awaitingReply = true
        markActivity()

        sendAction(answerTo(request.toolCallId, sessionId, "select", indices), _pendingSelection, request)
    }

    /** Grows (or starts) the reply bubble while the answer streams in. */
    private fun showPartialReply(text: String) {
        if (text.isBlank()) return
        WearPerf.mark("first reply text shown")
        val list = _chatMessages.value
        val bubble = WearChatMessage(STREAMING_ID, text, isUser = false, isStreaming = true)
        _chatMessages.value = if (list.lastOrNull()?.id == STREAMING_ID) list.dropLast(1) + bubble
        else list.filter { it.id != STREAMING_ID } + bubble
    }

    override fun onCleared() {
        super.onCleared()
        speaker?.shutdown()
        speaker = null
        if (initialized) Wearable.getMessageClient(appContext).removeListener(this)
        DebugSamples.attachThread(null)
    }

    private fun pcmRms(buffer: ByteArray, length: Int): Double {
        var sum = 0.0
        var count = 0
        var i = 0
        while (i + 1 < length) {
            val sample = ((buffer[i + 1].toInt() shl 8) or (buffer[i].toInt() and 0xFF)).toShort().toDouble()
            sum += sample * sample
            count++
            i += 2
        }
        return if (count == 0) 0.0 else kotlin.math.sqrt(sum / count)
    }

    private companion object {
        /** Same idle window the phone's voice session uses. */
        const val CONVERSATION_IDLE_MS = 2 * 60_000L
        const val REPLY_STALE_MS = 3 * 60_000L
        /** No frame at all from the phone this long after a turn was sent: tell the user, show the conversation. */
        const val REPLY_SILENCE_MS = 40_000L
        /** Hands-free listening gives up if nothing is said this long after opening. */
        const val NO_SPEECH_TIMEOUT_MS = 8_000L
        /** Hands-free listening sends what it has after this long. */
        const val AUTO_LISTEN_MAX_MS = 90_000L
        /** Hands-free listening sends once it has been quiet this long after speech. */
        const val END_SILENCE_MS = 1_500L
        /** 16-bit PCM RMS clearly above a quiet room; speech near the watch is far louder. */
        const val SPEECH_RMS = 700.0
        /** 100 ms of loud frames in a row counts as speech. */
        const val SPEECH_MIN_LOUD_FRAMES = 5
        /**
         * Frames this soon after the mic opens never count as speech: on the
         * OnePlus Watch 2 every turn starts with a burst (RMS 1200–3200,
         * ~340–640 ms after the first frame, whether or not the haptic tick
         * fires then), which alone used to count as speech.
         */
        const val SPEECH_GATE_MS = 800L
        const val SAMPLE_RATE = 16_000
        /** 20 ms mic frames for level tracking. */
        const val FRAME_BYTES = SAMPLE_RATE * 2 / 50
        /** 100 ms per Data Layer message (was one per ~40 ms read). */
        const val BATCH_BYTES = SAMPLE_RATE * 2 / 10
        const val STREAMING_ID = "streaming-reply"
        /** Dana's shared thread (server `session_id: "main"`). */
        const val THREAD_ID = "main"
    }
}
