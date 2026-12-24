package io.github.ronganam.dana.car

import android.Manifest
import android.annotation.SuppressLint
import android.content.Intent
import android.content.pm.PackageManager
import android.media.AudioAttributes
import android.media.AudioFocusRequest
import android.media.AudioManager
import android.os.Handler
import android.os.Looper
import android.util.Log
import androidx.car.app.CarContext
import androidx.car.app.media.CarAudioRecord
import androidx.core.content.ContextCompat
import androidx.core.net.toUri
import io.github.ronganam.dana.R
import io.github.ronganam.dana.data.chat.UndoAction
import io.github.ronganam.dana.data.connector.HeldCall
import io.github.ronganam.dana.data.connector.HeldCalls
import io.github.ronganam.dana.data.models.DraftAnswer
import io.github.ronganam.dana.data.models.Loop
import io.github.ronganam.dana.data.models.SelectionRequest
import io.github.ronganam.dana.data.network.AnswerRefusedException
import io.github.ronganam.dana.data.network.ApiException
import io.github.ronganam.dana.data.network.ApiService
import io.github.ronganam.dana.data.network.CarApi
import io.github.ronganam.dana.data.network.ChatApi
import io.github.ronganam.dana.data.network.HttpClients
import io.github.ronganam.dana.data.network.MessageOrigin
import io.github.ronganam.dana.data.network.PendingApprovalState
import io.github.ronganam.dana.data.network.RunAction
import io.github.ronganam.dana.data.network.RunEvent
import io.github.ronganam.dana.data.network.ServerConfig
import io.github.ronganam.dana.data.network.SessionBusyException
import io.github.ronganam.dana.data.network.Surface
import io.github.ronganam.dana.data.network.UndoOutcome
import io.github.ronganam.dana.data.voice.DeviceSpeech
import io.github.ronganam.dana.push.ConversationStore
import io.github.ronganam.dana.push.DanaConversation
import io.github.ronganam.dana.ui.viewmodels.ScreenRef
import io.github.ronganam.dana.wake.Chime
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.CoroutineStart
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.Job
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.async
import kotlinx.coroutines.cancel
import kotlinx.coroutines.cancelAndJoin
import kotlinx.coroutines.channels.Channel
import kotlinx.coroutines.channels.ReceiveChannel
import kotlinx.coroutines.coroutineScope
import kotlinx.coroutines.currentCoroutineContext
import kotlinx.coroutines.delay
import kotlinx.coroutines.ensureActive
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.isActive
import kotlinx.coroutines.job
import kotlinx.coroutines.launch
import kotlinx.coroutines.suspendCancellableCoroutine
import kotlinx.coroutines.withContext
import kotlinx.coroutines.withTimeoutOrNull
import okhttp3.Response
import okhttp3.WebSocket
import okhttp3.WebSocketListener
import okio.ByteString.Companion.toByteString
import java.io.ByteArrayOutputStream
import java.io.IOException
import java.net.ConnectException
import java.net.UnknownHostException
import java.time.ZoneId
import kotlin.coroutines.resume

/** What the talk screen shows ([CarTalkScreen]); everything in it is also said. */
sealed interface TalkState {
    /** [partial]: the words so far (the phone's own recognizer only). */
    data class Listening(val partial: String = "") : TalkState
    data class Thinking(val heard: String = "") : TalkState
    data class Answer(val text: String, val undos: List<UndoAction> = emptyList()) : TalkState
    /** The call [callId] of [session] waits for a yes or no; [held]: a connected app's, only refused here. */
    data class Approval(val words: CarApproval, val callId: String, val session: String, val held: HeldCall? = null) : TalkState
    data class Pick(val request: SelectionRequest, val callId: String, val session: String) : TalkState
    data class Person(val loop: Loop, val words: PersonWords) : TalkState
    /** About to go out: a moment to stop it. */
    data class Sending(val loop: Loop, val text: String) : TalkState
    /** Something short to know; [retry] when it can be tried again. */
    data class Note(val text: String, val retry: Retry? = null) : TalkState
    data object NeedsPermission : TalkState
    data object NotPaired : TalkState
}

/** What "Try again" does. */
sealed interface Retry {
    data object Listen : Retry
    /** The words were not taken as meant for Dana. */
    data class Anyway(val seq: Int) : Retry
    /** What was recorded, never delivered: nobody has to say it again. */
    class Resend(val audio: ByteArray, val ask: Ask) : Retry
    data class Say(val text: String) : Retry
    data class CatchUp(val text: String) : Retry
    data class Person(val loop: Loop) : Retry
    /** What [session] waits on, asked again. */
    data class Pending(val session: String) : Retry
}

/** How the user is being listened to: [auto] right after a question (no tap), [answering] an approval said just before, [loop] about someone. */
data class Ask(val auto: Boolean = false, val answering: String = "", val loop: Loop? = null)

/**
 * Talking with Dana in the car: one turn at a time, from a tap to the end of what she says
 * (docs/car.md, "Talking"). A turn listens (the car's microphone, else the phone's), follows the run,
 * says the answer sentence by sentence as it is written, and listens again when she asked something.
 * It holds the audio focus the whole way, so music pauses once and comes back once. Lives as long as
 * the car session; everything here runs on the main thread ([scope]).
 */
class CarTalk(private val carContext: CarContext) {
    private val scope = CoroutineScope(SupervisorJob() + Dispatchers.Main.immediate)
    private val _state = MutableStateFlow<TalkState>(TalkState.Thinking())
    val state: StateFlow<TalkState> = _state
    private val speaker by lazy { CarSpeaker(carContext) }
    private val focus = TurnFocus()

