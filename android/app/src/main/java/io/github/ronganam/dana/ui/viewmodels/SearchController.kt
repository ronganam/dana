package io.github.ronganam.dana.ui.viewmodels

import io.github.ronganam.dana.data.models.SearchResult
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.Job
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.launch

/**
 * Search from the ask bar (`GET /api/search`): 2+ characters, 250 ms after
 * the last keystroke; a new text cancels the request in flight, so results
 * always belong to what is typed.
 */
class SearchController(private val ctx: ControllerContext) {

    /** What the results are for, and whether they are still coming. */
    data class State(val query: String = "", val results: List<SearchResult> = emptyList(), val searching: Boolean = false, val failed: Boolean = false)

    private val _state = MutableStateFlow(State())
    val state: StateFlow<State> = _state.asStateFlow()

    private var job: Job? = null

    /** Search the current words again (after a failure). */
    fun retry() {
        val q = _state.value.query
        _state.value = State()
        setQuery(q)
    }

    fun setQuery(text: String) {
        val q = text.trim()
        if (q == _state.value.query) return
        job?.cancel()
        if (!isSearchable(q)) {
            _state.value = State(query = q)
            return
        }
        // Keep the previous results on screen while the new ones come.
        _state.value = _state.value.copy(query = q, searching = true, failed = false)
        job = ctx.scope.launch {
            delay(250)
            try {
                val results = ctx.api.now.search(q, limit = 5)
                if (_state.value.query == q) _state.value = State(q, results, searching = false)
            } catch (e: CancellationException) {
                throw e
            } catch (e: Exception) {
                if (_state.value.query == q) _state.value = State(q, emptyList(), searching = false, failed = true)
            }
        }
    }

    companion object {
        fun isSearchable(text: String) = text.trim().length >= 2

        /** Light grouping, in the order the kinds are shown. */
        val KIND_ORDER = listOf("reminder", "person", "call", "notification", "note", "shopping")

        fun kindLabel(kind: String) = when (kind) {
            "reminder" -> "Reminders"
            "person" -> "People"
            "call" -> "Calls"
            "notification" -> "Notifications"
            "note" -> "Projects" // project entries and projects (server/core/search.py)
            "shopping" -> "Shopping"
            else -> kind.replaceFirstChar { it.uppercase() }
        }

        private val ISO_DATE = Regex("""\b(\d{4})-(\d{2})-(\d{2})(?:[T ](\d{2}):(\d{2})(?::\d{2}(?:\.\d+)?)?(?:Z|[+-]\d{2}:?\d{2})?)?\b""")
        private val DAY = java.time.format.DateTimeFormatter.ofPattern("EEE d MMM", java.util.Locale.ENGLISH)
        private val DAY_YEAR = java.time.format.DateTimeFormatter.ofPattern("EEE d MMM yyyy", java.util.Locale.ENGLISH)

        /**
         * A result's line with its raw ISO dates in words: "Due 2026-12-06" →
         * "Due today" / "Due tomorrow" / "Due yesterday" / "Due Sat 6 Dec"
         * (with the year when it isn't this year), a time kept after it ("today 14:00").
         */
        fun subtitleWords(s: String, today: java.time.LocalDate): String = ISO_DATE.replace(s) { m ->
            val (y, mo, d) = m.destructured
            val date = runCatching { java.time.LocalDate.of(y.toInt(), mo.toInt(), d.toInt()) }.getOrNull() ?: return@replace m.value
            val day = when (java.time.temporal.ChronoUnit.DAYS.between(today, date)) {
                0L -> "today"
                1L -> "tomorrow"
                -1L -> "yesterday"
                else -> (if (date.year == today.year) DAY else DAY_YEAR).format(date)
            }
            val h = m.groups[4]?.value
            val min = m.groups[5]?.value
            if (h != null && min != null) "$day $h:$min" else day
        }

        /** Results grouped by kind (known kinds first, in [KIND_ORDER]; the server's order inside a group). */
        fun grouped(results: List<SearchResult>): List<Pair<String, List<SearchResult>>> =
            results.groupBy { it.kind }.entries
                .sortedBy { KIND_ORDER.indexOf(it.key).let { i -> if (i < 0) KIND_ORDER.size else i } }
                .map { it.key to it.value }
    }
}
