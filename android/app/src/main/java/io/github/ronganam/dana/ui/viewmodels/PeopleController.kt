package io.github.ronganam.dana.ui.viewmodels

import io.github.ronganam.dana.data.network.PersonChanges
import io.github.ronganam.dana.data.network.UndoOutcome
import io.github.ronganam.dana.data.models.Person
import io.github.ronganam.dana.data.models.PersonDetail
import io.github.ronganam.dana.data.models.PersonProposal
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.Job
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.launch

/** People: everyone Dana knows from calls and messages (server docs/people.md). */
class PeopleController(private val ctx: ControllerContext) {

    private val _people = MutableStateFlow<List<Person>>(emptyList())
    val people: StateFlow<List<Person>> = _people.asStateFlow()

    private val _loading = MutableStateFlow(false)
    val loading: StateFlow<Boolean> = _loading.asStateFlow()

    /** recent | pinned | drifting | name */
    private val _sort = MutableStateFlow("recent")
    val sort: StateFlow<String> = _sort.asStateFlow()

    private val _query = MutableStateFlow("")
    val query: StateFlow<String> = _query.asStateFlow()

    private val _selectedId = MutableStateFlow<String?>(null)
    val selectedId: StateFlow<String?> = _selectedId.asStateFlow()

    private val _detail = MutableStateFlow<PersonDetail?>(null)
    val detail: StateFlow<PersonDetail?> = _detail.asStateFlow()

    private val _detailLoading = MutableStateFlow(false)
    val detailLoading: StateFlow<Boolean> = _detailLoading.asStateFlow()

    private val _briefRefreshing = MutableStateFlow(false)
    val briefRefreshing: StateFlow<Boolean> = _briefRefreshing.asStateFlow()

    private var searchJob: Job? = null

    fun fetch() {
        ctx.scope.launch {
            _loading.value = true
            try {
                val sort = _sort.value
                val query = _query.value
                val found = ctx.load("People") { ctx.api.people.people(sort, query) }
                // An answer to earlier letters can come after the newer one's.
                if (found != null && sort == _sort.value && query == _query.value) _people.value = found
            } finally {
                _loading.value = false
            }
        }
    }

    fun setSort(sort: String) {
        if (_sort.value == sort) return
        _sort.value = sort
        fetch()
    }

    fun setQuery(q: String) {
        _query.value = q
        searchJob?.cancel()
        searchJob = ctx.scope.launch { delay(250); fetch() }
    }

    fun select(id: String?) {
        _selectedId.value = id
        if (id == null) { _detail.value = null; return }
        if (_detail.value?.person?.id != id) _detail.value = null
        loadDetail(id)
    }

    /** Re-read the open person after something changed elsewhere (a task was completed). */
    fun reload(id: String) {
        ctx.scope.launch { delay(600); if (_selectedId.value == id) loadDetail(id) }
    }

    private fun loadDetail(id: String) {
        ctx.scope.launch {
            _detailLoading.value = true
            try {
                ctx.load("Person") { ctx.api.people.person(id) }?.let { if (_selectedId.value == id) _detail.value = it }
            } finally {
                _detailLoading.value = false
            }
        }
    }

    fun update(id: String, changes: PersonChanges) {
        ctx.action("Couldn't save") {
            ctx.api.people.update(id, changes).also { if (it) { loadDetail(id); fetch() } }
        }
    }

    fun setPinned(p: Person, pinned: Boolean) {
        _people.value = _people.value.map { if (it.id == p.id) it.copy(pinned = pinned) else it }
        update(p.id, PersonChanges(pinned = pinned))
    }

    fun save(id: String, name: String, relation: String, notes: String, birthday: String, aliases: List<String>) {
        update(id, PersonChanges(name = name, relation = relation, notes = notes, birthday = birthday, aliases = aliases))
    }

    fun hide(id: String) {
        update(id, PersonChanges(hidden = true))
        if (_selectedId.value == id) select(null)
    }

    fun refreshBrief(id: String) {
        ctx.scope.launch {
            _briefRefreshing.value = true
            try {
                if (ctx.load("PersonBrief") { ctx.api.people.refreshBrief(id) } == true) loadDetail(id)
                else ctx.messages.post("Couldn't refresh the summary")
            } finally {
                _briefRefreshing.value = false
            }
        }
    }

    /** Save a "From your calls" proposal as is, or with the user's [editedValue], with Undo. */
    fun acceptProposal(proposal: PersonProposal, editedValue: String? = null) {
        val personId = proposal.personId.ifBlank { _selectedId.value.orEmpty() }
        ctx.scope.launch {
            try {
                val r = ctx.api.people.acceptProposal(proposal.id, editedValue)
                val undoId = r.undoId
                if (undoId != null) ctx.messages.postUndoable("Saved", onUndo = { undoProposal(undoId, personId) })
                else ctx.messages.post("Saved")
                if (personId.isNotBlank()) loadDetail(personId)
                fetch()
            } catch (e: CancellationException) {
                throw e
            } catch (e: Exception) {
                ctx.messages.post("Couldn't save it: ${e.message ?: ctx.texts.reason(e)}")
            }
        }
    }

    /** Dismiss a proposal (it stays listed in the Dismissed fold with Restore), with Undo. */
    fun dismissProposal(proposal: PersonProposal) {
        val personId = proposal.personId.ifBlank { _selectedId.value.orEmpty() }
        ctx.scope.launch {
            try {
                val r = ctx.api.people.dismissProposal(proposal.id)
                val undoId = r.undoId
                if (undoId != null) ctx.messages.postUndoable("Dismissed · listed below", onUndo = { undoProposal(undoId, personId) })
                else ctx.messages.post("Dismissed · listed below")
                if (personId.isNotBlank()) loadDetail(personId)
            } catch (e: CancellationException) {
                throw e
            } catch (e: Exception) {
                ctx.messages.post("Couldn't dismiss it: ${e.message ?: ctx.texts.reason(e)}")
            }
        }
    }

    /** Put a dismissed proposal back to pending. */
    fun restoreProposal(proposal: PersonProposal) {
        val personId = proposal.personId.ifBlank { _selectedId.value.orEmpty() }
        ctx.scope.launch {
            try {
                ctx.api.people.restoreProposal(proposal.id)
                ctx.messages.post("Restored")
                if (personId.isNotBlank()) loadDetail(personId)
            } catch (e: CancellationException) {
                throw e
            } catch (e: Exception) {
                ctx.messages.post("Couldn't restore it: ${e.message ?: ctx.texts.reason(e)}")
            }
        }
    }

    private fun undoProposal(undoId: String, personId: String) {
        ctx.scope.launch {
            try {
                if (ctx.api.now.undo(undoId) == UndoOutcome.TOO_LATE) ctx.messages.post("Too late to undo that")
            } catch (e: CancellationException) {
                throw e
            } catch (e: Exception) {
                ctx.messages.post("Couldn't undo: ${e.message ?: ctx.texts.reason(e)}")
            }
            if (personId.isNotBlank()) loadDetail(personId)
            fetch()
        }
    }
}
