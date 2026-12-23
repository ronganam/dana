package io.github.ronganam.dana.ui.viewmodels

import io.github.ronganam.dana.data.models.AddonScreen
import io.github.ronganam.dana.data.models.AddonScreenEntry
import io.github.ronganam.dana.data.models.NavPage
import io.github.ronganam.dana.data.models.ScreenAction
import io.github.ronganam.dana.data.models.ScreenInput
import io.github.ronganam.dana.data.models.ScreenRef
import io.github.ronganam.dana.data.network.ApiException
import io.github.ronganam.dana.data.network.UndoOutcome
import io.github.ronganam.dana.data.screens.ScreenActAnswer
import io.github.ronganam.dana.data.screens.ScreenCache
import io.github.ronganam.dana.data.screens.ScreenForms
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.Job
import kotlinx.coroutines.withContext
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.launch

/**
 * The screen on top of the stack: what it is, what it shows (null while loading), why it failed.
 * [kept]: [screen] is this same screen's recent answer (kept, or the one just shown), drawn as it is
 * and usable while the fresh one comes, not dimmed like another question's answer.
 */
data class AddonScreenState(
    val ref: ScreenRef,
    val screen: AddonScreen? = null,
    val loading: Boolean = true,
    val error: String? = null,
    val kept: Boolean = false
)

/** A question to ask before an action runs (its `confirm`, or a tool asking first). [follow]: how its link opens. */
data class ScreenConfirm(
    val question: String, val addon: String, val action: ScreenAction, val inputs: List<ScreenInput>, val values: Map<String, String>,
    val destructive: Boolean, val follow: (path: String) -> Unit = {}
)

/**
 * Add-on screens (Library → an add-on's screen; server `docs/screens.md`): the
 * user's list (`GET /api/screens`), a stack of opened screens (a row's `open`
 * pushes one, Back pops), pressing an action — its `confirm` asked first, the
 * answer's message with Undo, then its next screen or this one drawn again.
 * Nothing here knows any add-on.
 *
 * Snappy: a screen opens at once with its last answer ([cache], for the
 * signed-in [user]) while the fresh one comes, and Library's list fetches each
 * screen ahead, so the first look is already current.
 */
