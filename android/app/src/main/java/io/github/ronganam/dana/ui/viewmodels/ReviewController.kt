package io.github.ronganam.dana.ui.viewmodels

import io.github.ronganam.dana.data.models.Briefing
import io.github.ronganam.dana.data.models.CallSuggestion
import io.github.ronganam.dana.data.models.MorningBriefing
import io.github.ronganam.dana.data.models.ReviewItem
import io.github.ronganam.dana.data.models.ReviewOutcome
import io.github.ronganam.dana.data.models.WeeklyReview
import io.github.ronganam.dana.data.network.UndoOutcome
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.launch
import java.time.LocalDate

/**
 * The two "moments": the weekly review (Saturday evening; `GET /api/review/latest`,
 * apply / dismiss, undo a change) and today's briefing (the Morning page, `GET /api/briefing/today`,
 * with the pending suggestions it can accept or dismiss in place).
 */
class ReviewController(private val ctx: ControllerContext, private val today: () -> LocalDate = { LocalDate.now() }) {

    private val _review = MutableStateFlow<WeeklyReview?>(null)
    val review: StateFlow<WeeklyReview?> = _review.asStateFlow()

    /** The items as the user edits them (action / date / group / enabled). */
    private val _items = MutableStateFlow<List<ReviewItem>>(emptyList())
    val items: StateFlow<List<ReviewItem>> = _items.asStateFlow()

    private val _loading = MutableStateFlow(false)
    val loading: StateFlow<Boolean> = _loading.asStateFlow()

    /** The latest review answered at least once (null = not known yet, so no "no review yet" flash). */
    private val _loaded = MutableStateFlow(false)
    val loaded: StateFlow<Boolean> = _loaded.asStateFlow()

    private val _busy = MutableStateFlow(false)
    val busy: StateFlow<Boolean> = _busy.asStateFlow()

    private val _briefing = MutableStateFlow<Briefing?>(null)
    val briefing: StateFlow<Briefing?> = _briefing.asStateFlow()

    fun fetch() {
        ctx.scope.launch {
            _loading.value = true
            try {
                val r = ctx.load("Review") { ctx.api.people.latestReview() }
                // A failed load (null from ctx.load after an error) keeps what is shown.
                if (r != null || !_loaded.value) setReview(r)
                _loaded.value = true
            } finally {
                _loading.value = false
            }
        }
    }

    fun fetchBriefing() {
        ctx.scope.launch {
            ctx.load("Briefing") { ctx.api.people.briefingToday() }?.let { _briefing.value = it }
        }
    }

    /** Show [r] (the loaded review; the debug preview's fixture). */
    internal fun setReview(r: WeeklyReview?) {
        _loaded.value = true
        _review.value = r
        _items.value = r?.items.orEmpty().map { startDate(it) }
    }

    /**
     * A dated choice needs a date in the future: a "new date" proposal for an
     * overdue item often still carries the old one, so it starts at tomorrow;
     * a snooze starts two weeks out (the server's default).
     */
    private fun startDate(it: ReviewItem, previous: ReviewItem? = null): ReviewItem {
        if (it.action !in ReviewItem.DATED) return it
        val tomorrow = today().plusDays(1).toString()
        val current = it.dueDate?.take(10)
        return when {
            it.action == "snooze" && (current == null || current < tomorrow || current == previous?.dueDate?.take(10)) ->
                it.copy(dueDate = today().plusDays(SNOOZE_DAYS).toString())
            current == null || current < tomorrow -> it.copy(dueDate = tomorrow)
            else -> it
        }
    }

    fun edit(ref: String, change: (ReviewItem) -> ReviewItem) {
        _items.value = _items.value.map { if (it.ref == ref) change(it) else it }
    }

    /** Answer a proposal that waits for a yes: what Dana proposed, or leave it as it is. */
    fun decide(ref: String, yes: Boolean) {
        val proposed = _review.value?.items?.firstOrNull { it.ref == ref } ?: return
        edit(ref) { old -> if (yes) startDate(proposed.copy(enabled = true)) else old.copy(action = "keep", enabled = false) }
    }

    /** Ask again (the proposal as it came). */
    fun reopen(ref: String) {
        val proposed = _review.value?.items?.firstOrNull { it.ref == ref } ?: return
        edit(ref) { startDate(proposed.copy(enabled = false)) }
    }

    /** Tick or untick a proposal (an item proposed as "keep" has nothing to apply: ticking it does nothing). */
    fun toggle(ref: String) = edit(ref) { if (it.action == "keep") it else it.copy(enabled = !it.enabled) }

