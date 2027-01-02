package io.github.ronganam.dana.ui.viewmodels

import android.content.Context
import android.util.Log
import io.github.ronganam.dana.R
import io.github.ronganam.dana.data.network.Reachability
import io.github.ronganam.dana.data.network.RunEvent
import io.github.ronganam.dana.data.network.ServerStatusMonitor
import io.github.ronganam.dana.data.screen.OutgoingScreen
import io.github.ronganam.dana.data.screen.ScreenAttachments
import io.github.ronganam.dana.data.voice.DeviceSpeech
import io.github.ronganam.dana.ui.screens.chat.HOLD_TO_TALK_MS
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.Job
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import okhttp3.Request
import java.io.IOException

/**
 * Push-to-talk. PCM from the mic ([MicCapture]) streams over the voice socket
 * ([VoiceSocket]); the server sends the words back while the user talks
 * (`transcription_partial`, shown live in the [transcript]), transcribes the
 * whole utterance once it ends and runs the turn, whose events come back on
 * the socket ([Host.onVoiceEvent]). With the phone's own recognizer instead
 * ([DeviceSpeech.isEnabled]: a server without live words, or the user's
 * choice) the utterance is sent as a normal text message ([Host.sendSpoken]).
 *
 * Listening checks [ServerStatusMonitor] first, so the user isn't left
 * talking into a dead connection while the VPN is off.
 */
