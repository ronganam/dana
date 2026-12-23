package io.github.ronganam.dana.ui.viewmodels

import io.github.ronganam.dana.data.models.CalendarEvent
import kotlinx.coroutines.Job
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.flow.update
import kotlinx.coroutines.launch
import java.time.LocalDate

/** An event opened from the day line: its [title] there, then the [event]; [failed]: it couldn't be read. */
data class OpenEvent(val id: String, val title: String, val event: CalendarEvent? = null, val failed: Boolean = false)

/**
 * Today's and tomorrow's calendar events: for the day view at the top of Reminders (its track runs past midnight),
 * and one of them opened from the day line ([openEvent]).
 * The reminders in each slot come from [TasksController.tasks].
 */
class DayController(private val ctx: ControllerContext) {
    private val _events = MutableStateFlow<List<CalendarEvent>>(emptyList())
    val events: StateFlow<List<CalendarEvent>> = _events.asStateFlow()

    private var loadedFor: LocalDate? = null

    fun fetch() {
        ctx.scope.launch {
            val today = LocalDate.now()
            val events = ctx.load("DayEvents") {
                ctx.api.tasks.calendarEvents("${today}T00:00:00", "${today.plusDays(2)}T00:00:00")
            } ?: return@launch
            loadedFor = today
            _events.value = events
        }
    }

    private val _opened = MutableStateFlow<OpenEvent?>(null)
    /** The event opened from the day line; null: none. */
    val opened: StateFlow<OpenEvent?> = _opened.asStateFlow()
    private var opening: Job? = null

    /** Open event [id]; [title] is what the line says until its details are here. */
    fun openEvent(id: String, title: String) {
        opening?.cancel()
        val known = _events.value.firstOrNull { it.id == id }
        _opened.value = OpenEvent(id, title, known)
        opening = ctx.scope.launch {
            // The line's day is still yesterday until the night turns, and it tells of tomorrow.
            val today = LocalDate.now()
            val event = ctx.load("Event") { ctx.api.tasks.calendarEvents("${today.minusDays(1)}T00:00:00", "${today.plusDays(2)}T00:00:00") }
                ?.firstOrNull { it.id == id }
            _opened.update { it?.copy(event = event ?: known, failed = event == null && known == null) }
        }
    }

    fun closeEvent() {
        opening?.cancel()
        _opened.value = null
    }

    /** Refetch when the date changed since the last load (the app stayed open past midnight). */
    fun refreshIfStale() {
        if (loadedFor != LocalDate.now()) fetch()
    }
}