class AddonScreensController(
    private val ctx: ControllerContext,
    private val cache: ScreenCache = ScreenCache(null),
    private val user: () -> String = { "" }
) {

    private val _entries = MutableStateFlow<List<AddonScreenEntry>>(emptyList())
    /** The screens in the user's navigation, in order (Library lists them). */
    val entries: StateFlow<List<AddonScreenEntry>> = _entries.asStateFlow()

    private val _pages = MutableStateFlow<List<NavPage>>(emptyList())
    /** The web app's pages in its navigation: their order and few words, which the Library's own rows take (`LibraryPlaces`). */
    val pages: StateFlow<List<NavPage>> = _pages.asStateFlow()

    private val _stack = MutableStateFlow<List<AddonScreenState>>(emptyList())
    /** The opened screens, the shown one last (empty: none). */
    val stack: StateFlow<List<AddonScreenState>> = _stack.asStateFlow()

    private val _confirm = MutableStateFlow<ScreenConfirm?>(null)
    val confirm: StateFlow<ScreenConfirm?> = _confirm.asStateFlow()

    private val _busy = MutableStateFlow(false)
    /** An action is on its way (its button waits). */
    val busy: StateFlow<Boolean> = _busy.asStateFlow()

    private val _done = MutableStateFlow(0)
    /** Counts the actions that went through: a form starts over after its submit worked. */
    val done: StateFlow<Int> = _done.asStateFlow()

    private var loadJob: Job? = null

    fun fetchEntries() {
        ctx.scope.launch { ctx.load("AddonPages") { ctx.api.screens.pages() }?.let { _pages.value = it } }
        ctx.scope.launch {
            val list = ctx.load("AddonScreens") { ctx.api.screens.list() } ?: return@launch
            _entries.value = list
            // Each screen ahead (unless just read): opening one then shows a current answer at once.
            for (e in list) {
                val ref = ScreenRef(e.addon, e.id)
                val kept = cache.get(user(), ref)
                if (kept != null && System.currentTimeMillis() - kept.savedAt < AHEAD_MS) continue
                launch { runCatching { fetch(ref) } }
            }
        }
    }

    /** What [open] was last asked for: a fold or a filter keeps the screens opened from it. */
    private var asked: ScreenRef? = null

    /** The Library shows [ref] (its row, a link): opened, unless it is what is open already. */
    fun show(ref: ScreenRef) {
        if (ref != asked || _stack.value.isEmpty()) open(ref)
    }

    /** Open [ref] as the only screen (from Library). */
    fun open(ref: ScreenRef) {
        asked = ref
        _stack.value = listOf(stateFor(ref, null))
        load(ref)
    }

    /** Show [ref] over the current one (a row's open, an answer's next screen); the same screen is replaced. */
    fun push(ref: ScreenRef) {
        val top = _stack.value.lastOrNull()
        _stack.value = if (top != null && top.ref.addon == ref.addon && top.ref.id == ref.id) _stack.value.dropLast(1) + stateFor(ref, top.screen)
        else _stack.value + stateFor(ref, null)
        load(ref)
    }

    /** [ref] about to load: its kept answer when there is a recent one (drawn as it is), else [shown] (dimmed). */
    private fun stateFor(ref: ScreenRef, shown: AddonScreen?): AddonScreenState {
        val kept = cache.get(user(), ref)
        val fresh = kept != null && System.currentTimeMillis() - kept.savedAt < KEPT_FRESH_MS
        return AddonScreenState(ref, kept?.screen ?: shown, kept = fresh)
    }

    /** Read [ref] from the server and keep its answer. */
    private suspend fun fetch(ref: ScreenRef): AddonScreen {
        val (screen, json) = ctx.api.screens.screenWithJson(ref)
        val who = user()
        withContext(Dispatchers.IO) { cache.put(who, ref, screen, json) }
        return screen
    }

    /** The account or the server changed: the kept answers were someone else's. */
    fun forget() {
        close()
        _entries.value = emptyList()
        _pages.value = emptyList()
        ctx.scope.launch(Dispatchers.IO) { cache.clear() }
    }

    /** The shown screen's filters changed: show it again with their [values] (Back still goes one level up). */
    fun applyFilters(inputs: List<ScreenInput>, values: Map<String, String>) {
        val top = _stack.value.lastOrNull() ?: return
        val next = ScreenForms.filtered(top.ref, inputs, values)
        if (next != top.ref) push(next)
    }

    /** Back one screen; false when there was none to go back to. */
    fun back(): Boolean {
        if (_stack.value.size <= 1) return false
        _stack.value = _stack.value.dropLast(1)
        // The screen below is drawn as it was, usable, while it reads again.
        _stack.value.lastOrNull()?.let { below ->
            update(below.ref) { it.copy(loading = true, error = null, kept = it.screen != null) }
            load(below.ref, quiet = true)
        }
        return true
    }

    fun close() {
        loadJob?.cancel()
        _stack.value = emptyList()
    }

    /** Read the shown screen again (its refresh, after an action). */
    fun reload() {
        _stack.value.lastOrNull()?.let { load(it.ref, quiet = true) }
    }

    private fun load(ref: ScreenRef, quiet: Boolean = false) {
        loadJob?.cancel()
        if (!quiet) update(ref) { it.copy(loading = true, error = null) }
        loadJob = ctx.scope.launch {
            try {
                val screen = fetch(ref)
                update(ref) { it.copy(screen = screen, loading = false, error = null, kept = false) }
            } catch (e: CancellationException) {
                throw e
            } catch (e: ApiException) {
                // A screen opened from another that is gone now (a plant forgotten): back to the one before.
                if (e.code == 404 && _stack.value.size > 1 && _stack.value.last().ref == ref) {
                    _stack.value = _stack.value.dropLast(1)
                    _stack.value.lastOrNull()?.let { load(it.ref, quiet = true) }
                } else failed(ref, if (e.code == 502) "This add-on's screen couldn't be drawn." else e.message, quiet)
            } catch (e: Exception) {
                failed(ref, ctx.texts.reason(e), quiet)
            }
        }
    }

    /** Reading [ref] failed: over an answer already shown, said once (not on every quiet refresh). */
    private fun failed(ref: ScreenRef, reason: String?, quiet: Boolean) {
        val shown = _stack.value.lastOrNull { it.ref == ref }?.screen != null
        update(ref) { it.copy(loading = false, error = reason) }
        if (shown && !quiet) ctx.messages.post("Couldn't refresh: ${reason ?: "no answer"}")
    }

    private fun update(ref: ScreenRef, change: (AddonScreenState) -> AddonScreenState) {
        _stack.value = _stack.value.map { if (it.ref == ref) change(it) else it }
    }

    /**
     * [action] pressed on the shown screen of [addon] (a form's submit with its
     * [inputs] and [values]). An `open` shows the next screen, and so does a
     * `link` to one (Back returns here); a link anywhere else in the app is
     * [follow]ed. Anything with a question waits for [answer].
     */
    fun press(
        addon: String, action: ScreenAction, inputs: List<ScreenInput> = emptyList(), values: Map<String, String> = emptyMap(),
        follow: (path: String) -> Unit = {}
    ) {
        val missing = ScreenForms.missing(inputs, values)
        if (missing.isNotEmpty()) {
            ctx.messages.post("Fill in ${missing.joinToString(", ")}")
            return
        }
        if (action.confirm.isNotBlank()) {
            _confirm.value = ScreenConfirm(action.confirm, addon, action, inputs, values, action.destructive, follow)
            return
        }
        go(addon, action, inputs, values, follow, confirmed = false)
    }

    /** A screen or a place it opens is opened; anything else is done on the server. */
    private fun go(addon: String, action: ScreenAction, inputs: List<ScreenInput>, values: Map<String, String>, follow: (String) -> Unit, confirmed: Boolean) {
        val path = action.path
        val next = ScreenForms.openFor(addon, action, inputs, values) ?: path?.let(ScreenForms::refOf)
        when {
            next != null -> push(next)
            path != null -> follow(path)
            else -> run(addon, action, inputs, values, confirmed)
        }
    }

    /** The question was answered: Yes runs it. */
    fun answer(yes: Boolean) {
        val c = _confirm.value ?: return
        _confirm.value = null
        if (yes) go(c.addon, c.action, c.inputs, c.values, c.follow, confirmed = true)
    }

    private fun run(addon: String, action: ScreenAction, inputs: List<ScreenInput>, values: Map<String, String>, confirmed: Boolean) {
        if (_busy.value) return
        _busy.value = true
        ctx.action("Couldn't ${action.label.lowercase()}") {
            try {
                when (val a = ctx.api.screens.act(addon, action, ScreenForms.argsFor(action, inputs, values), confirmed)) {
                    is ScreenActAnswer.Confirm ->
                        _confirm.value = ScreenConfirm(a.question, addon, action, inputs, values, true)
                    is ScreenActAnswer.Refused -> ctx.messages.post(a.message)
                    is ScreenActAnswer.Done -> {
                        val r = a.result
                        _done.value += 1
                        say(r.message.ifBlank { "Done" }, r.undoId)
                        val next = r.open
                        if (next != null && next.screen.isNotBlank()) push(ScreenRef(addon, next.screen, next.params)) else reload()
                    }
                }
                true
            } finally {
                _busy.value = false
            }
        }
    }

    companion object {
        /** A kept answer younger than this is drawn as it is (usable) while the fresh one comes; older, dimmed. */
        const val KEPT_FRESH_MS = 15 * 60 * 1000L
        /** Library's list fetches a screen ahead unless its kept answer is younger than this. */
        const val AHEAD_MS = 45 * 1000L
    }

    private fun say(message: String, undoId: String?) {
        if (undoId == null) {
            ctx.messages.post(message)
            return
        }
        ctx.messages.postUndoable(message, onUndo = {
            ctx.action("Couldn't undo") {
                if (ctx.api.now.undo(undoId) == UndoOutcome.TOO_LATE) ctx.messages.post("Too late to undo that")
                reload()
                true
            }
        })
    }
}
