package io.github.ronganam.dana.data.wear

import io.github.ronganam.dana.data.models.CalendarEvent
import io.github.ronganam.dana.data.models.NowGlance
import io.github.ronganam.dana.data.models.Task
import io.github.ronganam.dana.protocol.AgendaEvent
import io.github.ronganam.dana.protocol.AgendaGlance
import io.github.ronganam.dana.protocol.AgendaReminder
import io.github.ronganam.dana.protocol.WatchAgenda
import java.time.LocalDate
import java.time.LocalDateTime
import java.time.OffsetDateTime
import java.time.ZoneId
import java.time.ZonedDateTime

/**
 * What the watch face shows ([WatchAgenda], docs/watch-face.md), from the calendar, the reminders
 * and Now's glances. The watch decides what is on, next or late at each moment; this only picks
 * what is worth sending and says when it is.
 */
object WatchAgendas {

    /** Today's events, those that ended too (the ruler shows the whole day), and the coming days'. */
    fun events(events: List<CalendarEvent>, now: ZonedDateTime): List<AgendaEvent> {
        val at = now.toInstant().toEpochMilli()
        val from = now.toLocalDate().atStartOfDay(now.zone).toInstant().toEpochMilli()
        val until = now.toLocalDate().plusDays(WatchAgenda.DAYS).atStartOfDay(now.zone).toInstant().toEpochMilli()
        val (over, ahead) = events.mapNotNull { e ->
            val start = ms(e.start, now.zone) ?: return@mapNotNull null
            val end = ms(e.end, now.zone)?.takeIf { it >= start } ?: start
            AgendaEvent(e.title.take(WatchAgenda.MAX_TITLE), start, end, e.allDay, e.location.orEmpty().lineSequence().first().take(WatchAgenda.MAX_TITLE))
                .takeIf { end > from && start < until }
        }.distinctBy { Triple(it.title, it.start, it.end) }.sortedBy { it.start }.partition { it.end <= at }
        // What is over never takes the place of what is ahead.
        return over.takeLast((WatchAgenda.MAX_EVENTS - ahead.size).coerceAtLeast(0)) + ahead.take(WatchAgenda.MAX_EVENTS)
    }

    /**
     * The open reminders, the soonest first, then those that wait for a moment, then the rest by
     * priority. One long past its time is one without a time.
     */
    fun reminders(tasks: List<Task>, now: ZonedDateTime): List<AgendaReminder> {
        val old = now.minusDays(PAST_DAYS).toInstant().toEpochMilli()
        val open = tasks.filter { it.status == "needs_action" && it.title.isNotBlank() }.map { t ->
            val time = ms(t.triggers.time, now.zone)?.takeIf { it > old }
            val day = if (time == null) ms(t.dueDate?.take(10), now.zone)?.takeIf { it > old } else null
            val place = t.triggers.location?.location
            val moment = when {
                time != null -> ""
                place != null -> if (place.equals("home", true) && t.triggers.location.event != "leave") "home" else "place"
                t.triggers.wake == true -> "wake"
                t.triggers.car != null -> "car"
                else -> ""
            }
            t to AgendaReminder(t.id, t.title.take(WatchAgenda.MAX_TITLE), time ?: day ?: 0, timed = time != null, moment = moment)
        }
        return open.sortedWith(compareBy(
            { (_, r) -> if (r.at > 0) 0 else if (r.moment.isNotEmpty()) 1 else 2 },
            { (_, r) -> r.at },
            { (t, _) -> when (t.priority) { "urgent" -> 0; "high" -> 1; "medium" -> 2; else -> 3 } },
        )).map { it.second }.take(WatchAgenda.MAX_REMINDERS)
    }

    fun glances(glances: List<NowGlance>): List<AgendaGlance> = glances.mapNotNull { g ->
        val at = ms(g.at, ZoneId.systemDefault()) ?: return@mapNotNull null
        AgendaGlance(g.source, g.icon, g.title.take(20), g.text.take(40), g.note.take(WatchAgenda.MAX_TITLE), at)
    }.take(WatchAgenda.MAX_GLANCES)

    private const val PAST_DAYS = 3L

    /** An instant, a local time or a day (its midnight), in epoch milliseconds. */
    private fun ms(text: String?, zone: ZoneId): Long? {
        val s = text?.trim()?.takeIf { it.isNotEmpty() } ?: return null
        return (runCatching { OffsetDateTime.parse(s).toInstant() }.getOrNull()
            ?: runCatching { LocalDateTime.parse(s.replace(' ', 'T')).atZone(zone).toInstant() }.getOrNull()
            ?: runCatching { LocalDate.parse(s).atStartOfDay(zone).toInstant() }.getOrNull())?.toEpochMilli()
    }
}
