package io.github.ronganam.dana.ui.viewmodels

import io.github.ronganam.dana.data.models.DraftAnswer
import io.github.ronganam.dana.data.models.Loop
import io.github.ronganam.dana.data.models.LoopCounts
import io.github.ronganam.dana.data.network.UndoOutcome
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.Job
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.launch

/** The views of Waiting, in the web's words (server `addons/phone/web/loops.js`): the two open ones, then what is put off or over. */
enum class LoopView(val label: String, val state: String, val empty: String) {
    ON_ME("On you", "open", "Nobody is waiting for you."),
    ON_THEM("On others", "open", "You're not waiting for anyone."),
    SNOOZED("Put off", "snoozed", "Nothing put off."),
    DONE("Done", "done", "Nothing done yet."),
    DISMISSED("Not followed", "dismissed", "Nothing here.");

    val closed: Boolean get() = state != "open"

    fun count(c: LoopCounts): Int = when (this) {
        ON_ME -> c.waitingOnMe
        ON_THEM -> c.waitingOnThem
        SNOOZED -> c.snoozed
        DONE -> c.done
        DISMISSED -> c.dismissed
    }

    companion object {
        val OPEN = entries.filter { !it.closed }
        val CLOSED = entries.filter { it.closed }
    }
}

/**
 * Waiting (route "loops"; server docs/notifications.md → "Open loops"):
 * `GET /api/loops` per state, `POST /api/loops/{id}/act` for Done / Tomorrow /
 * Not yet / Not followed / back to open, each optimistic (it leaves the screen
 * at once, here and on the Day) with the server's Undo. [onActed]: the server changed one.
 */
class LoopsController(private val ctx: ControllerContext, private val onActed: () -> Unit = {}) {

    private val _view = MutableStateFlow(LoopView.ON_ME)
    val view: StateFlow<LoopView> = _view.asStateFlow()

    private val _loops = MutableStateFlow<List<Loop>?>(null)
    /** The loops of the view's state: both directions of the open ones (null while the first load runs). */
    val loops: StateFlow<List<Loop>?> = _loops.asStateFlow()

    private val _counts = MutableStateFlow(LoopCounts())
    val counts: StateFlow<LoopCounts> = _counts.asStateFlow()

    private val _failed = MutableStateFlow(false)
    val failed: StateFlow<Boolean> = _failed.asStateFlow()

    private val _acted = MutableStateFlow<Set<String>>(emptySet())
    /** Closed or put off here, until every list was read again. */
    val acted: StateFlow<Set<String>> = _acted.asStateFlow()

    private val _writing = MutableStateFlow<Set<String>>(emptySet())
    /** The loops Dana writes an answer for, asked by "Suggest a reply". */
    val writing: StateFlow<Set<String>> = _writing.asStateFlow()

    private var loadJob: Job? = null
    /** Which open view to show is still Dana's to choose. */
    private var free = true
    private var focus: String? = null

    /** The screen opened, at the loop [focus] when a link named one. */
    fun open(focus: String?) {
        this.focus = focus
        free = true
        if (_view.value.closed) { _view.value = LoopView.ON_ME; _loops.value = null }
        fetch()
    }

    fun select(view: LoopView) {
        free = false
        val same = view.state == _view.value.state && _loops.value != null
        _view.value = view
        if (same) return
        _loops.value = null
        fetch()
    }

    fun fetch() {
        val v = _view.value
        loadJob?.cancel()
        loadJob = ctx.scope.launch {
            val page = ctx.load("Loops") { ctx.api.loops.list(v.state) }
            if (page == null) { _failed.value = true; return@launch }
            _failed.value = false
            _counts.value = page.counts
            if (_view.value.state != v.state) return@launch
            _loops.value = page.loops
            if (free && !v.closed) place(page.loops)
        }
    }

    /** The view with the loop a link named, else the one that holds something. */
    private fun place(open: List<Loop>) {
        val wanted = focus
        val at = open.firstOrNull { it.id == wanted }
        if (wanted != null && at == null) ctx.messages.post("That one is closed already")
        focus = null
        free = false
        _view.value = if (at?.onMe ?: (open.isEmpty() || open.any { it.onMe })) LoopView.ON_ME else LoopView.ON_THEM
    }

    /** [action]: done | dismiss | snooze | restore | keep; [minutes] for a snooze (tomorrow 08:00 without). */
    fun act(loop: Loop, action: String, minutes: Int? = null) {
        val counts = _counts.value
        val before = _loops.value
        if (action == "keep") _loops.value = before?.map { if (it.id == loop.id) it.copy(proposal = null) else it }
        else if (loop.state == "open") _acted.value += loop.id
        else _loops.value = before?.filterNot { it.id == loop.id }
        _counts.value = LoopMath.afterAct(counts, loop, action)
        ctx.scope.launch {
            try {
                val r = ctx.api.loops.act(loop.id, action, minutes)
                val undoId = r.undoId
                if (undoId != null) ctx.messages.postUndoable(r.message, onUndo = { undo(loop.id, undoId) }) else ctx.messages.post(r.message)
            } catch (e: CancellationException) {
                throw e
            } catch (e: Exception) {
                _acted.value -= loop.id
                _loops.value = before
                _counts.value = counts
                ctx.messages.post("Couldn't change it: ${e.message ?: ctx.texts.reason(e)}")
            }
            fetch()
            onActed()
            // By then the lists no longer hold it; put off, it may come back later.
            delay(SETTLED_MS)
            _acted.value -= loop.id
        }
    }

