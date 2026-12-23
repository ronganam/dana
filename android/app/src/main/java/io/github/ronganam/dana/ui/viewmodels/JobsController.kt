package io.github.ronganam.dana.ui.viewmodels

import android.util.Log
import io.github.ronganam.dana.data.jobs.Job
import io.github.ronganam.dana.data.jobs.JobOffers
import io.github.ronganam.dana.data.jobs.JobRefused
import io.github.ronganam.dana.data.jobs.JobStep
import io.github.ronganam.dana.data.jobs.JobsList
import io.github.ronganam.dana.data.network.ApiException
import io.github.ronganam.dana.data.network.UndoOutcome
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.Job as CoJob
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.flow.update
import kotlinx.coroutines.launch
import kotlinx.coroutines.withTimeoutOrNull

/**
 * Jobs (server docs/jobs.md; Library → Jobs, routes "jobs" / "jobs/<id>", Now's
 * "Dana is on it"): the list (`GET /api/jobs`, also loaded with every Now
 * refresh), one job open, a new one, and what the user does on a job's page.
 * Telling Dana something or answering her starts a run in the job's session;
 * the page follows that run's stream (`GET /api/sessions/job-<id>/stream`)
 * until it ends, so the server doesn't push a reply the user watched come in,
 * then reads the job again.
 */