    /** The talk screen is in front: only then does the car listen by itself. */
    var visible = false
        set(value) {
            field = value
            if (value) return
            left = true
            // Switched to the map while listening: nobody is talking to Dana any more.
            if (_state.value is TalkState.Listening || record != null || phoneSpeech != null) interrupted()
        }

    /** The screen went away since the turn began: the microphone stays off. */
    private var left = false
    /** What the car listens about: it comes back when the listening is cut off. */
    private var asked: TalkState? = null
    /** The request of this turn is out: stopping the turn no longer stops what it does. */
    private var underway = false
    private var turn: Job? = null
    private var session = MAIN
    private var record: CarAudioRecord? = null
    private var phoneSpeech: DeviceSpeech? = null
    @Volatile private var doneTalking = false
    /** All of [TalkState.Person]'s words were heard, so its answer needn't be said again. */
    private var heardPerson = false

    // --- What starts a turn -----------------------------------------------------------------

    /** The microphone button; [loop]: about someone who waits ("Say something else"). */
    fun listen(loop: Loop? = null) {
        val s = _state.value
        session = when {
            loop != null -> MAIN
            s is TalkState.Approval -> s.session
            s is TalkState.Pick -> s.session
            s is TalkState.Answer -> session
            else -> MAIN
        }
        val ask = Ask(answering = (s as? TalkState.Approval)?.callId.orEmpty(), loop = loop ?: (s as? TalkState.Person)?.loop)
        begin { hear(it, ask) }
    }

    /** From outside a talk (a tab's microphone): always the shared conversation. */
    fun listenFresh() = fresh { hear(it, Ask()) }

    fun say(text: String) = fresh(retry = Retry.Say(text)) { say(it, text) }

    /** "Catch me up": what waits for a yes or no in the shared conversation first (a new message would close it), else Dana says what matters. */
    fun catchUp(text: String) = fresh(retry = Retry.CatchUp(text)) { api ->
        when (openPending(api, quiet = true)) {
            Waiting.ASKED -> Unit
            Waiting.NOTHING -> say(api, text)
            Waiting.UNREAD -> note(R.string.car_offline, Retry.CatchUp(text))
        }
    }

    /** The approval session [sessionId] waits on. */
    fun pending(sessionId: String) = fresh(sessionId, Retry.Pending(sessionId)) { openPending(it) }

    fun held(call: HeldCall) = fresh { openHeld(call) }

    fun person(loop: Loop) = fresh { openPerson(loop) }

    /** Begin about something else: nothing of the last talk stays on the screen, least of all its buttons. */
    private fun fresh(about: String = MAIN, retry: Retry? = null, block: suspend (ApiService) -> Unit) {
        dropSending()
        session = about
        _state.value = TalkState.Thinking()
        begin(retry, block)
    }

    private suspend fun openHeld(call: HeldCall) {
        val words = CarApprovals.from("", "", call.card)
        show(TalkState.Approval(words, "", MAIN, call))
        speak(words.spoken + "\n" + carContext.getString(R.string.car_held_note), exact = true)
    }

    /** A "Dana" notification was tapped: what it said, whole, and then the answer to it. */
    fun conversation(sessionId: String) {
        val heldId = if (HeldCalls.isSession(sessionId)) sessionId.removePrefix(HeldCalls.SESSION_PREFIX) else null
        if (heldId != null) {
            fresh {
                CarData.refresh(carContext)
                val call = CarData.snapshot.value.now?.held?.firstOrNull { it.id == heldId }
                if (call == null) note(R.string.conversation_held_gone) else openHeld(call)
            }
            return
        }
        fresh(sessionId) { api ->
            val lines = ConversationStore.get(carContext, sessionId)?.messages.orEmpty().takeLastWhile { !it.fromUser }
            val waiting = openPending(api, quiet = true)
            if (waiting == Waiting.ASKED) return@fresh
            val text = lines.joinToString("\n") { it.text }.trim()
            // Whether it still asks something isn't known: say it, and leave the notification with its buttons.
            if (waiting == Waiting.UNREAD) { note(text.ifEmpty { carContext.getString(R.string.car_offline) }, Retry.Pending(sessionId)); return@fresh }
            if (text.isEmpty()) { note(R.string.conversation_gone); return@fresh }
            show(TalkState.Answer(CarWords.spoken(text)))
            DanaConversation.clear(carContext, sessionId)
            speak(text)
            if (CarWords.asksBack(text)) hearNext(api, Ask(auto = true))
        }
    }

    /** Say [text] and nothing more (the shopping list). */
    fun readOut(text: String) = fresh { show(TalkState.Answer(CarWords.spoken(text))); speak(text) }

    // --- What the screen's rows do --------------------------------------------------------------

    /** The user is done talking: don't wait for the silence. */
    fun doneListening() {
        doneTalking = true
        stopRecord()
        phoneSpeech?.stop()
    }

    fun answer(approve: Boolean) {
        val a = _state.value as? TalkState.Approval ?: return
        if (approve && (!a.words.checkable || a.held != null)) return
        session = a.session
        begin(if (a.held == null) Retry.Pending(a.session) else null) { api ->
            show(TalkState.Thinking())
            if (a.held != null) {
                outlast.async { api.held.deny(HeldCalls.answerPath(a.held.id)) }.await()
                CarData.gone("held:${a.held.id}")
                note(R.string.car_said_no)
                return@begin
            }
            act(api, RunAction(a.session, if (approve) "approve" else "deny", device = DEVICE, toolCallId = a.callId))
        }
    }

