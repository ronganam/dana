package io.github.ronganam.dana.ui.viewmodels

import io.github.ronganam.dana.data.chat.Conversation
import io.github.ronganam.dana.data.chat.ConversationPage
import io.github.ronganam.dana.data.network.ConversationsApi
import kotlinx.coroutines.Job
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.launch

/**
 * What the conversation list shows (pure; [ConversationsController] drives it):
 * the shared thread and every other conversation loaded so far, whether more
 * are on the server, and whether the last load failed.
 */
data class ConversationListState(
    val items: List<Conversation> = emptyList(),
    val hasMore: Boolean = false,
    val loading: Boolean = false,
    val failed: Boolean = false,
    /** A first page arrived (until then the list says it is loading, not empty). */
    val loaded: Boolean = false,
) {
    val thread: Conversation? get() = items.firstOrNull { it.isThread }
    val others: List<Conversation> get() = items.filter { !it.isThread }

    /** The sessions loaded so far (the next page's `offset`). */
    val offset: Int get() = others.size

    /**
     * A page from the server: the first one replaces the list, a later one
     * ([append]) adds what isn't there yet (a conversation that moved up
     * between pages isn't shown twice). The thread stays first.
     */
    fun with(page: ConversationPage, append: Boolean): ConversationListState {
        val merged = if (append) {
            val seen = items.mapTo(HashSet()) { it.id }
            items + page.items.filter { seen.add(it.id) }
        } else page.items
        val ordered = merged.filter { it.isThread } + merged.filter { !it.isThread }
        return copy(items = ordered, hasMore = page.hasMore, loading = false, failed = false, loaded = true)
    }

    /** The title of [id] among the loaded ones (the "Back to the thread" bar names what is open). */
    fun titleOf(id: String): String? = items.firstOrNull { it.id == id }?.title?.takeIf { it.isNotBlank() }
}

/**
 * Every conversation, from any device (`GET /api/conversations`): the list the
 * thread's "All conversations" sheet shows. Opening one is
 * [ChatController.loadSession]; this controller only reads the list.
 */
class ConversationsController(private val ctx: ControllerContext) {
    private val _state = MutableStateFlow(ConversationListState())
    val state: StateFlow<ConversationListState> = _state.asStateFlow()

    private var job: Job? = null

    /** Load the first page again (the sheet opened, a run ended). */
    fun refresh() {
        job?.cancel()
        _state.value = _state.value.copy(loading = true)
        job = ctx.scope.launch {
            val page = ctx.load("Conversations") { ctx.api.conversations.list(ConversationsApi.PAGE, 0) }
            _state.value = if (page != null) _state.value.with(page, append = false)
            else _state.value.copy(loading = false, failed = true)
        }
    }

    /** The next older page ("Show more"). */
    fun loadMore() {
        val now = _state.value
        if (now.loading || !now.hasMore) return
        _state.value = now.copy(loading = true)
        job = ctx.scope.launch {
            val page = ctx.load("ConversationsMore") { ctx.api.conversations.list(ConversationsApi.PAGE, now.offset) }
            _state.value = if (page != null) _state.value.with(page, append = true)
            else _state.value.copy(loading = false, failed = true)
        }
    }
}