internal class ChatVoice(
    private val appContext: Context,
    private val scope: CoroutineScope,
    private val texts: Texts,
    private val transcript: ChatTranscript,
    private val status: MutableStateFlow<String>,
    private val host: Host
) {
    /** What the voice turn needs from the conversation. */
    interface Host {
        /** Ends a realtime call if one is running (the mic is needed). */
        fun endRealtimeCall()
        /** The screen the sheet includes with the next message, if any. */
        fun screens(): ScreenAttachments?
        /** The shared thread is shown. */
        fun inThread(): Boolean
        /** `device` stamped on what this app says in the thread ("" outside it). */
        fun device(): String
        /** Send recognised [text] as a message, settling the live bubble [bubbleId]; false when the server is unreachable. */
        fun sendSpoken(text: String, bubbleId: String?): Boolean
        /** The voice socket's request for the session shown. */
        fun voiceRequest(): Request
        /** The utterance ended with speech: the run starts (streaming, "Transcribing…"); returns the `stop` frame to send. */
        fun startVoiceRun(screen: OutgoingScreen?): String
        /** The socket failed after the run started on the server: follow it over SSE; false when there is none. */
        fun followDroppedRun(): Boolean
        /** One frame of the run from the socket (no `no_speech`). */
        fun onVoiceEvent(event: RunEvent)
        /** The closing `state` frame was rendered: the run is over. */
        fun voiceRunEnded()
        /** The thread is busy with another run (409 on the socket). */
        fun voiceRefusedBusy()
        /** The turn went nowhere: no typing indicator, not streaming. */
        fun voiceIdle()
    }

    private val mic = MicCapture()
    private val socket = VoiceSocket(onEvent = ::handleEvent, onFailure = { t -> scope.launch { onSocketFailure(t) } })

    private val _isRecording = MutableStateFlow(false)
    val isRecording: StateFlow<Boolean> = _isRecording.asStateFlow()

    private var recordingJob: Job? = null
    private var gateJob: Job? = null
    private var verifyJob: Job? = null
    /** Words were heard in the current utterance (the phone's recognizer; the server path asks [mic] and [heard]). */
    private var hasSpoken = false

    /** Live on-device transcription for the current utterance, if that path is in use. */
    private var deviceSpeech: DeviceSpeech? = null
    /** The user bubble that shows words as they are recognised. */
    @Volatile private var liveBubbleId: String? = null
    private val _level = MutableStateFlow<Float?>(null)
    /**
     * How loud the mic is while listening, 0..1; null while the mic is not
     * hearing yet (the recognizer still starting) or not listening. The ask
     * fields' level bars follow it, so the user sees that Dana hears them.
     */
    val level: StateFlow<Float?> = _level.asStateFlow()
    private val _heard = MutableStateFlow("")
    /** The words recognised so far in the utterance being spoken: the ask fields show them while listening. */
    val heard: StateFlow<String> = _heard.asStateFlow()
    private var deviceStopJob: Job? = null

    /** When the server's words last changed ([now]), 0 before the first ones. */
    @Volatile private var wordsAt = 0L
    private var wordsJob: Job? = null
    private fun now(): Long = System.nanoTime() / 1_000_000
    /** Whatever plays on the phone pauses while the mic is open: it would be transcribed too. */
    private val quiet = QuietWhileListening(appContext)

    /** The utterance went to the server and its turn has not ended yet. */
    @Volatile private var turnSent = false

    /** The screen taken for the utterance on the voice socket, until its transcription arrives. */
    private var sentScreen: OutgoingScreen? = null

    /** The button is held: only letting go ends the utterance. */
    @Volatile private var held = false
    private var heldAt = 0L
    /** The user ended it; the mic stays open until [endAt], for the word still being said as they let go. */
    @Volatile private var ending = false
    @Volatile private var endAt = 0L
    private var endedHeld = false
    private var tailJob: Job? = null

    /** The talk button went down (before [start], or while listening) or up again (after [stop], when that ends it). */
    fun hold(on: Boolean) {
        if (on) heldAt = now()
        // Let go while the server was still being looked for: listening must not start after that.
        else if (held && gateJob?.isActive == true && now() - heldAt >= HOLD_TO_TALK_MS) stop()
        held = on
        deviceSpeech?.held = on
    }

    /** Listening, waiting to learn whether the server is back, or recognising on the phone. */
    val busy: Boolean get() = _isRecording.value || gateJob?.isActive == true || deviceSpeech != null

    /** The screen sent with the utterance whose transcription just arrived (once). */
    fun takeSentScreen(): OutgoingScreen? = sentScreen.also { sentScreen = null }

    /** The bubble that showed the words of the utterance whose transcription just arrived (once). */
    fun takeLiveBubble(): String? = liveBubbleId?.takeIf { transcript.contains(it) }.also { liveBubbleId = null }

    /**
     * Start listening. When the server is already known to be unreachable we
     * re-check first and only open the mic if it answers. When reachability is
     * unknown or stale we start right away and abort if a probe fails, so the
     * user isn't left talking to nothing.
     */
    fun start() {
        host.endRealtimeCall()
        if (busy) return

        val serverStatus = ServerStatusMonitor.status.value
        when (serverStatus.reachability) {
            Reachability.NOT_CONFIGURED -> {
                status.value = texts.get(R.string.voice_set_server_first)
                return
            }
            Reachability.OFFLINE -> {
                status.value = texts.get(R.string.voice_checking_server)
                gateJob = scope.launch {
                    if (ServerStatusMonitor.ensureReachable()) {
                        begin()
                    } else {
                        status.value = offlineText()
                    }
                }
                return
            }
            else -> {
                begin()
                val stale = System.currentTimeMillis() - serverStatus.lastCheckedAt > STATUS_FRESH_MS
                if (serverStatus.reachability != Reachability.ONLINE || stale) verifyWhileRecording()
            }
        }
    }

    private fun verifyWhileRecording() {
        val socketAtStart = socket.current()
        verifyJob?.cancel()
        verifyJob = scope.launch {
            if (!ServerStatusMonitor.ensureReachable() && socket.current() === socketAtStart && _isRecording.value) {
                abort(offlineText())
            }
        }
    }

    /** Why the server can't be reached, for the status line. */
    fun offlineText(): String =
        ServerStatusMonitor.status.value.detail ?: texts.get(R.string.voice_unreachable)

    private fun begin() {
        if (_isRecording.value) return
        if (DeviceSpeech.isEnabled(appContext) && DeviceSpeech.isAvailable(appContext)) {
            beginDeviceRecognition()
        } else {
            beginServerRecording()
        }
    }

    // --- On-device recognition, then a normal text message ---

    /** The user ended the utterance themselves (Stop, letting go): an empty result is no surprise then. */
    private var stoppedByUser = false

    private fun beginDeviceRecognition(retry: Boolean = false) {
        _isRecording.value = true
        status.value = texts.get(R.string.voice_listening)
        hasSpoken = false
        stoppedByUser = false
        liveBubbleId = null
        _heard.value = ""
        _level.value = null

        lateinit var speech: DeviceSpeech
        speech = DeviceSpeech(appContext, object : DeviceSpeech.Listener {
            override fun onReady() {
                if (deviceSpeech === speech) _level.value = 0f
            }

            override fun onLevel(level: Float) {
                if (deviceSpeech === speech) _level.value = level
            }

            override fun onPartial(text: String) {
                if (deviceSpeech !== speech) return
                hasSpoken = true
                liveBubbleId = transcript.showLive(liveBubbleId, text, host.device())
                _heard.value = text
            }

            override fun onFinal(text: String) {
                if (deviceSpeech !== speech) return
                finishDeviceRecognition(text, heardSound = speech.heardSound || hasSpoken)
            }

            override fun onError(code: Int, heardSomething: Boolean) {
                if (deviceSpeech !== speech) return
                // Only fall back while the user is still holding the turn open;
                // after they tapped stop, starting a new recording would surprise them.
                val stillListening = _isRecording.value
                deviceSpeech = null
                deviceStopJob?.cancel()
                removeLiveTranscript()
                if (stillListening && !heardSomething && !retry && code in DeviceSpeech.RETRY_ERRORS) {
                    // The last recognizer was still letting go of the mic: one fresh try.
                    Log.w(TAG, "Device speech busy (error $code); retrying")
                    deviceStopJob = scope.launch {
                        delay(RETRY_DELAY_MS)
                        if (_isRecording.value && deviceSpeech == null) {
                            _isRecording.value = false
                            beginDeviceRecognition(retry = true)
                        }
                    }
                    return
                }
                _isRecording.value = false
                _level.value = null
                if (!stillListening) {
                    status.value = ""
                } else if (!heardSomething && code in DeviceSpeech.FALLBACK_ERRORS) {
                    Log.w(TAG, "Device speech unavailable (error $code); using server transcription")
                    beginServerRecording()
                } else {
                    status.value = texts.get(R.string.voice_didnt_catch)
                }
            }
        })
        deviceSpeech = speech
        speech.held = held
        try {
            speech.start()
        } catch (e: Exception) {
            Log.e(TAG, "Could not start device speech; using server transcription", e)
            deviceSpeech = null
            _isRecording.value = false
            beginServerRecording()
        }
    }

    /** User tapped stop: end the utterance now and wait briefly for the final words. */
    private fun stopDeviceRecognition(speech: DeviceSpeech) {
        _isRecording.value = false
        _level.value = null
        stoppedByUser = true
        if (!hasSpoken) status.value = texts.get(R.string.voice_transcribing)
        deviceStopJob?.cancel()
        deviceStopJob = scope.launch {
            delay(TAIL_MS)
            if (deviceSpeech === speech) speech.stop()
            delay(DEVICE_FINAL_TIMEOUT_MS)
            // The final result never came; go with what was already on screen.
            if (deviceSpeech === speech) {
                speech.cancel()
                finishDeviceRecognition(speech.partialText)
            }
        }
    }

    private fun finishDeviceRecognition(text: String, heardSound: Boolean = true) {
        _heard.value = ""
        _level.value = null
        deviceSpeech = null
        deviceStopJob?.cancel()
        _isRecording.value = false
        val bubbleId = liveBubbleId
        liveBubbleId = null
        if (text.isBlank()) {
            removeLiveTranscript(bubbleId)
            // Listening ended by itself with nothing understood: say so, never just go quiet.
            status.value = when {
                stoppedByUser && !hasSpoken -> ""
                heardSound -> texts.get(R.string.voice_didnt_catch)
                else -> texts.get(R.string.voice_heard_nothing)
            }
            return
        }
        if (!host.sendSpoken(text, bubbleId)) {
            removeLiveTranscript(bubbleId)
            status.value = offlineText()
        }
    }

    private fun removeLiveTranscript(id: String? = liveBubbleId) {
        _heard.value = ""
        liveBubbleId = null
        if (id != null && transcript.contains(id)) transcript.remove(id)
    }

    private fun cancelDeviceRecognition() {
        deviceStopJob?.cancel()
        deviceSpeech?.cancel()
        deviceSpeech = null
        _level.value = null
        removeLiveTranscript()
    }

    // --- PCM over the voice socket, transcribed by the server ---

    private fun beginServerRecording() {
        if (_isRecording.value) return
        _isRecording.value = true
        status.value = texts.get(R.string.voice_listening)
        mic.reset()
        _level.value = null // until the mic really hears: the cue to talk
        ending = false
        _heard.value = ""
        liveBubbleId = null
        wordsAt = 0L
        turnSent = false
        // It keeps what is sent before it is connected: nothing waits for it.
        socket.open(host.voiceRequest())

        recordingJob = scope.launch(Dispatchers.IO) {
            try {
                val ended = mic.capture(keepGoing = { _isRecording.value && !(ending && now() >= endAt) }, held = { held || ending }, onChunk = socket::send,
                    onLevel = { if (_isRecording.value) _level.value = it }, talking = { wordsAt > 0 && now() - wordsAt < WORDS_FRESH_MS })
                // Every chunk is on its way by now: the stop comes after the last one.
                if (ended || ending) scope.launch { finishRecording() }
            } catch (e: CancellationException) {
                throw e
            } catch (e: Exception) {
                Log.e(TAG, "Voice recording failed", e)
                withContext(Dispatchers.Main) { abort(texts.get(R.string.voice_mic_error)) }
            }
        }
        // The mic opens meanwhile, on its own thread.
        quiet.begin()
        endWhenWordsStop()
    }

    /**
     * The words so far from the server. Only while listening: a late one never touches the message the
     * utterance became.
     */
    private fun onWords(text: String) {
        if (!_isRecording.value || text.isBlank() || text == _heard.value) return
        wordsAt = now()
        _heard.value = text
        liveBubbleId = transcript.showLive(liveBubbleId, text, host.device())
    }

    /** A noisy room never sounds quiet: with words understood and none new for a while, the sentence is over. */
    private fun endWhenWordsStop() {
        wordsJob?.cancel()
        wordsJob = scope.launch {
            while (_isRecording.value) {
                delay(WORDS_TICK_MS)
                if (wordsAt > 0 && _isRecording.value && !held && !ending && now() - wordsAt > WORDS_SILENCE_MS) {
                    stop(byUser = false)
                }
            }
        }
    }

    /** The voice socket failed, or the server closed it. */
    private fun onSocketFailure(t: Throwable) {
        // The turn was over already, or the user talks again on another socket.
        if (socket.isOpen || !(_isRecording.value || turnSent)) return
        // The run started on the server; keep following it over SSE. While the user
        // still talks there is none of this utterance: the last run is another's.
        if (turnSent && host.followDroppedRun()) {
            turnSent = false
            return
        }
        // An exception's own message is not for people: only the plain reasons.
        val reason = if (t is IOException) texts.reason(t) else texts.get(R.string.voice_connection_lost)
        abort(texts.get(R.string.voice_failed, reason))
    }

    /**
     * The user let go or tapped Stop ([byUser]), or the words stopped: send what was said. The user's own end
     * takes [TAIL_MS] more of the mic first: people let go on the last word.
     */
    fun stop(byUser: Boolean = true) {
        if (gateJob?.isActive == true) {
            // Still waiting to learn whether the server is back; give up.
            gateJob?.cancel()
            gateJob = null
            status.value = ""
            return
        }
        deviceSpeech?.let { speech ->
            verifyJob?.cancel()
            if (_isRecording.value) stopDeviceRecognition(speech)
            return
        }
        if (!_isRecording.value) return
        if (!byUser) return finishRecording()
        if (ending) return
        endedHeld = held
        endAt = now() + TAIL_MS
        ending = true
        tailJob = scope.launch {
            // The capture ends it; this is for a microphone that hangs.
            delay(TAIL_MS + TAIL_GRACE_MS)
            finishRecording()
        }
    }

    private fun finishRecording() {
        if (!_isRecording.compareAndSet(expect = true, update = false)) return
        val byUser = ending
        ending = false
        tailJob?.cancel()
        _level.value = null
        recordingJob?.cancel()
        verifyJob?.cancel()
        mic.release()
        quiet.end()
        val words = _heard.value
        _heard.value = ""

        // Held on purpose: any voice counts, also one short word said at once.
        val said = mic.heardSpeech || words.isNotBlank() || (byUser && endedHeld && mic.heardSound)
        if (!said) {
            Log.d(TAG, "No speech detected; cancelling voice stream.")
            status.value = if (byUser) "" else texts.get(R.string.voice_heard_nothing)
            transcript.removeThinking()
            closeSocket("No speech detected")
            return
        }

        // The screen goes with this utterance as `device_screen` (its text).
        // The socket carries no image (server contract), so the screenshot
        // stays on the phone on this path; the sent message says "text only".
        val outgoing = host.screens()?.take()?.let { OutgoingScreen(it.screen, null, it.label) }
        val frame = host.startVoiceRun(outgoing)
        sentScreen = outgoing
        turnSent = true
        socket.send(frame)
    }

    /**
     * The place the user was talking in was closed: what was said so far is dropped, never sent.
     * An utterance that already ended (its last words still being recognised) goes on.
     */
    fun cancel() {
        if (ending) finishRecording()
        else if (_isRecording.value || gateJob?.isActive == true) abort("", idle = false)
    }

    /** The utterance never became a message: its screen stays included. */
    private fun putBackScreen() {
        sentScreen?.let { host.screens()?.putBack(it) }
        sentScreen = null
    }

    /**
     * Tear down a voice turn that can't complete (server unreachable, socket
     * failure, mic error, switching sessions), whether still recording or
     * waiting for the reply. Unlike [stop] it never sends "stop".
     * [idle] false: an earlier run that still answers goes on.
     */
    fun abort(statusText: String, idle: Boolean = true) {
        putBackScreen()
        turnSent = false
        ending = false
        tailJob?.cancel()
        gateJob?.cancel()
        gateJob = null
        verifyJob?.cancel()
        verifyJob = null
        cancelDeviceRecognition()
        _isRecording.value = false
        _level.value = null
        recordingJob?.cancel()
        mic.release()
        quiet.end()
        socket.cancel()
        if (idle) host.voiceIdle()
        status.value = statusText
    }

    fun closeSocket(reason: String) = socket.close(reason)

    /**
     * One frame from the voice socket: the same events as the SSE stream
     * (`transcription`, the run's events, then a closing `state`), or
     * `no_speech` when nothing intelligible was said.
     */
    private fun handleEvent(event: RunEvent) {
        when (event.type) {
            "transcription_partial" -> onWords(event.text)
            "no_speech" -> {
                // Nothing was sent: the screen goes with the next try.
                turnSent = false
                putBackScreen()
                removeLiveTranscript()
                host.voiceIdle()
                status.value = texts.get(R.string.voice_didnt_catch)
                closeSocket("No speech")
            }
            "state" -> {
                turnSent = false
                removeLiveTranscript()  // still there only when the words never became a message
                host.onVoiceEvent(event)
                host.voiceRunEnded()
                closeSocket("Response received")
            }
            "error" -> if (event.code == "session_busy" && host.inThread()) {
                turnSent = false
                putBackScreen()
                removeLiveTranscript()
                host.voiceRefusedBusy()
            } else {
                removeLiveTranscript()
                host.onVoiceEvent(event)
            }
            else -> host.onVoiceEvent(event)
        }
    }

    /** Release the mic and the socket; the host is going away. */
    fun release() {
        gateJob?.cancel()
        verifyJob?.cancel()
        recordingJob?.cancel()
        cancelDeviceRecognition()
        _isRecording.value = false
        _level.value = null
        mic.release()
        quiet.end()
        socket.cancel()
    }

    companion object {
        private const val TAG = "ChatVoice"
        /** After the user taps stop, how long to wait for the recognizer's final words. */
        private const val DEVICE_FINAL_TIMEOUT_MS = 2_500L
        /** The mic stays open this long after the user ends the utterance. */
        private const val TAIL_MS = 400L
        private const val TAIL_GRACE_MS = 600L
        /** Before a second recognizer when the first was busy. */
        private const val RETRY_DELAY_MS = 150L
        /** A successful check this recent is trusted without re-probing. */
        private const val STATUS_FRESH_MS = 30_000L
        /** Words this recent mean the user is still talking (they arrive about half a second after they are said). */
        private const val WORDS_FRESH_MS = 1_000L
        /** No new words this long after the last ones: the utterance is over, however loud the room. */
        private const val WORDS_SILENCE_MS = 3_000L
        private const val WORDS_TICK_MS = 250L
    }
}