    fun pick(index: Int) {
        val p = _state.value as? TalkState.Pick ?: return
        session = p.session
        begin(Retry.Pending(p.session)) { api ->
            show(TalkState.Thinking())
            act(api, RunAction(p.session, "select", device = DEVICE, toolCallId = p.callId.ifEmpty { null }, selection = listOf(index)))
        }
    }

    /** Send Dana's prepared answer: said aloud first if it wasn't, then a moment to stop it. */
    fun send(index: Int) {
        val p = _state.value as? TalkState.Person ?: return
        val text = p.words.options.getOrNull(index)?.text ?: return
        val heard = heardPerson
        begin { api ->
            show(TalkState.Sending(p.loop, text))
            val to = carContext.getString(R.string.car_sending_to, to(p.loop))
            speak(if (heard) to else to + "\n" + text, exact = true)
            delay(GRACE_MS)
            show(TalkState.Thinking())
            underway = true
            // From here it may be out: it goes on by itself whatever this turn does, and how it ended is told either way.
            val out = outlast.async { sendNow(api, p.loop, text) }
            val end = try {
                out.await()
            } catch (e: CancellationException) {
                outlast.launch {
                    val end = out.await()
                    // Still the page of this message: how it ended belongs on it.
                    if ((_state.value as? TalkState.Note)?.text == carContext.getString(R.string.car_goes_on)) _state.value = end
                    tell(end.text)
                }
                throw e
            }
            show(end)
            speak(end.text)
        }
    }

    fun cancelSending() {
        val s = _state.value as? TalkState.Sending ?: return
        stop()
        _state.value = TalkState.Person(s.loop, words(s.loop))
    }

    /** It needs no answer, or got one elsewhere. */
    fun handled() {
        val p = _state.value as? TalkState.Person ?: return
        begin(Retry.Person(p.loop)) { api ->
            show(TalkState.Thinking())
            outlast.async { api.loops.act(p.loop.id, "done"); CarData.answered(p.loop.id) }.await()
            note(R.string.car_handled)
        }
    }

    fun call() {
        val phone = (_state.value as? TalkState.Person)?.loop?.phone ?: return
        stop() // the page stays: what they wanted is still there after the call
        open("call", "tel:$phone")
    }

    fun undo(u: UndoAction) = begin { api ->
        show(TalkState.Thinking())
        note(if (outlast.async { api.now.undo(u.id) }.await() == UndoOutcome.DONE) R.string.car_undone else R.string.car_undo_late)
    }

    fun retry(r: Retry) = when (r) {
        Retry.Listen -> begin { hear(it, Ask()) }
        is Retry.Anyway -> begin { api ->
            show(TalkState.Thinking())
            deliver(api, follow { emit -> api.chat.runAnyway(session, r.seq, null, emit) })
        }
        is Retry.Resend -> begin { api -> show(TalkState.Thinking()); deliverVoice(api, r.audio, r.ask, null) }
        is Retry.Say -> say(r.text)
        is Retry.CatchUp -> catchUp(r.text)
        is Retry.Person -> person(r.loop)
        is Retry.Pending -> pending(r.session)
    }

    /** The talk screen was closed. */
    fun leave() {
        dropSending()
        stop()
        _state.value = TalkState.Thinking()
    }

    /** Be quiet: stop listening, speaking and waiting. A run already on the server goes on; its answer comes as a notification. */
    fun stop() {
        turn?.cancel()
        turn = null
        quiet()
        focus.drop()
    }

    fun close() {
        dropSending()
        stop()
        scope.cancel()
        if (voiced) speaker.shutdown()
    }

    // --- A turn ------------------------------------------------------------------------------------

    /** [retry]: what to offer when there is no connection. */
    private fun begin(retry: Retry? = null, block: suspend (ApiService) -> Unit) {
        val before = turn
        val from = _state.value
        left = false
        underway = false
        // Lazy: [turn] has to be this job before any of it runs.
        val job = scope.launch(start = CoroutineStart.LAZY) {
            before?.cancelAndJoin()
            val me = currentCoroutineContext().job
            val cfg = ServerConfig.load(carContext)
            if (!cfg.isConfigured) { _state.value = TalkState.NotPaired; return@launch }
            CarPresence.talking = true
            try {
                if (!focus.take()) {
                    // Nothing was done: what was asked is still there to answer after the call.
                    if (from.waits) CarUi.toast(carContext, carContext.getString(R.string.car_on_a_call))
                    else _state.value = TalkState.Note(carContext.getString(R.string.car_on_a_call), retry ?: Retry.Listen)
                    return@launch
                }
                block(cfg.api())
            } catch (e: CancellationException) {
                throw e
            } catch (e: Exception) {
                failed(e, retry)
            } finally {
                if (turn === me || turn == null) { focus.drop(); CarPresence.talking = false }
            }
            CarData.refresh(carContext)
        }
        turn = job
        // First cancelled, then silenced: the old turn must not take the silence for having been heard to the end.
        before?.cancel()
        quiet()
        job.start()
    }

    /** Another app took the sound for good or for a while (a phone call): this turn is over. */
    private fun interrupted() {
        val was = _state.value
        val question = asked
        stop()
        when (was) {
            is TalkState.Sending -> _state.value = TalkState.Note(carContext.getString(R.string.car_not_sent), Retry.Person(was.loop))
            is TalkState.Listening -> _state.value = question ?: stopped()
            is TalkState.Thinking -> _state.value = if (underway) TalkState.Note(carContext.getString(R.string.car_goes_on)) else stopped()
            else -> Unit
        }
    }