class JobsController(
    private val ctx: ControllerContext,
    /** Something a job's change may move elsewhere (Now's Needs you). */
    private val onChanged: () -> Unit = {}
) {
    private val _list = MutableStateFlow<JobsList?>(null)
    /** The last `GET /api/jobs` (null until one came). */
    val list: StateFlow<JobsList?> = _list.asStateFlow()

    private val _failed = MutableStateFlow(false)
    /** The last list load failed (unreachable or erroring). */
    val failed: StateFlow<Boolean> = _failed.asStateFlow()

    private val _off = MutableStateFlow(false)
    /** The server answered 403 `not_connected`: jobs are off for this account. */
    val off: StateFlow<Boolean> = _off.asStateFlow()

    private val _selected = MutableStateFlow<String?>(null)
    /** The open job's id. */
    val selected: StateFlow<String?> = _selected.asStateFlow()

    private val _job = MutableStateFlow<Job?>(null)
    /** The open job in full (null while it loads). */
    val job: StateFlow<Job?> = _job.asStateFlow()

    private val _jobFailed = MutableStateFlow(false)
    /** The open job couldn't be loaded (gone, or the server unreachable). */
    val jobFailed: StateFlow<Boolean> = _jobFailed.asStateFlow()

    private val _working = MutableStateFlow<Set<String>>(emptySet())
    /** Jobs whose run the page follows right now ("Dana is working on it…"). */
    val working: StateFlow<Set<String>> = _working.asStateFlow()

    private val _busy = MutableStateFlow(false)
    /** A request from the open page is on its way (its buttons wait). */
    val busy: StateFlow<Boolean> = _busy.asStateFlow()

    private val _newJob = MutableStateFlow(false)
    /** The New job page is open. */
    val newJob: StateFlow<Boolean> = _newJob.asStateFlow()

    private val _creating = MutableStateFlow(false)
    val creating: StateFlow<Boolean> = _creating.asStateFlow()

    private val _askFocus = MutableStateFlow(0)
    /** Bumped to put the cursor in the open job's box (a Now card's "Answer"). */
    val askFocus: StateFlow<Int> = _askFocus.asStateFlow()

    private val follows = HashMap<String, CoJob>()
    private var detailJob: CoJob? = null

    // --- The list ----------------------------------------------------------------------

    /** Load the list (Now calls it with each refresh; failures are logged, the last list stays). */
    suspend fun loadList() {
        val l = ctx.load(TAG) {
            try {
                ctx.api.jobs.list()
            } catch (e: ApiException) {
                if (e.code == 403 || e.code == 404) { _off.value = true; null } else throw e
            }
        }
        if (l != null) {
            _off.value = false
            _list.value = l
        }
        _failed.value = l == null && !_off.value
    }

    fun refresh(): CoJob = ctx.scope.launch {
        loadList()
        _selected.value?.let { loadJob(it) }
    }

    // --- One job ------------------------------------------------------------------------

    /** Open job [id] (null: back to the list); [focusAsk] puts the cursor in its box. */
    fun open(id: String?, focusAsk: Boolean = false) {
        if (id != _selected.value) {
            _job.value = null
            _jobFailed.value = false
        }
        _selected.value = id
        if (id != null) {
            _newJob.value = false
            if (focusAsk) _askFocus.update { it + 1 }
            detailJob?.cancel()
            detailJob = ctx.scope.launch { loadJob(id) }
        }
    }

    private suspend fun loadJob(id: String) {
        val j = try {
            ctx.api.jobs.get(id)
        } catch (e: CancellationException) {
            throw e
        } catch (e: Exception) {
            Log.w(TAG, "Job $id: $e")
            if (_selected.value == id && _job.value == null) _jobFailed.value = true
            return
        }
        show(j)
        followIfRunning(j)
    }

    /** [j] is the job as the server has it now: the open page, the list's row. */
    private fun show(j: Job) {
        if (_selected.value == j.id) {
            _job.value = j
            _jobFailed.value = false
        }
        _list.update { l ->
            if (l == null) l
            else {
                val inActive = l.jobs.any { it.id == j.id }
                val inClosed = l.closed.any { it.id == j.id }
                when {
                    j.card.isActive && inActive -> l.copy(jobs = l.jobs.map { if (it.id == j.id) j.card else it })
                    j.card.isActive -> l.copy(jobs = listOf(j.card) + l.jobs, closed = l.closed.filter { it.id != j.id })
                    inClosed -> l.copy(closed = l.closed.map { if (it.id == j.id) j.card else it })
                    else -> l.copy(jobs = l.jobs.filter { it.id != j.id }, closed = listOf(j.card) + l.closed)
                }
            }
        }
    }

    /**
     * Follow the run going on in [j]'s session (when one is) until its stream
     * closes, then read the job again. A dropped stream is attached again a
     * few times; the page never waits more than [FOLLOW_MAX_MS].
     */
    private fun followIfRunning(j: Job, runId: String? = null) {
        if (!j.card.running && runId == null) return
        follow(j.id, j.sessionId, runId)
    }

    private fun follow(id: String, sessionId: String, runId: String?) {
        if (follows[id]?.isActive == true) return
        _working.update { it + id }
        follows[id] = ctx.scope.launch {
            try {
                withTimeoutOrNull(FOLLOW_MAX_MS) {
                    var ended = false
                    var tries = 0
                    while (!ended && tries < 4) {
                        tries++
                        try {
                            ctx.api.chat.attach(sessionId, runId, 0) { ev -> if (ev.type == "state") ended = true }
                        } catch (e: CancellationException) {
                            throw e
                        } catch (e: Exception) {
                            Log.w(TAG, "Following $sessionId: $e")
                        }
                        if (!ended) delay(1_500L * tries)
                    }
                }
            } finally {
                _working.update { it - id }
                follows.remove(id)
            }
            // The run ended: the job as it is now, the list, and Now.
            ctx.load(TAG) { ctx.api.jobs.get(id) }?.let { show(it) }
            loadList()
            onChanged()
        }
    }

    /** Run a request from the page: [busy] while it goes, its refusal in words. */
    private fun request(failure: String, block: suspend () -> Unit): CoJob? {
        if (_busy.value) return null
        _busy.value = true
        return ctx.scope.launch {
            try {
                block()
            } catch (e: CancellationException) {
                throw e
            } catch (e: JobRefused) {
                ctx.messages.post(refusal(e.reason) ?: failure)
            } catch (e: ApiException) {
                if (e.code == 404) {
                    ctx.messages.post("That job is gone.")
                    _selected.value?.let { if (it == _job.value?.id) open(null) }
                    loadList()
                } else ctx.messages.post("$failure: ${ctx.texts.reason(e)}")
            } catch (e: Exception) {
                ctx.messages.post("$failure: ${ctx.texts.reason(e)}")
            } finally {
                _busy.value = false
            }
        }
    }

    /** Tell Dana about job [id]; true is passed to [done] when it went (the box clears). */
    fun tell(id: String, text: String, done: (Boolean) -> Unit = {}) {
        val t = text.trim()
        if (t.isEmpty()) return
        var ok = false
        val sent = request("Couldn't tell Dana") {
            val r = ctx.api.jobs.tell(id, t)
            ok = true
            show(r.job)
            follow(id, r.sessionId ?: r.job.sessionId, r.runId)
        } ?: return
        ctx.scope.launch { sent.join(); done(ok) }
    }

    /** Approve or deny the job's open approval. */
    fun answer(id: String, callId: String, approve: Boolean) = request(if (approve) "Couldn't approve" else "Couldn't deny") {
        val r = ctx.api.jobs.answer(id, if (approve) "approve" else "deny", callId)
        show(r.job)
        follow(id, r.sessionId ?: r.job.sessionId, r.runId)
        onChanged()
    }

    /** Pick among the open choice's options. */
    fun select(id: String, callId: String, options: List<String>) {
        if (options.isEmpty()) return
        request("Couldn't answer") {
            val r = ctx.api.jobs.answer(id, "select", callId, options)
            show(r.job)
            follow(id, r.sessionId ?: r.job.sessionId, r.runId)
            onChanged()
        }
    }

    /** Check now: Dana looks at the job now (409 while a run goes). */
    fun checkNow(id: String) = request("Couldn't check now") {
        val r = ctx.api.jobs.act(id, "check_now")
        show(r.job)
        follow(id, r.job.sessionId, null)
    }

    /** Mark done ([stop] false) or stop the job, with Undo (it reopens). */
    fun close(id: String, stop: Boolean) = request(if (stop) "Couldn't stop the job" else "Couldn't mark it done") {
        val r = ctx.api.jobs.act(id, if (stop) "stop" else "done")
        show(r.job)
        onChanged()
        val title = r.job.card.title
        val words = if (stop) "Stopped “$title”" else "Marked “$title” done"
        val undo = r.undoId
        if (undo != null) ctx.messages.postUndoable(words, onUndo = { undo(undo, id) })
        else ctx.messages.post(words)
    }

    fun reopen(id: String) = request("Couldn't reopen the job") {
        val r = ctx.api.jobs.act(id, "reopen")
        show(r.job)
        followIfRunning(r.job)
        onChanged()
    }

    /** Delete a closed job (after the page's confirm); back to the list. */
    fun delete(id: String) = request("Couldn't delete the job") {
        val title = _job.value?.takeIf { it.id == id }?.card?.title ?: _list.value?.closed?.firstOrNull { it.id == id }?.title.orEmpty()
        ctx.api.jobs.delete(id)
        _list.update { l -> l?.copy(jobs = l.jobs.filter { it.id != id }, closed = l.closed.filter { it.id != id }) }
        if (_selected.value == id) open(null)
        ctx.messages.post(if (title.isNotBlank()) "Deleted “$title”" else "Deleted the job")
    }

    /** Stop waiting for one thing (its watch goes). */
    fun cancelWait(id: String, waitId: String) = request("Couldn't stop waiting") {
        ctx.api.jobs.cancelWait(id, waitId)
        ctx.load(TAG) { ctx.api.jobs.get(id) }?.let { show(it) }
    }

    /** Edit the title, the goal and the due ([due] null and [clearDue]: no due any more). */
    fun edit(id: String, title: String?, goal: String?, due: String?, clearDue: Boolean) = request("Couldn't change the job") {
        show(ctx.api.jobs.edit(id, title?.trim()?.ifBlank { null }, goal?.trim()?.ifBlank { null }, due, clearDue))
        ctx.messages.post("Changed.")
    }

    /** Undo a timeline line (what Dana did for the job). */
    fun undoStep(id: String, step: JobStep) {
        val undoId = step.undoId ?: return
        undo(undoId, id)
    }

    private fun undo(undoId: String, jobId: String) = ctx.action("Couldn't undo") {
        when (ctx.api.now.undo(undoId)) {
            UndoOutcome.DONE -> ctx.messages.post("Undone.")
            UndoOutcome.TOO_LATE -> ctx.messages.post("Too late to undo that.")
        }
        ctx.load(TAG) { ctx.api.jobs.get(jobId) }?.let { show(it) }
        loadList()
        onChanged()
        true
    }

    // --- Dana's offers to take a task ---------------------------------------------------

    /** End the pause of the offers. */
    fun resumeOffers() = changeOffers("Dana may offer tasks again") { ctx.api.jobs.resumeOffers() }

    /** Let Dana offer a declined task again. */
    fun offerAgain(offerId: String) = changeOffers("Dana may offer it again") { ctx.api.jobs.offerAgain(offerId) }

    private fun changeOffers(said: String, call: suspend () -> JobOffers) = request("Couldn't change the offers") {
        val offers = call()
        _list.update { it?.copy(offers = offers) }
        ctx.messages.post(said)
    }

    // --- A new job ----------------------------------------------------------------------

    fun startNew() {
        _selected.value = null
        _job.value = null
        _newJob.value = true
    }

    fun closeNew() { _newJob.value = false }

    /** `POST /api/jobs`: the user's words and an optional by-when date; the new job opens. */
    fun create(request: String, due: String?, done: (Boolean) -> Unit = {}) {
        val text = request.trim()
        if (text.isEmpty() || _creating.value) return
        _creating.value = true
        ctx.scope.launch {
            val ok = try {
                val j = ctx.api.jobs.create(text, due)
                _newJob.value = false
                _selected.value = j.id
                show(j)
                followIfRunning(j)
                loadList()
                onChanged()
                true
            } catch (e: CancellationException) {
                throw e
            } catch (e: JobRefused) {
                ctx.messages.post(refusal(e.reason) ?: "Dana couldn't start the job.")
                false
            } catch (e: Exception) {
                ctx.messages.post("Couldn't start the job: ${ctx.texts.reason(e)}")
                false
            } finally {
                _creating.value = false
            }
            done(ok)
        }
    }

    companion object {
        private const val TAG = "Jobs"
        /** The longest the page follows one run before it reads the job again anyway. */
        private const val FOLLOW_MAX_MS = 10 * 60_000L

        /** A 409's reason in words; null for one this build doesn't know. */
        fun refusal(reason: String): String? = when (reason) {
            "too_many" -> "Dana has 30 jobs going. Close one before starting another."
            "gone" -> "That was already answered."
            "busy" -> "Dana is working on it right now."
            "active" -> "Stop the job or mark it done before deleting it."
            else -> null
        }
    }
}
