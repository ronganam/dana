package io.github.ronganam.dana.car

import android.Manifest
import android.content.pm.PackageManager
import android.media.AudioAttributes
import android.media.AudioFocusRequest
import android.media.AudioManager
import android.os.Handler
import android.os.Looper
import android.util.Log
import androidx.car.app.CarContext
import androidx.car.app.media.CarAudioRecord
import androidx.car.app.versioning.CarAppApiLevels
import androidx.core.content.ContextCompat
import io.github.ronganam.dana.R
import io.github.ronganam.dana.data.network.ApiException
import io.github.ronganam.dana.data.network.CarApi
import io.github.ronganam.dana.data.network.ChatApi
import io.github.ronganam.dana.data.network.HttpClients
import io.github.ronganam.dana.data.network.RunAction
import io.github.ronganam.dana.data.network.RunEvent
import io.github.ronganam.dana.data.network.ServerConfig
import io.github.ronganam.dana.data.network.SessionBusyException
import io.github.ronganam.dana.data.voice.DeviceSpeech
import kotlinx.coroutines.CompletableDeferred
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.Job
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import okhttp3.Response
import okhttp3.WebSocket
import okhttp3.WebSocketListener
import okio.ByteString.Companion.toByteString
import java.util.concurrent.atomic.AtomicBoolean

/** What the Ask Dana car screen shows. */
sealed interface CarAskState {
    data class Listening(val partial: String = "") : CarAskState
    data class Thinking(val heard: String = "") : CarAskState
    data class Answer(val text: String) : CarAskState
    data class Approval(val question: String, val detail: String, val callId: String, val checkable: Boolean = true) : CarAskState
    data class Ignored(val heard: String, val seq: Int) : CarAskState
    data object NothingHeard : CarAskState
    data object Busy : CarAskState
    data class Error(val message: String) : CarAskState
    data object NeedsPermission : CarAskState
    data object NotPaired : CarAskState
}

/**
 * One voice turn with Dana in the car:
 * - On Car API 5+ hosts, records from the car's microphone ([CarAudioRecord]) and streams 16 kHz
 *   mono PCM over `/api/assistant/voice_stream?session_id=main&device=phone&surface=car` with
 *   [Endpointer] detecting silence.
 * - Where the host cannot lend the car mic (Car API < 5 or host error), falls back to the phone's
 *   [DeviceSpeech] (`SpeechRecognizer`) and posts the transcript with `input: "spoken"`,
 *   `surface: "car"`.
 * - Speaks Dana's answer (or approval question) through [CarSpeaker] (`USAGE_ASSISTANT`, transient
 *   audio focus).
 */