    private fun stopped() = TalkState.Note(carContext.getString(R.string.car_interrupted), Retry.Listen)

    /** Something on the page still waits for the user's answer. */
    private val TalkState.waits: Boolean get() = this is TalkState.Approval || this is TalkState.Pick || this is TalkState.Person

    /** How a message ended, for someone who may have left the page or the car. */
    private fun tell(text: String) {
        outlast.launch {
            delay(TELL_MS) // the end of a drive closes the page first, then the session
            if (CarPresence.sessionOpen) CarUi.toast(carContext, text) else DanaConversation.showLocal(carContext.applicationContext, MAIN, text, alert = true, keepAnswer = true)
        }
    }

    /** A message still in its last moment to be stopped is stopped, and the user told. */
    private fun dropSending() {
        if (_state.value is TalkState.Sending) tell(carContext.getString(R.string.car_not_sent))
    }

    private fun quiet() {
        doneTalking = true
        stopRecord()
        phoneSpeech?.cancel()
        phoneSpeech = null
        if (voiced) speaker.stop()
    }

    private var voiced = false

    /** Say [text] to its end; true when all of it was heard. [exact]: words the user answers for, nothing left out ([CarWords.exact]). */
    private suspend fun speak(text: String, exact: Boolean = false): Boolean {
        voiced = true
        speaker.say(text, exact)
        return speaker.drain()
    }

    private fun queue(text: String) { if (text.isNotBlank()) { voiced = true; speaker.say(text) } }

    private suspend fun show(s: TalkState) { currentCoroutineContext().ensureActive(); _state.value = s }

    private suspend fun note(text: String, retry: Retry? = null) { show(TalkState.Note(text, retry)); speak(text) }
    private suspend fun note(res: Int, retry: Retry? = null) = note(carContext.getString(res), retry)

    private suspend fun failed(e: Exception, retry: Retry?) {
        Log.w(TAG, "Turn failed", e)
        val text = when (e) {
            is SessionBusyException -> carContext.getString(R.string.car_busy)
            is AnswerRefusedException -> e.sentence.ifBlank { carContext.getString(R.string.conversation_gone) }
            is ApiException -> if (e.code == 409) carContext.getString(R.string.conversation_gone) else carContext.getString(R.string.car_failed, e.message.orEmpty())
            is IOException -> carContext.getString(R.string.car_offline)
            else -> carContext.getString(R.string.car_failed, e.message.orEmpty())
        }
        note(text, retry.takeIf { e is IOException })
    }

    // --- Listening ----------------------------------------------------------------------------------

    /** Listen by itself after a question, only while the user can see that it does. */
    private suspend fun hearNext(api: ApiService, ask: Ask) { if (visible) hear(api, ask) }

    private suspend fun hear(api: ApiService, ask: Ask) {
        val before = _state.value
        if (ContextCompat.checkSelfPermission(carContext, Manifest.permission.RECORD_AUDIO) != PackageManager.PERMISSION_GRANTED) {
            if (!ask.auto) show(TalkState.NeedsPermission)
            return
        }
        asked = before.takeIf { it.waits }
        if (left && !visible) { show(asked ?: stopped()); return }
        doneTalking = false
        show(TalkState.Listening())
        Chime.listening(AudioAttributes.USAGE_ASSISTANT)
        delay(CHIME_MS) // its own sound is not the start of a sentence
        val heard = try {
            recordFromCar(ask)
        } catch (e: CarMicException) {
            Log.w(TAG, "The car lends no microphone; using the phone's", e)
            null
        }
        when {
            heard == null -> hearWithPhone(api, ask, before)
            heard.audio == null -> nothingHeard(ask, before)
            else -> {
                Chime.closing(AudioAttributes.USAGE_ASSISTANT)
                show(TalkState.Thinking())
                deliverVoice(api, heard.audio, ask, heard.line, before)
            }
        }
    }

    /** What was on the screen (a question and its buttons) comes back; after a tap, say that nothing was heard. */
    private suspend fun nothingHeard(ask: Ask, before: TalkState) = backTo(before, ask, R.string.car_nothing_heard, Retry.Listen)

    private suspend fun backTo(before: TalkState, ask: Ask, why: Int, retry: Retry) {
        val stays = before is TalkState.Approval || before is TalkState.Pick || before is TalkState.Person || (ask.auto && before is TalkState.Answer)
        if (stays) show(before)
        if (!stays) note(why, retry) else if (!ask.auto) speak(carContext.getString(why))
    }

    private class CarMicException(cause: Exception?) : Exception(cause)

    /** What the car's microphone took: [audio] null when nobody spoke; [line] the socket it was streamed over. */
    private class Heard(val audio: ByteArray?, val line: VoiceLine?)

    @SuppressLint("MissingPermission") // its only caller checks RECORD_AUDIO first
    private suspend fun recordFromCar(ask: Ask): Heard {
        val rec = try { CarAudioRecord.create(carContext) } catch (e: Exception) { throw CarMicException(e) }
        record = rec
        val line = VoiceLine(ServerConfig.load(carContext), session)
        val audio = ByteArrayOutputStream()
        val ends = Endpointer(CarAudioRecord.AUDIO_CONTENT_SAMPLING_RATE, waitMs = if (ask.auto) WAIT_AUTO_MS else WAIT_MS)
        var kept = false
        try {
            withContext(Dispatchers.IO) {
                try {
                    rec.startRecording()
                } catch (e: Exception) {
                    throw CarMicException(e)
                }
                val buf = ByteArray(CarAudioRecord.AUDIO_CONTENT_BUFFER_SIZE.coerceAtLeast(1024))
                while (isActive && !doneTalking) {
                    val n = try { rec.read(buf, 0, buf.size) } catch (e: Exception) { if (doneTalking || !isActive) break; throw CarMicException(e) }
                    if (n <= 0) break
                    audio.write(buf, 0, n)
                    line.audio(buf, n)
                    val s = ends.feed(buf, n)
                    if (s == Endpointer.State.DONE || s == Endpointer.State.NO_SPEECH) break
                }
            }
            if (audio.size() == 0 && !doneTalking) throw CarMicException(null)
            // "Done" pressed after a quiet voice still counts: the server hears better than a level does.
            kept = ends.heardSpeech || (doneTalking && audio.size() > MIN_BYTES)
            return if (kept) Heard(audio.toByteArray(), line) else Heard(null, null)
        } finally {
            if (record === rec) record = null
            runCatching { rec.stopRecording() }
            if (!kept) line.close()
        }
    }

