package io.github.ronganam.dana.ui.viewmodels

import io.github.ronganam.dana.data.models.ActionLogEntry
import io.github.ronganam.dana.data.network.UndoOutcome
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.Job
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.flow.update
import kotlinx.coroutines.launch

/** What Dana did's views, as on the web (`static/actions.js` VIEWS). */
enum class ActionView(val label: String, val kind: String?, val outcome: String?) {
    ALL("All", null, null),
    OWN("On its own", "action", null),
    APPROVALS("Approvals", "approval", null),
    FAILED("Didn't work", null, "failed")
}

/** The screen's state: the rows so far (newest first), the next page's cursor, how long rows are kept. */
data class ActionLogState(
    val view: ActionView = ActionView.ALL,
    /** Only rows with this why (`watch`, `chat`, …), from a row's menu; null = every why. */
    val why: String? = null,
    val query: String = "",
    val entries: List<ActionLogEntry>? = null,
    val next: String? = null,
    val loadingMore: Boolean = false,
    val failed: Boolean = false,
    val retentionDays: Int = 180,
    val canChangeRetention: Boolean = false,
    /** Rows whose Undo was used here (the server drops `undo` on its next answer). */
    val undone: Set<String> = emptySet()
) {
    val filtered: Boolean get() = view != ActionView.ALL || why != null || query.isNotBlank()
}

/**
 * What Dana did (Settings → What Dana did, route "actions"; server
 * docs/agent-actions.md): `GET /api/actions/log` by view / why / words with
 * "Show older" paging, Undo while a row still offers it, and how long the
 * log is kept for a user who may change it.
 */
class ActionLogController(private val ctx: ControllerContext) {

    private val _state = MutableStateFlow(ActionLogState())
    val state: StateFlow<ActionLogState> = _state.asStateFlow()

    private var loadJob: Job? = null

    fun fetch() = load(delayMs = 0)

    fun setView(view: ActionView) {
        _state.update { it.copy(view = view, why = null, entries = null, next = null) }
        fetch()
    }

    /** Only the rows with this why (null: all again). */
    fun setWhy(why: String?) {
        _state.update { it.copy(why = why, view = if (why != null) ActionView.ALL else it.view, entries = null, next = null) }
        fetch()
    }

    /** Search (debounced). */
    fun setQuery(q: String) {
        _state.update { it.copy(query = q) }
        load(delayMs = 300)
    }

    private fun load(delayMs: Long) {
        loadJob?.cancel()
        loadJob = ctx.scope.launch {
            if (delayMs > 0) delay(delayMs)
            val s = _state.value
            val page = ctx.load("ActionLog") { ctx.api.actions.log(s.view.kind, s.why, s.view.outcome, s.query) }
            if (page == null) { _state.update { it.copy(failed = true, entries = it.entries ?: emptyList()) }; return@launch }
            _state.update {
                it.copy(entries = page.entries, next = page.next, failed = false, retentionDays = page.retentionDays,
                    canChangeRetention = page.canChangeRetention, undone = emptySet())
            }
        }
    }

    /** "Show older": the next page after the last row. */
    fun more() {
        val s = _state.value
        val cursor = s.next ?: return
        if (s.loadingMore) return
        _state.update { it.copy(loadingMore = true) }
        ctx.scope.launch {
            val page = ctx.load("ActionLog") { ctx.api.actions.log(s.view.kind, s.why, s.view.outcome, s.query, before = cursor) }
            _state.update {
                if (page == null || it.next != cursor) it.copy(loadingMore = false)
                else it.copy(entries = it.entries.orEmpty() + page.entries.filter { e -> it.entries.orEmpty().none { o -> o.id == e.id } },
                    next = page.next, loadingMore = false)
            }
            if (page == null) ctx.messages.post("Couldn't load older rows")
        }
    }

    /** Undo what a row did (while the server still can). */
    fun undo(e: ActionLogEntry) {
        val u = e.undo ?: return
        _state.update { it.copy(undone = it.undone + e.id) }
        ctx.scope.launch {
            try {
                when (ctx.api.now.undo(u.id)) {
                    UndoOutcome.DONE -> ctx.messages.post("Undone: ${u.label.ifBlank { e.title }}")
                    UndoOutcome.TOO_LATE -> ctx.messages.post("Too late to undo that")
                }
            } catch (ex: CancellationException) {
                throw ex
            } catch (ex: Exception) {
                _state.update { it.copy(undone = it.undone - e.id) }
                ctx.messages.post("Couldn't undo: ${ex.message ?: ctx.texts.reason(ex)}")
            }
            fetch()
        }
    }

    /** Keep the log [days] days (7–3650; only for a user who may manage the server). */
    fun setRetention(days: Int) {
        val before = _state.value.retentionDays
        _state.update { it.copy(retentionDays = days) }
        ctx.scope.launch {
            try {
                val now = ctx.api.actions.setRetention(days)
                _state.update { it.copy(retentionDays = now) }
                ctx.messages.post("What Dana did is kept ${ActionLogText.keepText(now)}")
            } catch (e: CancellationException) {
                throw e
            } catch (e: Exception) {
                _state.update { it.copy(retentionDays = before) }
                ctx.messages.post("Couldn't change it: ${e.message ?: ctx.texts.reason(e)}")
            }
        }
    }
}

/** What Dana did in words (the web's `actions.js`; pure, tested). */
object ActionLogText {
    /** The retention choices offered (days). */
    val KEEP = listOf(30, 90, 180, 365, 730)

