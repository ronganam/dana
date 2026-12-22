package io.github.ronganam.dana.ui.viewmodels

import io.github.ronganam.dana.data.models.Loop
import io.github.ronganam.dana.data.models.LoopCounts
import io.github.ronganam.dana.data.network.UndoOutcome
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.Job
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.launch

/** The Open loops views, in the web's order and words (server `addons/phone/web/loops.js`). */
enum class LoopView(val label: String, val state: String, val direction: String?, val empty: String) {
    ON_ME("Waiting on you", "open", "waiting_on_me", "Nothing is waiting on you."),
    ON_THEM("Waiting on them", "open", "waiting_on_them", "You're not waiting on anyone."),
    SNOOZED("Snoozed", "snoozed", null, "Nothing snoozed."),
    DONE("Done", "done", null, "Nothing done yet."),
    DISMISSED("Dismissed", "dismissed", null, "Nothing dismissed.");

    fun count(c: LoopCounts): Int = when (this) {
        ON_ME -> c.waitingOnMe
        ON_THEM -> c.waitingOnThem
        SNOOZED -> c.snoozed
        DONE -> c.done
        DISMISSED -> c.dismissed
    }
}

/**
 * Open loops (Library → Open loops, route "loops"; server docs/notifications.md →
 * "Open loops"): `GET /api/loops` per view, `POST /api/loops/{id}/act` for
 * Done / Snooze / Not done yet / Dismiss / Back to open, each optimistic
 * (the row leaves the view at once) with the server's Undo.
 */
class LoopsController(private val ctx: ControllerContext) {

    private val _view = MutableStateFlow(LoopView.ON_ME)
    val view: StateFlow<LoopView> = _view.asStateFlow()

    private val _loops = MutableStateFlow<List<Loop>?>(null)
    /** The open view's loops (null while the first load runs). */
    val loops: StateFlow<List<Loop>?> = _loops.asStateFlow()

    private val _counts = MutableStateFlow(LoopCounts())
    val counts: StateFlow<LoopCounts> = _counts.asStateFlow()

    private val _failed = MutableStateFlow(false)
    val failed: StateFlow<Boolean> = _failed.asStateFlow()

    private var loadJob: Job? = null
    private var picked = false

    /** Show [view] (the first open picks "Waiting on them" when nothing waits on the user). */
    fun select(view: LoopView) {
        picked = true
        if (_view.value == view && _loops.value != null) return
        _view.value = view
        _loops.value = null
        fetch()
    }

    fun fetch() {
        val v = _view.value
        loadJob?.cancel()
        loadJob = ctx.scope.launch {
            val page = ctx.load("Loops") { ctx.api.loops.list(v.state, v.direction) }
            if (page == null) { _failed.value = true; return@launch }
            _failed.value = false
            _counts.value = page.counts
            if (!picked && v == LoopView.ON_ME && page.loops.isEmpty() && page.counts.waitingOnThem > 0) {
                picked = true
                _view.value = LoopView.ON_THEM
                fetch()
                return@launch
            }
            if (_view.value == v) _loops.value = page.loops
        }
    }

    /** [action]: done | dismiss | snooze | restore | keep; [minutes] for a snooze (tomorrow 08:00 without). */
    fun act(loop: Loop, action: String, minutes: Int? = null) {
        val before = _loops.value
        val counts = _counts.value
        _loops.value = before?.filterNot { it.id == loop.id }
        _counts.value = LoopMath.afterAct(counts, loop, action)
        ctx.scope.launch {
            try {
                val r = ctx.api.loops.act(loop.id, action, minutes)
                val undoId = r.undoId
                if (undoId != null) ctx.messages.postUndoable(r.message, onUndo = { undo(undoId) }) else ctx.messages.post(r.message)
            } catch (e: CancellationException) {
                throw e
            } catch (e: Exception) {
                _loops.value = before
                _counts.value = counts
                ctx.messages.post("Couldn't change it: ${e.message ?: ctx.texts.reason(e)}")
            }
            fetch()
        }
    }

    private fun undo(undoId: String) {
        ctx.scope.launch {
            try {
                if (ctx.api.now.undo(undoId) == UndoOutcome.TOO_LATE) ctx.messages.post("Too late to undo that")
            } catch (e: CancellationException) {
                throw e
            } catch (e: Exception) {
                ctx.messages.post("Couldn't undo: ${e.message ?: ctx.texts.reason(e)}")
            }
            fetch()
        }
    }

    /** The account changed: forget the previous user's loops. */
    fun forget() {
        _loops.value = null
        _counts.value = LoopCounts()
        picked = false
        _view.value = LoopView.ON_ME
    }
}

/** Pure parts of the Loops screen (tested). */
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

    /** A row's one visible action: Done for an open (or snoozed) loop, Restore for a closed one (the web's pill). */
    fun primary(loop: Loop): Pair<String, String> = if (loop.isOpen) "done" to "Done" else "restore" to "Restore"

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