    private fun stopRecord() {
        val rec = record ?: return
        record = null
        runCatching { rec.stopRecording() }
    }

    /** The phone's own recognizer, for a car that lends no microphone. */
    private suspend fun hearWithPhone(api: ApiService, ask: Ask, before: TalkState) {
        if (!DeviceSpeech.isAvailable(carContext)) { note(R.string.car_no_mic); return }
        val words = suspendCancellableCoroutine { cont ->
            val speech = DeviceSpeech(carContext, object : DeviceSpeech.Listener {
                override fun onPartial(text: String) { if (_state.value is TalkState.Listening && cont.isActive) _state.value = TalkState.Listening(text) }
                override fun onFinal(text: String) { if (cont.isActive) cont.resume(text.trim()) }
                override fun onError(code: Int, heardSomething: Boolean) { if (cont.isActive) cont.resume("") }
            })
            phoneSpeech = speech
            cont.invokeOnCancellation { Handler(Looper.getMainLooper()).post { speech.cancel() } }
            speech.start()
        }
        phoneSpeech = null
        // The recognizer had the sound for itself.
        if (!focus.take()) { show(before.takeIf { it.waits } ?: TalkState.Note(carContext.getString(R.string.car_on_a_call), Retry.Listen)); return }
        if (words.isEmpty()) { nothingHeard(ask, before); return }
        show(TalkState.Thinking(words))
        underway = true
        val out = follow { emit ->
            api.chat.send(words, session, null, emit, device = DEVICE, screen = ask.screen(),
                origin = MessageOrigin(MessageOrigin.SPOKEN, Surface.CAR), confirmed = !ask.auto, answering = ask.answering)
        }
        out.heard = words
        deliver(api, out, ask, before)
    }

    private fun Ask.screen(): ScreenRef? = loop?.let { ScreenRef("loop", it.id) }

    /** Something said by a tap ("Catch me up"). */
    private suspend fun say(api: ApiService, text: String) {
        show(TalkState.Thinking(text))
        underway = true
        val out = follow { emit ->
            api.chat.send(text, session, null, emit, device = DEVICE, origin = MessageOrigin(MessageOrigin.SPOKEN, Surface.CAR), confirmed = true)
        }
        deliver(api, out)
    }

    // --- The voice socket ---------------------------------------------------------------------------

    /** One voice socket: audio goes up while the user talks, the run's events come back ([events]). */
    private class VoiceLine(cfg: ServerConfig, private val session: String) {
        val events = Channel<RunEvent>(Channel.UNLIMITED)
        @Volatile var opened = false; private set
        @Volatile var broken = false; private set
        /** The words may have reached the server: sending them again could ask twice. */
        @Volatile private var ended = false
        val maybeDelivered: Boolean get() = opened && ended
        private val ws: WebSocket = HttpClients.webSocket.newWebSocket(CarApi.voiceRequest(cfg.url, cfg.token, session), object : WebSocketListener() {
            override fun onOpen(webSocket: WebSocket, response: Response) { opened = true }
            override fun onMessage(webSocket: WebSocket, text: String) { ChatApi.parseEvent(text)?.let { events.trySend(it) } }
            override fun onFailure(webSocket: WebSocket, t: Throwable, response: Response?) { broken = true; events.close(IOException(t)) }
            override fun onClosing(webSocket: WebSocket, code: Int, reason: String) { webSocket.close(1000, null); events.close() }
            override fun onClosed(webSocket: WebSocket, code: Int, reason: String) { events.close() }
        })

        fun audio(buf: ByteArray, n: Int) { if (!broken) ws.send(buf.toByteString(0, n)) }

        fun end(ask: Ask) {
            if (!broken) {
                ended = true
                ws.send(ChatApi.voiceStop(session, CarAudioRecord.AUDIO_CONTENT_SAMPLING_RATE,
                    ask.loop?.let { ScreenRef("loop", it.id) }, null, confirmed = !ask.auto, answering = ask.answering))
            }
        }

        fun close() { runCatching { ws.close(1000, null); ws.cancel() } }
    }

    /**
     * Get the recording to Dana and follow its run. The line it was streamed over may have dropped on the
     * way: then the whole recording goes again over a new one, once, and only if the first can't have
     * delivered it; else the user can send it again with a tap.
     */
    private suspend fun deliverVoice(api: ApiService, audio: ByteArray, ask: Ask, streamed: VoiceLine?, before: TalkState = _state.value) {
        var line = streamed
        for (attempt in 0..1) {
            val l = line?.takeIf { !it.broken } ?: VoiceLine(ServerConfig.load(carContext), session).also { fresh ->
                for (at in audio.indices step CHUNK) audio.copyOfRange(at, minOf(at + CHUNK, audio.size)).let { fresh.audio(it, it.size) }
            }
            line = null
            val out = try {
                l.end(ask)
                underway = true
                consume(l.events)
            } finally {
                l.close()
            }
            if (!out.lost) { deliver(api, out, ask, before); return }
            if (l.maybeDelivered) { recover(api, out, ask, before); return }
            if (attempt == 0) delay(RECONNECT_MS)
        }
        note(R.string.car_offline, Retry.Resend(audio, ask))
    }

