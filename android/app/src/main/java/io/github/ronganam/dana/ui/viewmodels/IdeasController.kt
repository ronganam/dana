package io.github.ronganam.dana.ui.viewmodels

import android.util.Log
import androidx.compose.runtime.mutableStateMapOf
import io.github.ronganam.dana.data.models.ActResult
import io.github.ronganam.dana.data.models.Idea
import io.github.ronganam.dana.data.models.IdeaReason
import io.github.ronganam.dana.data.models.IdeasAnswer
import io.github.ronganam.dana.data.models.LineIdeas
import io.github.ronganam.dana.data.network.ApiException
import io.github.ronganam.dana.data.network.IdeasApi
import io.github.ronganam.dana.data.network.UndoOutcome
import io.github.ronganam.dana.ui.screens.ideas.IdeaAfter
import io.github.ronganam.dana.ui.screens.ideas.IdeaEdit
import io.github.ronganam.dana.ui.screens.ideas.IdeaModel
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.Job
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.launch
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.put
import java.io.IOException
import java.net.ConnectException
import java.net.UnknownHostException

/**
 * What Dana suggests (server docs/looks.md): the day's ideas (with every read of the day, [arrived]) and the page's
 * whole list ([load]). What the user typed, the step they chose and the idea they opened live here, not in the screen,
 * so a refresh, a rotation or a fold never lose a word. A step is done once, by its button, exactly as shown.
 */