class CarAskEngine(
    private val carContext: CarContext,
    private val scope: CoroutineScope,
    private val speaker: CarSpeaker,
    private val onFallbackToPhoneMic: () -> Unit,
) {
    private val _state = MutableStateFlow<CarAskState>(CarAskState.Listening())
    val state: StateFlow<CarAskState> = _state

    private val main = Handler(Looper.getMainLooper())
    private val audio = carContext.getSystemService(AudioManager::class.java)
    private val recordFocus = AudioFocusRequest.Builder(AudioManager.AUDIOFOCUS_GAIN_TRANSIENT_EXCLUSIVE)
        .setAudioAttributes(
            AudioAttributes.Builder()
                .setUsage(AudioAttributes.USAGE_ASSISTANT)
                .setContentType(AudioAttributes.CONTENT_TYPE_SPEECH)
                .build()
        )
        .build()

    private var job: Job? = null
    private var activeSocket: WebSocket? = null
    private var deviceSpeech: DeviceSpeech? = null
    private var activeRecord: CarAudioRecord? = null
    private val stopRequested = AtomicBoolean(false)

    /** Start a new voice turn. */
    fun start() {
        cancelActive()
        speaker.stop()
        val cfg = ServerConfig.load(carContext)
        if (!cfg.isConfigured) {
            _state.value = CarAskState.NotPaired
            return
        }
        if (ContextCompat.checkSelfPermission(carContext, Manifest.permission.RECORD_AUDIO) != PackageManager.PERMISSION_GRANTED) {
            _state.value = CarAskState.NeedsPermission
            return
        }
        if (carContext.carAppApiLevel >= CarAppApiLevels.LEVEL_5) {
            startCarMic(cfg)
        } else {
            onFallbackToPhoneMic()
            startPhoneSpeech(cfg)
        }
    }

    /** User tapped Done while listening: end the utterance now. */
    fun stopListening() {
        stopRequested.set(true)
        runCatching { activeRecord?.stopRecording() }
        main.post { deviceSpeech?.stop() }
    }

    /** Approve or deny a pending call from this turn. */
    fun answerApproval(approve: Boolean, callId: String) {
        val cfg = ServerConfig.load(carContext)
        if (!cfg.isConfigured) { _state.value = CarAskState.NotPaired; return }
        cancelActive()
        speaker.stop()
        _state.value = CarAskState.Thinking()
        job = scope.launch {
            val acc = RunCollector()
            try {
                cfg.api().chat.act(RunAction(SESSION_ID, if (approve) "approve" else "deny", device = "phone", toolCallId = callId)) { ev ->
                    acc.onEvent(ev, null)
                }
                deliver(acc)
            } catch (e: SessionBusyException) {
                _state.value = CarAskState.Busy
            } catch (e: Exception) {
                fail(e)
            }
        }
    }

    /** Run a spoken message the speech check ignored. */
    fun runAnyway(seq: Int) {
        val cfg = ServerConfig.load(carContext)
        if (!cfg.isConfigured) { _state.value = CarAskState.NotPaired; return }
        cancelActive()
        speaker.stop()
        _state.value = CarAskState.Thinking()
        job = scope.launch {
            val acc = RunCollector()
            try {
                cfg.api().car.runAnyway(seq, SESSION_ID) { ev, ignoredSeq -> acc.onEvent(ev, ignoredSeq) }
                deliver(acc)
            } catch (e: SessionBusyException) {
                _state.value = CarAskState.Busy
            } catch (e: Exception) {
                fail(e)
            }
        }
    }

    /** Stop any active recording, stream and speech (call on Screen destroy). */
    fun stop() {
        cancelActive()
        speaker.stop()
    }

    private fun startCarMic(cfg: ServerConfig) {
        if (ContextCompat.checkSelfPermission(carContext, Manifest.permission.RECORD_AUDIO) != PackageManager.PERMISSION_GRANTED) {
            _state.value = CarAskState.NeedsPermission
            return
        }
        val record = try {
            CarAudioRecord.create(carContext)
        } catch (e: SecurityException) {
            Log.w(TAG, "No RECORD_AUDIO for CarAudioRecord", e)
            _state.value = CarAskState.NeedsPermission
            return
        } catch (e: Exception) {
            Log.w(TAG, "CarAudioRecord unavailable; falling back to phone mic", e)
            onFallbackToPhoneMic()
            startPhoneSpeech(cfg)
            return
        }
        activeRecord = record
        stopRequested.set(false)
        _state.value = CarAskState.Listening()

        job = scope.launch(Dispatchers.IO) {
            val acc = RunCollector()
            val streamDone = CompletableDeferred<Throwable?>()
            val req = CarApi.voiceRequest(cfg.url, cfg.token, SESSION_ID)
            val ws = HttpClients.webSocket.newWebSocket(req, object : WebSocketListener() {
                override fun onMessage(webSocket: WebSocket, text: String) {
                    val (ev, seq) = CarApi.parseCarEvent(text) ?: return
                    if (ev.type == "transcription" && ev.text.isNotBlank()) {
                        _state.value = CarAskState.Thinking(ev.text)
                    }
                    acc.onEvent(ev, seq)
                    if (ev.type == "state" || ev.type == "no_speech") {
                        streamDone.complete(null)
                    } else if (ev.type == "error" && ev.code == "no_transcription_model") {
                        streamDone.complete(null)
                    }
                }

                override fun onFailure(webSocket: WebSocket, t: Throwable, response: Response?) {
                    streamDone.complete(t)
                }

                override fun onClosed(webSocket: WebSocket, code: Int, reason: String) {
                    streamDone.complete(null)
                }
            })
            activeSocket = ws

            val sampleRate = CarAudioRecord.AUDIO_CONTENT_SAMPLING_RATE
            val endpointer = Endpointer(sampleRate = sampleRate)
            var sentBytes = 0
            var recordStarted = false
            try {
                audio.requestAudioFocus(recordFocus)
                record.startRecording()
                recordStarted = true
                val buf = ByteArray(CarAudioRecord.AUDIO_CONTENT_BUFFER_SIZE.coerceAtLeast(1024))
                while (!stopRequested.get()) {
                    val read = record.read(buf, 0, buf.size)
                    if (read <= 0) break
                    ws.send(buf.toByteString(0, read))
                    sentBytes += read
                    val st = endpointer.feed(buf, read)
                    if (st == Endpointer.State.DONE || st == Endpointer.State.NO_SPEECH) break
                }
            } catch (e: SecurityException) {
                Log.w(TAG, "No RECORD_AUDIO for CarAudioRecord", e)
                ws.cancel()
                _state.value = CarAskState.NeedsPermission
                return@launch
            } catch (e: Exception) {
                Log.w(TAG, "CarAudioRecord failed; falling back to phone mic", e)
                ws.cancel()
                if (!recordStarted) {
                    withContext(Dispatchers.Main) {
                        onFallbackToPhoneMic()
                        startPhoneSpeech(cfg)
                    }
                    return@launch
                }
            } finally {
                runCatching { record.stopRecording() }
                audio.abandonAudioFocusRequest(recordFocus)
                activeRecord = null
            }

            if (sentBytes == 0 || (!endpointer.heardSpeech && !stopRequested.get())) {
                runCatching { ws.close(1000, "no_speech") }
                activeSocket = null
                _state.value = CarAskState.NothingHeard
                return@launch
            }

            _state.value = CarAskState.Thinking()
            ws.send(ChatApi.voiceStop(SESSION_ID, sampleRate, null, null))
            val err = streamDone.await()
            runCatching { ws.close(1000, "done") }
            activeSocket = null
            if (err != null && !acc.hasOutcome) {
                fail(err)
            } else {
                deliver(acc)
            }
        }
    }

    private fun startPhoneSpeech(cfg: ServerConfig) {
        if (!DeviceSpeech.isAvailable(carContext)) {
            _state.value = CarAskState.Error(carContext.getString(R.string.car_failed, "no speech recognizer"))
            return
        }
        _state.value = CarAskState.Listening()
        main.post {
            val speech = DeviceSpeech(carContext, object : DeviceSpeech.Listener {
                override fun onPartial(text: String) {
                    _state.value = CarAskState.Listening(text)
                }

                override fun onFinal(text: String) {
                    deviceSpeech = null
                    val spoken = text.trim()
                    if (spoken.isEmpty()) {
                        _state.value = CarAskState.NothingHeard
                        return
                    }
                    sendTranscript(cfg, spoken)
                }

                override fun onError(code: Int, heardSomething: Boolean) {
                    deviceSpeech = null
                    _state.value = CarAskState.NothingHeard
                }
            })
            deviceSpeech = speech
            try {
                speech.start()
            } catch (e: Exception) {
                Log.w(TAG, "DeviceSpeech failed to start", e)
                deviceSpeech = null
                _state.value = CarAskState.Error(carContext.getString(R.string.car_failed, e.message.orEmpty()))
            }
        }
    }

    private fun sendTranscript(cfg: ServerConfig, text: String) {
        _state.value = CarAskState.Thinking(text)
        job = scope.launch {
            val acc = RunCollector()
            acc.heard = text
            try {
                cfg.api().car.sendSpoken(text, SESSION_ID) { ev, seq -> acc.onEvent(ev, seq) }
                deliver(acc)
            } catch (e: SessionBusyException) {
                _state.value = CarAskState.Busy
            } catch (e: Exception) {
                fail(e)
            }
        }
    }

    private fun deliver(acc: RunCollector) {
        val next = acc.toState(carContext)
        _state.value = next
        when (next) {
            is CarAskState.Answer -> speaker.speak(next.text)
            is CarAskState.Approval -> speaker.speak("${next.question} ${next.detail}".trim())
            is CarAskState.Ignored -> speaker.speak(carContext.getString(R.string.car_not_meant))
            else -> {}
        }
    }

    private fun fail(e: Throwable) {
        Log.w(TAG, "Ask Dana failed", e)
        if (e is SessionBusyException || (e is ApiException && e.code == 409)) {
            _state.value = CarAskState.Busy
            return
        }
        val detail = e.message?.takeIf { it.isNotBlank() } ?: carContext.getString(R.string.conversation_offline)
        _state.value = CarAskState.Error(carContext.getString(R.string.car_failed, detail))
    }

    private fun cancelActive() {
        stopRequested.set(true)
        job?.cancel()
        job = null
        runCatching { activeRecord?.stopRecording() }
        activeRecord = null
        runCatching { activeSocket?.cancel() }
        activeSocket = null
        main.post {
            deviceSpeech?.cancel()
            deviceSpeech = null
        }
    }

    companion object {
        private const val TAG = "CarAskEngine"
        private const val SESSION_ID = "main"
    }
}