    /** The line dropped after the words were sent: pick the run up where it was, or read how it ended. */
    private suspend fun recover(api: ApiService, out: Outcome, ask: Ask, before: TalkState) {
        repeat(3) { attempt ->
            delay(RECONNECT_MS * (attempt + 1))
            val s = try { api.chat.session(session) } catch (e: IOException) { return@repeat }
            val run = s.activeRunId
            if (run != null) {
                val rest = follow(out) { emit -> api.chat.attach(session, run.ifEmpty { null }, out.seq, emit) }
                if (!rest.lost) { deliver(api, rest, ask, before); return }
            } else if (s.waitingApproval != null || s.selection != null) {
                out.approval = s.waitingApproval; out.selection = s.selection; out.selectionId = s.pendingApproval?.toolCallId.orEmpty(); out.lost = false
                deliver(api, out, ask, before)
                return
            }
        }
        note(R.string.car_answer_later)
    }

    // --- Following a run ------------------------------------------------------------------------------

    /** What a run came to. */
    private class Outcome {
        var heard = ""
        var text = ""
        var approval: PendingApprovalState? = null
        var selection: SelectionRequest? = null
        var selectionId = ""
        /** Not taken as meant for Dana; [ignoredSeq] when the server kept the words. */
        var ignored = false
        var ignoredSeq: Int? = null
        /** A yes that may not approve this: the question still waits. */
        var leftOpen = false
        /** The yes or no was for a call that was answered elsewhere meanwhile. */
        var answered = false
        /** Stopped from another device. */
        var cancelled = false
        var noSpeech = false
        var busy = false
        var tooLong = false
        var error = ""
        /** The events stopped before the run did: [failure] says why. */
        var lost = false
        var failure: Throwable? = null
        /** At least one event came: the server has the words. */
        var any = false
        var seq = 0
        /** Its last word came, though the closing state did not. */
        var final = false
        val complete: Boolean get() = final || approval != null || selection != null || noSpeech || busy || tooLong || ignored || leftOpen || answered || cancelled || error.isNotEmpty()
        val undos = mutableListOf<UndoAction>()
        val opens = mutableListOf<Pair<String, String>>()
        val stream = SentenceStream()
    }

    /** Run [start] (an SSE request) and take its events. A refusal throws; a line that dropped on the way is [Outcome.lost]. */
    private suspend fun follow(into: Outcome = Outcome(), start: suspend ((RunEvent) -> Unit) -> Unit): Outcome = coroutineScope {
        val events = Channel<RunEvent>(Channel.UNLIMITED)
        val reader = launch {
            try {
                start { events.trySend(it) }
                events.close()
            } catch (e: CancellationException) {
                events.close()
                throw e
            } catch (e: Exception) {
                events.close(e)
            }
        }
        consume(events, into).also { out ->
            reader.cancel() // given up on: the server then sends the answer as a notification
            val e = out.failure
            if (out.lost && !out.any && e != null && (e !is IOException || neverLeft(e))) throw e
        }
    }

    private suspend fun consume(events: ReceiveChannel<RunEvent>, out: Outcome = Outcome()): Outcome {
        out.lost = false
        out.failure = null
        var ended = false
        var quietFor = 0
        while (!ended) {
            val got = withTimeoutOrNull(STILL_MS) { events.receiveCatching() }
            if (got == null) {
                // Nothing for a while: say once that she is still on it; much later, the line is dead.
                quietFor++
                if (quietFor == 1 && out.text.isEmpty()) queue(carContext.getString(R.string.car_still_on_it))
                if (quietFor >= DEAD_AFTER) { out.lost = true; return out }
                continue
            }
            if (got.isClosed) {
                out.failure = got.exceptionOrNull()
                out.lost = !out.complete
                return out
            }
            val ev = got.getOrNull() ?: continue
            out.any = true
            quietFor = if (quietFor > 0) 1 else 0
            ev.seq?.let { out.seq = it }
            ended = take(ev, out)
        }
        return out
    }