class IdeasController(
    private val ctx: ControllerContext,
    /** Every idea on screen was looked at (their notification goes). */
    private val onSeen: (ids: List<String>) -> Unit,
    private val onChanged: () -> Unit
) {

    private val _line = MutableStateFlow(LineIdeas())
    /** Those shown now, without what was just answered here. */
    val line: StateFlow<LineIdeas> = _line.asStateFlow()

    private val _all = MutableStateFlow<IdeasAnswer?>(null)
    /** What was put off, what became of the last ones, and when Dana looked; null until the page was read. */
    val all: StateFlow<IdeasAnswer?> = _all.asStateFlow()

    private val _failed = MutableStateFlow(false)
    val failed: StateFlow<Boolean> = _failed.asStateFlow()

    private val _open = MutableStateFlow<String?>(null)
    /** The idea the user opened; null: the first is. */
    val open: StateFlow<String?> = _open.asStateFlow()

    private val _after = MutableStateFlow<IdeaAfter?>(null)
    /** The idea just refused, still in its place with its Undo and the reasons. */
    val after: StateFlow<IdeaAfter?> = _after.asStateFlow()

    private val _starting = MutableStateFlow(false)
    /** "Look now" was tapped and the server has not said yet that she looks. */
    val starting: StateFlow<Boolean> = _starting.asStateFlow()

    /** By idea. Snapshot state, so the field sees its own typing at once. */
    private val edits = mutableStateMapOf<String, IdeaEdit>()
    fun edit(id: String): IdeaEdit? = edits[id]

    /** Answered here: gone from the page until the server's list goes without them. */
    private val answered = mutableSetOf<String>()
    private val told = mutableSetOf<String>()
    private var served = LineIdeas()
    private var watching: Job? = null
    private var afterGoes: Job? = null

    /** The account changed. */
    fun forget() {
        edits.clear(); answered.clear(); told.clear()
        served = LineIdeas()
        _all.value = null; _open.value = null; _after.value = null
        publish()
    }

    /** The ideas as the server has them now (null: none). */
    fun arrived(ideas: LineIdeas?) {
        served = ideas ?: LineIdeas()
        val there = served.items.mapTo(mutableSetOf()) { it.id }
        // One that is no longer listed is settled; if it comes back it is shown.
        answered.retainAll(there)
        publish()
    }

    private fun publish() {
        val items = served.items.filter { it.id !in answered }.map { if (it.id in told) it.copy(isNew = false) else it }
        _line.value = served.copy(count = items.size, new = items.count { it.isNew }, items = items)
    }

    suspend fun load() {
        try {
            val a = ctx.api.ideas.all()
            _all.value = a
            _failed.value = false
            arrived(a.shown)
        } catch (e: CancellationException) {
            throw e
        } catch (e: Exception) {
            Log.w(TAG, "Load failed: $e")
            _failed.value = true
        }
    }

    /** The page is on screen: read it whole, and again while Dana looks. */
    fun startPolling() {
        if (watching?.isActive == true) return
        watching = ctx.scope.launch {
            load()
            while (true) {
                delay(if (_all.value?.running == true) LOOKING_MS else POLL_MS)
                load()
            }
        }
    }

    fun stopPolling() {
        watching?.cancel()
        watching = null
    }

    fun openIdea(id: String?) { _open.value = id }

    /** They were on screen for a moment. */
    fun seen(ids: List<String>) {
        onSeen(ids)
        val news = served.items.filter { it.isNew && it.id in ids && it.id !in told }.map { it.id }
        if (news.isEmpty()) return
        told += news
        publish()
        ctx.scope.launch {
            try {
                ctx.api.ideas.seen(news)
            } catch (e: CancellationException) {
                throw e
            } catch (e: Exception) {
                // Told again the next time the page shows.
                Log.w(TAG, "Seen failed: $e")
                told -= news.toSet()
            }
        }
    }

    // --- One idea -------------------------------------------------------------------------------

    fun choose(idea: Idea, step: Int) {
        val e = edits[idea.id]
        if (e?.busy != true) edits[idea.id] = (e ?: IdeaEdit()).copy(step = step, failed = "")
    }

    fun type(idea: Idea, text: String) {
        val e = edits[idea.id]
        if (e?.busy != true) edits[idea.id] = IdeaModel.typed(idea, e, text)
        // Being written in, it stays open whatever a refresh puts first.
        _open.value = idea.id
    }

    /** Do the step on screen, once, exactly as shown. */
    fun doStep(idea: Idea) {
        val e = edits[idea.id]
        if (!IdeaModel.canDo(idea, e)) return
        val step = IdeaModel.index(idea, e)
        val sends = idea.steps[step].sends
        act(idea, "do", IdeasApi.doArgs(step, IdeaModel.text(idea, e)?.trim(), SURFACE), unsure = if (sends) "It may have been sent. Look in the chat first." else "It may have been done.") { r ->
            announce(idea, r)
        }
    }

    fun later(idea: Idea, until: String) = act(idea, "later", buildJsonObject { put("until", until) }) { announce(idea, it) }

    /** "No", and after it perhaps why ([why] null: just no). */
    fun no(idea: Idea, why: IdeaReason? = null) {
        val before = _after.value?.takeIf { it.idea.id == idea.id }
        val at = before?.at ?: _line.value.items.indexOfFirst { it.id == idea.id }.coerceAtLeast(0)
        act(idea, "no", buildJsonObject { why?.let { put("reason", it.reason) } }) { r ->
            _after.value = IdeaAfter(idea, at, r.message, r.undoId ?: before?.undoId, answered = why != null)
            afterGoes?.cancel()
            afterGoes = ctx.scope.launch { delay(AFTER_MS); _after.value = null }
        }
    }

    /** Take the "No" back. */
    fun undoNo() {
        val a = _after.value ?: return
        val id = a.undoId ?: return
        _after.value = null
        undo(a.idea, id)
    }

    /** Show one that was put off, refused or passed again. */
    fun reopen(idea: Idea) = act(idea, "open", JsonObject(emptyMap()), leaves = false) { r ->
        _open.value = idea.id
        answered -= idea.id
        ctx.messages.post(r.message)
    }

    /** A chat about it, where what was prepared can be changed and done; [open] gets the conversation. */
    fun talk(idea: Idea, open: (sessionId: String) -> Unit) {
        ctx.action("Couldn't open a chat about it") { open(ctx.api.conversations.about("idea", idea.id)); true }
    }

    fun lookNow() {
        if (_starting.value || _all.value?.running == true) return
        _starting.value = true
        ctx.scope.launch {
            try {
                ctx.api.ideas.lookNow()
                load()
                // The page polls slowly until it knows she looks.
                if (watching?.isActive == true) { stopPolling(); startPolling() }
            } catch (e: CancellationException) {
                throw e
            } catch (e: Exception) {
                ctx.messages.post(words(e))
            } finally {
                _starting.value = false
            }
        }
    }

    // --- Asking the server ------------------------------------------------------------------------

    private fun act(idea: Idea, action: String, args: JsonObject, unsure: String = "", leaves: Boolean = true, done: (ActResult) -> Unit) {
        val before = edits[idea.id]
        if (before?.busy == true) return
        edits[idea.id] = (before ?: IdeaEdit()).copy(busy = true, failed = "")
        ctx.scope.launch {
            try {
                val r = ctx.api.ideas.act(idea.id, action, args)
                edits[idea.id] = (before ?: IdeaEdit()).copy(busy = false, failed = "")
                if (leaves) {
                    answered += idea.id
                    // The next one opens in its place.
                    if (_open.value == idea.id) _open.value = null
                    if (_after.value?.idea?.id != idea.id) _after.value = null
                }
                done(r)
            } catch (e: CancellationException) {
                throw e
            } catch (e: Exception) {
                Log.w(TAG, "$action failed: $e")
                val late = e is IOException && e !is ConnectException && e !is UnknownHostException
                val why = if (late && unsure.isNotEmpty()) "Dana did not answer. $unsure" else words(e)
                // One that is not open on the page has no place of its own to say it.
                edits[idea.id] = (before ?: IdeaEdit()).copy(busy = false, failed = why.takeIf { leaves }.orEmpty())
                if (leaves) _open.value = idea.id else ctx.messages.post(why)
            }
            publish()
            load()
            onChanged()
        }
    }

    private fun announce(idea: Idea, r: ActResult) {
        val id = r.undoId
        if (id == null) ctx.messages.post(r.message) else ctx.messages.postUndoable(r.message, onUndo = { undo(idea, id) })
    }

    private fun undo(idea: Idea, undoId: String) {
        ctx.scope.launch {
            try {
                when (ctx.api.now.undo(undoId)) {
                    UndoOutcome.DONE -> { answered -= idea.id; _open.value = idea.id }
                    UndoOutcome.TOO_LATE -> ctx.messages.post("Too late to undo that")
                }
            } catch (e: CancellationException) {
                throw e
            } catch (e: Exception) {
                ctx.messages.post(words(e))
            }
            load()
            onChanged()
        }
    }

    private fun words(e: Exception): String = when {
        e is ApiException && e.code != 401 && e.code != 403 -> e.message ?: ctx.texts.reason(e)
        e is ConnectException || e is UnknownHostException -> "Can't reach Dana."
        else -> ctx.texts.reason(e)
    }

    private companion object {
        const val TAG = "Ideas"
        /** Where it was tapped, for What Dana did (the server's surfaces). */
        const val SURFACE = "app"
        const val POLL_MS = 60_000L
        const val LOOKING_MS = 4_000L
        /** How long a refused idea keeps its Undo and its reasons on the page. */
        const val AFTER_MS = 90_000L
    }
}