/** Collects run events from either the voice WebSocket or an SSE stream into one [CarAskState]. */
internal class RunCollector {
    var heard: String = ""
    private val streamed = StringBuilder()
    private var finalText: String = ""
    private var approvalQuestion: String = ""
    private var approvalDetail: String = ""
    private var approvalCallId: String = ""
    private var ignoredSeq: Int? = null
    private var noSpeech = false
    private var busy = false
    private var errorMsg: String = ""

    val hasOutcome: Boolean
        get() = noSpeech || busy || errorMsg.isNotEmpty() || approvalCallId.isNotEmpty() ||
            ignoredSeq != null || finalText.isNotEmpty() || streamed.isNotEmpty()

    fun onEvent(ev: RunEvent, ignoredMessageSeq: Int?) {
        when (ev.type) {
            "transcription" -> if (ev.text.isNotBlank()) heard = ev.text.trim()
            "text_delta" -> streamed.append(ev.delta)
            "final" -> if (ev.content.isNotBlank()) finalText = ev.content.trim()
            "approval_required" -> {
                approvalCallId = ev.id
                val card = ev.card
                approvalQuestion = card?.question?.takeIf { it.isNotBlank() } ?: "Go ahead?"
                approvalDetail = buildApprovalDetail(card?.title ?: ev.name, card?.facts.orEmpty(), card?.body)
            }
            "ignored" -> {
                if (ev.text.isNotBlank()) heard = ev.text.trim()
                if (ignoredMessageSeq != null) ignoredSeq = ignoredMessageSeq
            }
            "no_speech" -> noSpeech = true
            "error" -> {
                if (ev.code == "session_busy") busy = true
                else errorMsg = ev.message.ifBlank { ev.code.orEmpty() }
            }
            "state" -> {
                val p = ev.state?.pendingApproval
                if (p != null && approvalCallId.isEmpty()) {
                    approvalCallId = p.toolCallId
                    approvalQuestion = p.card?.question?.takeIf { it.isNotBlank() } ?: "Go ahead?"
                    approvalDetail = buildApprovalDetail(p.card?.title ?: p.toolName.orEmpty(), p.card?.facts.orEmpty(), p.card?.body)
                }
                val stateErr = ev.state?.error
                if (errorMsg.isEmpty() && !stateErr.isNullOrBlank()) {
                    errorMsg = stateErr
                }
            }
        }
    }