    /** One event; true when it was the last. */
    private suspend fun take(ev: RunEvent, out: Outcome): Boolean {
        when (ev.type) {
            "transcription" -> if (ev.text.isNotBlank()) { out.heard = ev.text.trim(); show(TalkState.Thinking(out.heard)) }
            "text_delta" -> {
                val ready = out.stream.delta(ev.delta)
                if (ready.isNotEmpty()) { out.text = (out.text + " " + ready).trim(); show(TalkState.Answer(CarWords.spoken(out.text))); queue(ready) }
            }
            "tool_call" -> { queue(out.stream.stepEnd()); out.text = ""; if (_state.value is TalkState.Answer) show(TalkState.Thinking(out.heard)) }
            "retry" -> { out.stream.stepEnd(); out.text = "" }
            "tool_end" -> out.undos += ev.undos
            "car" -> carUri(ev.action, ev.uri)?.let { out.opens += ev.action to it }
            "final" -> {
                out.final = true
                val rest = out.stream.finish(ev.content)
                out.text = ev.content.trim().ifEmpty { out.text }
                if (out.text.isNotEmpty()) show(TalkState.Answer(CarWords.spoken(out.text), out.undos.toList()))
                queue(rest)
            }
            "approval_required" -> {
                queue(out.stream.stepEnd())
                out.approval = PendingApprovalState(ev.name, ev.argsText, ev.id, ev.reason.orEmpty(), ev.card)
            }
            "selection_required" -> { queue(out.stream.stepEnd()); out.selection = ev.selection; out.selectionId = ev.id }
            "iterations_exceeded" -> out.tooLong = true
            "ignored" -> {
                when (ev.reason) {
                    "left_open" -> out.leftOpen = true
                    "answered" -> out.answered = true
                    else -> { out.ignored = true; out.ignoredSeq = ev.messageSeq }
                }
                if (ev.text.isNotBlank()) out.heard = ev.text.trim()
            }
            "cancelled" -> out.cancelled = true
            "no_speech" -> { out.noSpeech = true; return true }
            "error" -> {
                if (ev.code == "session_busy") out.busy = true else out.error = ev.message.ifBlank { ev.code.orEmpty() }
                // The socket's own errors end it; a run's error is followed by its state.
                if (ev.code != null) return true
            }
            "state" -> {
                ev.state?.let { s ->
                    if (out.approval == null) out.approval = s.waitingApproval
                    if (out.selection == null) { out.selection = s.selection; out.selectionId = s.pendingApproval?.toolCallId.orEmpty() }
                    if (out.error.isEmpty()) out.error = s.error.orEmpty()
                }
                return true
            }
        }
        return false
    }

    private suspend fun act(api: ApiService, action: RunAction) {
        underway = true
        val out = follow { emit -> api.chat.act(action, onEvent = emit) }
        // Its yes or no was taken: the row goes, unless the same chat asks something else by now.
        if (!out.lost && out.approval == null && out.selection == null) CarData.gone("approval:$session")
        if (out.lost) recover(api, out, Ask(), _state.value) else deliver(api, out)
    }

    /** Say what a run came to, and go on from there. */
    private suspend fun deliver(api: ApiService, out: Outcome, ask: Ask = Ask(), before: TalkState = _state.value) {
        val approval = out.approval
        val selection = out.selection
        if (out.lost) { note(R.string.car_answer_later); return }
        out.opens.lastOrNull { it.first == "navigate" }?.let { open(it.first, it.second) }
        when {
            out.busy -> note(R.string.car_busy)
            out.noSpeech -> nothingHeard(ask, before)
            out.leftOpen && before is TalkState.Approval -> {
                show(before)
                speak(carContext.getString(if (before.words.checkable) R.string.car_say_yes_or_no else if (before.words.byApp) R.string.car_held_note else R.string.car_approval_too_long))
            }
            out.answered -> {
                note(R.string.conversation_gone)
                if (approval != null) askApproval(api, approval)
            }
            out.ignored -> backTo(before, ask, R.string.car_not_meant, out.ignoredSeq?.let { Retry.Anyway(it) } ?: Retry.Listen)
            approval != null -> askApproval(api, approval)
            selection != null -> askPick(api, selection, out.selectionId)
            out.tooLong -> note(R.string.car_too_long)
            out.text.isNotEmpty() -> {
                show(TalkState.Answer(CarWords.spoken(out.text), out.undos.toList()))
                speaker.drain()
                out.opens.lastOrNull { it.first == "call" }?.let { open(it.first, it.second); return }
                if (out.opens.isEmpty() && CarWords.asksBack(out.text)) hearNext(api, Ask(auto = true, loop = ask.loop))
            }
            out.cancelled -> note(R.string.car_interrupted)
            out.error.isNotBlank() -> note(carContext.getString(R.string.car_failed, out.error))
            else -> note(R.string.car_done)
        }
    }

    // --- Yes and no ------------------------------------------------------------------------------------

    private suspend fun askApproval(api: ApiService, p: PendingApprovalState) {
        val words = CarApprovals.from(p.toolName.orEmpty(), p.toolArgs.orEmpty(), p.card, p.reason)
        show(TalkState.Approval(words, p.toolCallId, session))
        if (words.checkable) {
            if (speak(words.spoken + "\n" + carContext.getString(R.string.car_should_i), exact = true)) hearNext(api, Ask(auto = true, answering = p.toolCallId))
        } else speak(words.title + "\n" + carContext.getString(if (words.byApp) R.string.car_held_note else R.string.car_approval_too_long))
    }

    private enum class Waiting { ASKED, NOTHING, UNREAD }

    /** Ask what [session] waits on. [quiet]: nothing is said when it waits on nothing, or can't be read. */
    private suspend fun openPending(api: ApiService, quiet: Boolean = false): Waiting {
        show(TalkState.Thinking())
        val s = try { api.chat.session(session) } catch (e: Exception) { if (e is CancellationException || !quiet) throw e; return Waiting.UNREAD }
        when {
            s.waitingApproval != null -> askApproval(api, s.waitingApproval!!)
            s.selection != null -> askPick(api, s.selection, s.pendingApproval?.toolCallId.orEmpty())
            s.status == "iterations_exceeded" -> if (quiet) return Waiting.NOTHING else note(R.string.car_too_long)
            else -> {
                CarData.gone("approval:$session")
                if (!quiet) note(R.string.conversation_gone)
                return Waiting.NOTHING
            }
        }
        return Waiting.ASKED
    }