    /** Choose what to do with an item: a real change ticks it, "keep" unticks it; dated choices get a start date, "move_group" a group. */
    fun choose(ref: String, action: String) {
        val groups = _review.value?.groups.orEmpty()
        edit(ref) { old ->
            val next = old.copy(
                action = action, enabled = action != "keep",
                group = if (action == "move_group") old.group?.takeIf { it in groups && it != originalGroup(ref) } ?: groups.firstOrNull { it != originalGroup(ref) } else old.group
            )
            startDate(next, previous = old.takeIf { it.action != action })
        }
    }

    fun setDate(ref: String, date: LocalDate) = edit(ref) { it.copy(dueDate = date.toString(), enabled = it.action != "keep") }

    fun setGroup(ref: String, group: String) = edit(ref) { it.copy(group = group, enabled = true) }

    /** Tick (or untick) every proposal of [refs] (a section) that has a change to make. */
    fun setMany(refs: Set<String>, enabled: Boolean) {
        _items.value = _items.value.map { if (it.ref in refs && it.action != "keep") it.copy(enabled = enabled) else it }
    }

    private fun originalGroup(ref: String): String? = _review.value?.items?.firstOrNull { it.ref == ref }?.group

    fun generate() {
        ctx.scope.launch {
            _busy.value = true
            try {
                val r = ctx.load("ReviewGenerate") { ctx.api.people.generateReview() }
                if (r == null) ctx.messages.post("Couldn't make the review. Check the connection, then try again.") else setReview(r)
                _loaded.value = true
            } finally {
                _busy.value = false
            }
        }
    }

    /** Apply the ticked changes; the review then reads as applied, with what was done ([WeeklyReview.result]). */
    fun apply(onDone: () -> Unit = {}) {
        val r = _review.value ?: return
        ctx.scope.launch {
            _busy.value = true
            try {
                val res = ctx.load("ReviewApply") { ctx.api.people.applyReview(r.id, _items.value) }
                val done = res?.getOrNull()
                if (done == null) {
                    ctx.messages.post("Couldn't apply the review" + (res?.exceptionOrNull()?.message?.let { ": $it" } ?: ". Check the connection, then try again."))
                } else {
                    // Show the finished state at once from the answer; the reload confirms it.
                    _review.value = r.copy(status = "applied", result = done)
                    // Keep the result the apply answered: only it carries each change's undo.
                    ctx.load("Review") { ctx.api.people.latestReview() }?.takeIf { it.id == r.id }?.let { _review.value = it.copy(result = done) }
                    onDone()
                }
            } finally {
                _busy.value = false
            }
        }
    }

    private val _undone = MutableStateFlow<Set<String>>(emptySet())
    /** The applied changes (refs) taken back on the finished page. */
    val undone: StateFlow<Set<String>> = _undone.asStateFlow()

    /** Take back one applied change. */
    fun undoChange(o: ReviewOutcome) {
        val id = o.undoId ?: return
        ctx.scope.launch {
            try {
                if (ctx.api.now.undo(id) == UndoOutcome.DONE) _undone.value += o.ref
                else ctx.messages.post("It's too late to undo this here.")
            } catch (e: kotlinx.coroutines.CancellationException) {
                throw e
            } catch (e: Exception) {
                ctx.messages.post("Couldn't undo it: ${ctx.texts.reason(e)}")
            }
        }
    }

    /** Skip this week: the review reads as skipped (and a new one can be made). */
    fun dismiss() {
        val r = _review.value ?: return
        ctx.action("Couldn't skip the review") {
            ctx.api.people.dismissReview(r.id).also { if (it) _review.value = r.copy(status = "dismissed") }
        }
    }

    // --- Today's briefing (the Morning page) ---

    private val _day = MutableStateFlow<MorningBriefing?>(null)
    /** The briefing the Morning page shows (the edition it asked for). */
    val day: StateFlow<MorningBriefing?> = _day.asStateFlow()

    private val _dayLoaded = MutableStateFlow(false)
    val dayLoaded: StateFlow<Boolean> = _dayLoaded.asStateFlow()

    private val _dayFailed = MutableStateFlow(false)
    val dayFailed: StateFlow<Boolean> = _dayFailed.asStateFlow()

    private val _making = MutableStateFlow(false)
    /** "Make today's briefing" is running (the server builds it: a few seconds). */
    val making: StateFlow<Boolean> = _making.asStateFlow()

    private val _suggestions = MutableStateFlow<List<CallSuggestion>>(emptyList())
    /** The suggestions waiting now (any source), for Accept / Dismiss on the page. */
    val suggestions: StateFlow<List<CallSuggestion>> = _suggestions.asStateFlow()

