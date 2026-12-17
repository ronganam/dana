package io.github.ronganam.dana.ui.viewmodels

import android.util.Log
import io.github.ronganam.dana.data.chat.ApprovalReading
import io.github.ronganam.dana.data.connector.HeldAnswer
import io.github.ronganam.dana.data.connector.HeldCall
import io.github.ronganam.dana.data.connector.HeldCalls
import io.github.ronganam.dana.data.connector.HeldOutcome
import io.github.ronganam.dana.data.connector.HeldRefusal
import io.github.ronganam.dana.data.models.NowPayload
import io.github.ronganam.dana.data.network.ApiException
import io.github.ronganam.dana.data.network.NowApi
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.SharingStarted
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.collectLatest
import kotlinx.coroutines.flow.combine
import kotlinx.coroutines.flow.stateIn
import kotlinx.coroutines.launch

/**
 * A connected app's held calls on the phone (server docs/connector.md, "Held calls"): the
 * approval cards Now's `held` carries, answered with `POST /api/connector/held/<id>`. Now and
 * the assistant sheet draw them with the chat's approval card; after an answer the card shows
 * how it ended ([Answer.Ended], in the server's words) for [OUTCOME_MS], then leaves. A call
 * past its `expires_at` is not offered; one answered elsewhere first (409) closes saying so.
 *
 * The calls come from Now's answer ([payload]: every refresh of the main app's Now) or from
 * [load] (the assistant sheet, which opens without Now).
 *
 * Approving takes the card's proof it was read ([ApprovalReading.Read], made only by the card),
 * for that very call; denying always works. A 409 that refuses the approve leaves the card
 * waiting with the server's sentence ([refusals]): every connected app paused ([paused], also
 * read from `GET /api/connector/held` while calls wait), or `read_first`.
 */