    private val SURFACES = mapOf(
        "web" to "on the web", "app" to "in the app", "phone" to "on the phone", "watch" to "on the watch", "telegram" to "on Telegram",
        "live" to "from a live activity", "tablet" to "on the tablet", "tv" to "on the TV", "mac" to "on the Mac",
        // A held call answered from its notification's token without a device (server core/followup_api.py).
        "push" to "from a notification"
    )

    /** The why filter's words. */
    val WHY_WORDS = linkedMapOf(
        "chat" to "Chats", "watch" to "Watches", "jobs" to "Jobs", "job" to "Scheduled work", "event" to "Events", "live" to "Live activities",
        "shortcut" to "Learned phrases", "agent" to "Coding agents", "connector" to "Connected apps", "tap" to "Answers you sent", "background" to "Background work"
    )

    /** "30 days", "6 months", "a year", "2 years". */
    fun keepText(days: Int): String = when {
        days % 365 == 0 -> if (days == 365) "a year" else "${days / 365} years"
        days >= 60 && days % 30 == 0 -> "${days / 30} months"
        else -> "$days days"
    }

    fun whyText(e: ActionLogEntry): String {
        val label = e.why.label.orEmpty()
        return when (e.why.kind) {
            "chat" -> "In a chat"
            "watch" -> if (label.isNotBlank()) "Watch “$label”" else "A watch"
            // A job's run (server docs/jobs.md): "Job · Dishwasher repair".
            "jobs" -> if (label.isNotBlank()) "Job · ${io.github.ronganam.dana.ui.components.isolate(label)}" else "A job"
            "job" -> "On a schedule"
            "event" -> "When something happened"
            "live" -> if (label.isNotBlank()) "From “$label”" else "From a live activity"
            "shortcut" -> if (label.isNotBlank()) "Your phrase “$label”" else "A learned phrase"
            "connector" -> if (label.isNotBlank()) "Connected app “${io.github.ronganam.dana.ui.components.isolate(label)}”" else "A connected app"
            "agent" -> label.ifBlank { "A coding agent" }
            "tap" -> "You tapped Send"
            else -> "In the background"
        }
    }

    fun outcomeText(e: ActionLogEntry): String {
        // "api": answered through the API with no device to name (a held call from a script): nothing to say.
        val where = e.surface?.takeIf { it != "api" }?.let { SURFACES[it] ?: "on $it" }
        return when (e.outcome) {
            "done" -> "Done"
            "failed" -> "Didn't work"
            "asked" -> "Waiting for your OK"
            "approved" -> listOfNotNull("Approved", where, if (e.result == "for this session") "for the session" else null).joinToString(" ")
            "denied" -> listOfNotNull("Denied", where).joinToString(" ")
            "no_answer" -> "Not answered"
            else -> e.outcome
        }
    }

    /** The outcome as one word or two, beside its icon ("Done", "Didn't work", "Approved"). */
    fun outcomeWord(e: ActionLogEntry): String = when (e.outcome) {
        "done" -> "Done"
        "failed" -> "Didn't work"
        "asked" -> "Waiting"
        "approved" -> "Approved"
        "denied" -> "Denied"
        "no_answer" -> "Not answered"
        else -> e.outcome.replace('_', ' ').replaceFirstChar { it.uppercase() }
    }

    /** The row's line under the title: why · the time (the outcome sits at the row's end). */
    fun rowLine(e: ActionLogEntry): String = listOf(whyText(e), time(e.at)).filter { it.isNotBlank() }.joinToString(" · ")

    /** `HH:MM` of an ISO time as written (the server's zone). */
    fun time(iso: String): String = Regex("""T(\d{2}:\d{2})""").find(iso)?.groupValues?.get(1).orEmpty()

    /** The row's muted line: why · what came of it · the time. */
    fun meta(e: ActionLogEntry): String = listOf(whyText(e), outcomeText(e), time(e.at)).filter { it.isNotBlank() }.joinToString(" · ")

    /** The result worth showing (not the bare "for this session"). */
    fun result(e: ActionLogEntry): String? = e.result?.takeIf { it.isNotBlank() && it != "for this session" }

    /** "Today" / "Yesterday" / "Thu 3 Dec" (with the year when not this year's), by the time's own date. */
    fun dayLabel(iso: String, today: java.time.LocalDate): String {
        val date = runCatching { java.time.LocalDate.parse(iso.take(10)) }.getOrNull() ?: return ""
        return when (date) {
            today -> "Today"
            today.minusDays(1) -> "Yesterday"
            else -> date.dayOfWeek.getDisplayName(java.time.format.TextStyle.SHORT, java.util.Locale.ENGLISH) + " ${date.dayOfMonth} " +
                date.month.getDisplayName(java.time.format.TextStyle.SHORT, java.util.Locale.ENGLISH) +
                if (date.year != today.year) " ${date.year}" else ""
        }
    }

    /** Rows grouped by day, in order. */
    fun days(entries: List<ActionLogEntry>, today: java.time.LocalDate): List<Pair<String, List<ActionLogEntry>>> {
        val out = mutableListOf<Pair<String, MutableList<ActionLogEntry>>>()
        entries.forEach { e ->
            val label = dayLabel(e.at, today)
            if (out.isEmpty() || out.last().first != label) out += label to mutableListOf()
            out.last().second += e
        }
        return out
    }
}