    fun toState(context: CarContext): CarAskState = when {
        busy -> CarAskState.Busy
        noSpeech -> CarAskState.NothingHeard
        approvalCallId.isNotEmpty() -> {
            val checkable = approvalDetail.length <= CarLive.MAX_COMMAND && !approvalDetail.trimEnd().endsWith("…")
            CarAskState.Approval(approvalQuestion, approvalDetail, approvalCallId, checkable)
        }
        ignoredSeq != null -> CarAskState.Ignored(heard, ignoredSeq!!)
        finalText.isNotBlank() -> CarAskState.Answer(CarSpeaker.spoken(finalText))
        streamed.isNotBlank() -> CarAskState.Answer(CarSpeaker.spoken(streamed.toString()))
        errorMsg.isNotBlank() -> CarAskState.Error(context.getString(R.string.car_failed, errorMsg))
        else -> CarAskState.NothingHeard
    }

    private fun buildApprovalDetail(title: String, facts: List<List<String>>, body: String? = null): String {
        val parts = facts.mapNotNull { pair ->
            val k = pair.getOrNull(0)?.trim().orEmpty()
            val v = pair.getOrNull(1)?.trim().orEmpty()
            when {
                k.isNotEmpty() && v.isNotEmpty() -> "$k: $v"
                v.isNotEmpty() -> v
                k.isNotEmpty() -> k
                else -> null
            }
        }
        val cleanBody = body?.trim().orEmpty()
        return listOf(title.trim(), parts.joinToString(" · "), cleanBody).filter { it.isNotEmpty() }.joinToString(" — ")
    }
}