class HeldController(
    private val ctx: ControllerContext,
    payload: StateFlow<NowPayload?>,
    /** An answer went through: what shows the queue (Now) follows. */
    private val onAnswered: () -> Unit,
) {
    /** What the user did with a card and how it ended. */
    sealed interface Answer {
        val call: HeldCall

        /** Sent; the card waits for the server (its buttons off). */
        data class Sending(override val call: HeldCall, val approve: Boolean) : Answer

        /** How it ended: the card gives way to the outcome line. */
        data class Ended(override val call: HeldCall, val outcome: HeldOutcome) : Answer
    }

    private val source = MutableStateFlow<List<HeldCall>>(emptyList())
    private val _answers = MutableStateFlow<Map<String, Answer>>(emptyMap())
    /** The cards the user answered here, by held id (until they leave). */
    val answers: StateFlow<Map<String, Answer>> = _answers

    private val _paused = MutableStateFlow<HeldRefusal?>(null)
    /** Every connected app is paused (the switch): no card offers its yes; the sentence says why. */
    val paused: StateFlow<HeldRefusal?> = _paused

    private val _refusals = MutableStateFlow<Map<String, HeldRefusal>>(emptyMap())
    /** A card whose approve the server refused for itself (`read_first`), by held id: its sentence shows on it. */
    val refusals: StateFlow<Map<String, HeldRefusal>> = _refusals

    /** Answered and gone: kept out until the server's list no longer has them. */
    private val gone = MutableStateFlow<Set<String>>(emptySet())
    private val clock = MutableStateFlow(System.currentTimeMillis())

    /** The cards to show: those still waiting, and the ones answered here while their outcome shows. */
    val calls: StateFlow<List<HeldCall>> = combine(source, _answers, gone, clock) { list, answers, out, now ->
        val shown = list.filter { it.id !in out && (it.id in answers || !it.expired(now)) }
        shown + answers.values.map { it.call }.filter { a -> a.id !in out && shown.none { it.id == a.id } }
    }.stateIn(ctx.scope, SharingStarted.Eagerly, emptyList())

    init {
        ctx.scope.launch { payload.collect { p -> if (p != null) use(p.held) } }
        // Take a card away when it expires (the next refresh would too, a minute later).
        ctx.scope.launch {
            source.collectLatest { list ->
                while (true) {
                    val now = System.currentTimeMillis()
                    clock.value = now
                    val next = HeldCalls.nextExpiry(list, now) ?: break
                    delay((next - now).coerceAtLeast(0L) + 50L)
                }
            }
        }
    }

    private fun use(list: List<HeldCall>) {
        val had = source.value.map { it.id }.toSet()
        source.value = list
        // Forget the answered ones the server no longer lists.
        gone.value = gone.value.filterTo(mutableSetOf()) { id -> list.any { it.id == id } }
        _refusals.value = _refusals.value.filterKeys { id -> list.any { it.id == id } }
        // Now carries the calls, not the switch: ask whether they can be approved when new ones come.
        if (list.any { it.id !in had }) checkPaused()
    }

    /** Read the switch (`GET /api/connector/held` `paused`); after Settings changed it, or when calls arrive. */
    fun checkPaused() {
        ctx.scope.launch {
            val on = ctx.load("HeldPaused") { ctx.api.held.paused() } ?: return@launch
            _paused.value = if (on) _paused.value ?: HeldRefusal(HeldRefusal.PAUSED, HeldRefusal.PAUSED_WORDS) else null
        }
    }

    /** The switch changed here (Settings → Connected apps): the cards follow at once. */
    fun pausedChanged(paused: Boolean) {
        _paused.value = if (paused) HeldRefusal(HeldRefusal.PAUSED, HeldRefusal.PAUSED_WORDS) else null
    }

    /** Read the waiting calls (the assistant sheet, on show); a failure keeps what was there. */
    fun load() {
        ctx.scope.launch {
            ctx.load("Held") { NowApi.parse(ctx.api.now.nowText()).held }?.let(::use)
        }
    }

    /**
     * Approve [call] on its card: [read] is the card's proof it was shown whole, and must be of
     * this call's card (the server needs it: `"read": true`). A second tap while it is on its way
     * does nothing.
     */
    fun approve(call: HeldCall, read: ApprovalReading.Read) {
        if (read.view != call.view) {
            Log.w(TAG, "Held call ${call.id}: a proof of another card, not approved")
            return
        }
        if (_paused.value != null) return
        answer(call, approve = true) { ctx.api.held.approve(call.answer, read) }
    }

    /** Deny [call]; it always works, also while every app is paused. */
    fun deny(call: HeldCall) {
        answer(call, approve = false) { HeldAnswer.Ended(ctx.api.held.deny(call.answer)) }
    }

    private fun answer(call: HeldCall, approve: Boolean, send: suspend () -> HeldAnswer) {
        if (_answers.value[call.id] != null) return
        _answers.value = _answers.value + (call.id to Answer.Sending(call, approve))
        ctx.scope.launch {
            val answer = try {
                send()
            } catch (e: CancellationException) {
                throw e
            } catch (e: Exception) {
                Log.w(TAG, "Held call ${call.id} not answered", e)
                if (e is ApiException && e.code == 404) {
                    // Not the user's, or gone: nothing to answer any more.
                    _answers.value = _answers.value - call.id
                    gone.value = gone.value + call.id
                    ctx.messages.post("That isn't waiting any more.")
                } else {
                    _answers.value = _answers.value - call.id
                    ctx.messages.post("Couldn't answer: ${ctx.texts.reason(e)}")
                }
                return@launch
            }
            val outcome = when (answer) {
                is HeldAnswer.Refused -> {
                    // Still waiting: the card stays, with the server's sentence and no yes.
                    _answers.value = _answers.value - call.id
                    if (answer.refusal.paused) _paused.value = answer.refusal
                    else _refusals.value = _refusals.value + (call.id to answer.refusal)
                    return@launch
                }
                is HeldAnswer.Ended -> answer.outcome
            }
            _answers.value = _answers.value + (call.id to Answer.Ended(call, outcome))
            onAnswered()
            delay(OUTCOME_MS)
            gone.value = gone.value + call.id
            _answers.value = _answers.value - call.id
        }
    }

    companion object {
        private const val TAG = "HeldController"
        /** How long the outcome stays in the card's place before it leaves. */
        const val OUTCOME_MS = 4_000L
    }
}