    /** Load [edition] (`morning` / `evening`); [generate] makes the morning's when there's none yet. */
    fun loadDay(edition: String = "morning", generate: Boolean = false) {
        ctx.scope.launch {
            if (generate) _making.value = true
            try {
                val got = try {
                    Result.success(ctx.api.people.briefingDay(edition, generate))
                } catch (e: kotlinx.coroutines.CancellationException) {
                    throw e
                } catch (e: Exception) {
                    Result.failure(e)
                }
                _dayFailed.value = got.isFailure
                if (got.isSuccess) {
                    _day.value = got.getOrNull()
                    _dayLoaded.value = true
                    if (got.getOrNull() != null) refreshDay(edition)
                    if (generate && got.getOrNull() == null) ctx.messages.post("Dana couldn't make today's briefing. Try again in a minute.")
                } else if (generate) ctx.messages.post("Couldn't reach Dana. Check the connection, then try again.")
            } finally {
                _making.value = false
            }
        }
        loadSuggestions()
    }

    /** The briefing's sections as they are now, quietly: without them the stored ones stay. */
    private fun refreshDay(edition: String) {
        val before = _handled.value
        ctx.scope.launch {
            val live = ctx.load("BriefingLive") { ctx.api.people.briefingDay(edition, live = true) } ?: return@launch
            if (_day.value?.edition == edition && _day.value?.date == live.date) {
                _day.value = live
                // The server knows by now about what was finished before this read.
                _handled.value -= before
            }
        }
    }

    private val _handled = MutableStateFlow<Set<String>>(emptySet())
    /** What was finished on the Morning page (`tasks/<id>`, `loops/<id>`): the rows stay, marked done. */
    val handled: StateFlow<Set<String>> = _handled.asStateFlow()

    /** How to take back each of [handled]. */
    private val undos = mutableMapOf<String, () -> Unit>()

    /** Take back what was finished on the page ([ref] of a row). */
    fun undoFinished(ref: String) { undos.remove(ref)?.invoke() ?: ctx.messages.post("It's too late to undo this here.") }

    private fun finished(ref: String, title: String, undo: () -> Unit) {
        undos[ref] = undo
        ctx.messages.postUndoable("Done: ${io.github.ronganam.dana.ui.components.quoted(title)}", onUndo = { undos.remove(ref)?.invoke() })
    }

    fun finishTask(id: String, title: String, tasks: TasksController) {
        val ref = "tasks/$id"
        _handled.value += ref
        tasks.setDone(id, true, undoable = false)
        finished(ref, title) {
            _handled.value -= ref
            tasks.setDone(id, false, undoable = false)
        }
    }

    fun finishLoop(id: String, title: String) {
        val ref = "loops/$id"
        _handled.value += ref
        ctx.scope.launch {
            try {
                val undo = ctx.api.loops.act(id, "done").undoId ?: return@launch
                finished(ref, title) {
                    ctx.action("Couldn't undo") { (ctx.api.now.undo(undo) == UndoOutcome.DONE).also { if (it) _handled.value -= ref } }
                }
            } catch (e: kotlinx.coroutines.CancellationException) {
                throw e
            } catch (e: Exception) {
                _handled.value -= ref
                ctx.messages.post("Couldn't close it: ${ctx.texts.reason(e)}")
            }
        }
    }

    private fun loadSuggestions() {
        ctx.scope.launch {
            ctx.load("BriefSuggestions") { ctx.api.calls.suggestions("pending", "all") }?.let { _suggestions.value = it }
        }
    }

    fun acceptSuggestion(s: CallSuggestion) {
        _suggestions.value = _suggestions.value.filter { it.id != s.id }
        ctx.scope.launch {
            try {
                ctx.api.calls.accept(s.id)
                ctx.messages.post(if (s.kind == "event") "Added to your calendar" else "Added as a reminder")
            } catch (e: kotlinx.coroutines.CancellationException) {
                throw e
            } catch (e: Exception) {
                ctx.messages.post("Couldn't add it: ${ctx.texts.reason(e)}")
                loadSuggestions()
            }
        }
    }

    fun dismissSuggestion(s: CallSuggestion) {
        _suggestions.value = _suggestions.value.filter { it.id != s.id }
        ctx.action("Couldn't dismiss it") { ctx.api.calls.dismiss(s.id).also { if (!it) loadSuggestions() } }
    }

    companion object {
        /** How long a snooze keeps an item out of the reviews by default (the server's `SNOOZE_DAYS`). */
        const val SNOOZE_DAYS = 14L
    }
}