    private suspend fun askPick(api: ApiService, s: SelectionRequest, callId: String) {
        // A connected app's question is answered on its card; several at once is not for the road.
        if (s.byApp || s.multiple || s.options.isEmpty() || s.options.size >= MAX_ROWS) { note(R.string.car_pick_on_phone); return }
        show(TalkState.Pick(s, callId, session))
        if (speak(s.prompt + "\n" + s.options.joinToString("\n") { it.label.trimEnd('.') + "." })) hearNext(api, Ask(auto = true))
    }

    // --- Someone who waits -------------------------------------------------------------------------------

    private fun words(loop: Loop) = CarPeople.words(loop, System.currentTimeMillis(), ZoneId.systemDefault())

    private suspend fun openPerson(loop: Loop) {
        val words = words(loop)
        heardPerson = false
        show(TalkState.Person(loop, words))
        heardPerson = speak(words.said, exact = true)
    }

    /** Whom the prepared answer goes to, as the server says it: with the number when the name is only the one they chose. */
    fun to(loop: Loop): String = loop.draft?.to?.trim()?.ifEmpty { null } ?: loop.who

    /** Send it, and how that ended. Touches nothing of the turn: it may be another one by then. */
    private suspend fun sendNow(api: ApiService, loop: Loop, text: String): TalkState.Note {
        val notSent = TalkState.Note(carContext.getString(R.string.car_not_sent), Retry.Person(loop))
        val draft = loop.draft ?: return notSent
        val result = try {
            api.now.sendDraft(loop.cardId, loop.id, text, draft.madeAt)
        } catch (e: ApiException) {
            return e.message?.takeIf { it.isNotBlank() }?.let { TalkState.Note(it) } ?: notSent
        } catch (e: CancellationException) {
            throw e
        } catch (e: Exception) {
            Log.w(TAG, "Sending a prepared answer", e)
            return if (neverLeft(e)) notSent else TalkState.Note(carContext.getString(R.string.car_maybe_sent))
        }
        return when (result) {
            is DraftAnswer.Sent -> { CarData.answered(loop.id); TalkState.Note(carContext.getString(R.string.car_sent_to, to(loop))) }
            is DraftAnswer.Answered -> { CarData.answered(loop.id); TalkState.Note(result.sentence) }
            is DraftAnswer.MovedOn -> {
                CarData.refresh(carContext)
                val fresh = CarData.snapshot.value.loops.firstOrNull { it.id == loop.id }
                TalkState.Note(result.sentence, fresh?.let { Retry.Person(it) })
            }
            is DraftAnswer.Written -> notSent
        }
    }

    /** The request never reached the server, so nothing it would do was done. */
    private fun neverLeft(e: Throwable): Boolean =
        generateSequence(e) { it.cause }.any { it is ConnectException || it is UnknownHostException || it is java.net.NoRouteToHostException }

    /** The navigation or the dialer, on the car's screen. */
    private fun open(action: String, uri: String) {
        val safe = carUri(action, uri) ?: return
        CarOpen.start(carContext, if (action == "call") Intent.ACTION_DIAL else CarContext.ACTION_NAVIGATE, safe)
    }

    /** The sound for one turn: whatever plays pauses while they talk, and comes back after. */
    private inner class TurnFocus {
        private val audio = carContext.getSystemService(AudioManager::class.java)
        private var held = false
        private var asked = false
        private val request = AudioFocusRequest.Builder(AudioManager.AUDIOFOCUS_GAIN_TRANSIENT)
            .setAudioAttributes(CarSpeaker.ATTRIBUTES)
            .setOnAudioFocusChangeListener({ change ->
                if (change == AudioManager.AUDIOFOCUS_LOSS || change == AudioManager.AUDIOFOCUS_LOSS_TRANSIENT) {
                    held = false
                    // The phone's own recognizer takes the sound while it listens for this very turn.
                    if (phoneSpeech == null || change == AudioManager.AUDIOFOCUS_LOSS) interrupted()
                }
            }, Handler(Looper.getMainLooper()))
            .build()

        fun take(): Boolean {
            if (!held) { held = audio.requestAudioFocus(request) == AudioManager.AUDIOFOCUS_REQUEST_GRANTED; asked = held }
            return held
        }

        /** Given back even when it was taken away for a while: else it would return to Dana, and the music would stay silent. */
        fun drop() { held = false; if (asked) { asked = false; audio.abandonAudioFocusRequest(request) } }
    }

    companion object {
        private const val TAG = "CarTalk"
        /** A message on its way out, longer than its turn, its screen or the drive. */
        private val outlast = CoroutineScope(SupervisorJob() + Dispatchers.Main)
        const val MAIN = "main"
        private const val DEVICE = "phone"
        /** The listening chime, and the car's own delay in playing it. */
        private const val CHIME_MS = 350L
        private const val WAIT_MS = 7_000L
        private const val WAIT_AUTO_MS = 5_000L
        /** Under a third of a second of sound is a mistaken tap. */
        private const val MIN_BYTES = 10_000
        private const val CHUNK = 16_384
        private const val RECONNECT_MS = 1_500L
        /** How long the last moment to stop a message lasts. */
        private const val GRACE_MS = 2_500L
        private const val TELL_MS = 500L
        /** Silence before "still on it", and how many of those before the line counts as dead. */
        private const val STILL_MS = 12_000L
        private const val DEAD_AFTER = 8
    }
}

/** The navigation and the dialer, opened on the car's screen. */
internal object CarOpen {
    fun start(carContext: CarContext, action: String, uri: String) {
        try {
            carContext.startCarApp(Intent(action, uri.toUri()))
        } catch (e: Exception) {
            Log.w("CarOpen", "Couldn't open $action", e)
            CarUi.toast(carContext, carContext.getString(R.string.car_couldnt_open))
        }
    }
}