    private fun undo(id: String, undoId: String) {
        ctx.scope.launch {
            try {
                if (ctx.api.now.undo(undoId) == UndoOutcome.TOO_LATE) ctx.messages.post("Too late to undo that")
            } catch (e: CancellationException) {
                throw e
            } catch (e: Exception) {
                ctx.messages.post("Couldn't undo: ${e.message ?: ctx.texts.reason(e)}")
            }
            _acted.value -= id
            fetch()
            onActed()
        }
    }

    /** Have Dana write an answer to a question that has none. */
    fun suggest(loop: Loop) {
        if (loop.id in _writing.value) return
        _writing.value += loop.id
        ctx.scope.launch {
            try {
                (ctx.api.now.redraft(loop.cardId, loop.id) as? DraftAnswer.Answered)?.let { ctx.messages.post(it.sentence) }
            } catch (e: CancellationException) {
                throw e
            } catch (e: Exception) {
                ctx.messages.post(e.message ?: ctx.texts.reason(e))
            } finally {
                _writing.value -= loop.id
            }
            fetch()
            onActed()
        }
    }

    /** The account changed: forget the previous user's loops. */
    fun forget() {
        _loops.value = null
        _counts.value = LoopCounts()
        _acted.value = emptySet()
        _writing.value = emptySet()
        free = true
        focus = null
        _view.value = LoopView.ON_ME
    }

    private companion object {
        const val SETTLED_MS = 10_000L
    }
}

/** Pure parts of Waiting's closed views (tested). */
object LoopMath {

    /** The counts right after [action] on [loop], before the server answers. */
    fun afterAct(c: LoopCounts, loop: Loop, action: String): LoopCounts {
        val fromOpen = loop.state == "open"
        var n = when {
            loop.state == "snoozed" -> c.copy(snoozed = (c.snoozed - 1).coerceAtLeast(0))
            fromOpen && loop.onMe -> c.copy(waitingOnMe = (c.waitingOnMe - 1).coerceAtLeast(0))
            fromOpen -> c.copy(waitingOnThem = (c.waitingOnThem - 1).coerceAtLeast(0))
            loop.state == "done" -> c.copy(done = (c.done - 1).coerceAtLeast(0))
            loop.state == "dismissed" -> c.copy(dismissed = (c.dismissed - 1).coerceAtLeast(0))
            else -> c
        }
        if (fromOpen && loop.proposal != null) n = n.copy(proposals = (n.proposals - 1).coerceAtLeast(0))
        return when (action) {
            "done" -> n.copy(done = n.done + 1)
            "dismiss" -> n.copy(dismissed = n.dismissed + 1)
            "snooze" -> n.copy(snoozed = n.snoozed + 1)
            "restore", "reopen" -> if (loop.onMe) n.copy(waitingOnMe = n.waitingOnMe + 1) else n.copy(waitingOnThem = n.waitingOnThem + 1)
            // "Not done yet": it stays open, only the "done?" goes.
            "keep" -> if (loop.onMe) n.copy(waitingOnMe = n.waitingOnMe + 1) else n.copy(waitingOnThem = n.waitingOnThem + 1)
            else -> n
        }
    }

    private val CLOSED_BY = mapOf("you" to "by you", "reply" to "you replied", "call" to "you spoke", "expired" to "expired")

    /** The row's line (the web's): who · app · N calls · how long ago · due · back … · how it closed. */
    fun meta(loop: Loop, ago: (String?) -> String): String = buildList {
        if (loop.who.isNotBlank() && loop.who !in loop.title) add(loop.who)
        if (loop.app.isNotBlank()) add(loop.app)
        if (loop.count > 1) add("${loop.count} calls")
        add(ago(loop.openedAt))
        loop.deadline?.let { add("due $it") }
        if (loop.state == "snoozed") loop.snoozedUntil?.let { add("back ${untilText(it)}") }
        if (!loop.isOpen) loop.closedBy?.let { add(CLOSED_BY[it] ?: it) }
    }.filter { it.isNotBlank() }.joinToString(" · ")

    /** "tomorrow 08:00" / "Fri 08:00" / "12 Dec" for a local ISO time. */
    fun untilText(iso: String, today: java.time.LocalDate = java.time.LocalDate.now()): String {
        val t = runCatching { java.time.OffsetDateTime.parse(iso).atZoneSameInstant(java.time.ZoneId.systemDefault()).toLocalDateTime() }
            .recoverCatching { java.time.LocalDateTime.parse(iso) }.getOrNull() ?: return iso
        val hm = "%02d:%02d".format(t.hour, t.minute)
        val days = java.time.temporal.ChronoUnit.DAYS.between(today, t.toLocalDate())
        return when {
            days == 0L -> "today $hm"
            days == 1L -> "tomorrow $hm"
            days in 2..6 -> t.dayOfWeek.getDisplayName(java.time.format.TextStyle.SHORT, java.util.Locale.ENGLISH) + " $hm"
            else -> "${t.dayOfMonth} " + t.month.getDisplayName(java.time.format.TextStyle.SHORT, java.util.Locale.ENGLISH)
        }
    }
}
