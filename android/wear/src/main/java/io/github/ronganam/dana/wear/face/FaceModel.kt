package io.github.ronganam.dana.wear.face

import io.github.ronganam.dana.protocol.AgendaEvent
import io.github.ronganam.dana.protocol.AgendaGlance
import io.github.ronganam.dana.protocol.AgendaReminder
import io.github.ronganam.dana.protocol.WatchAgenda
import java.time.Instant
import java.time.LocalDate
import java.time.ZoneId
import java.time.format.TextStyle
import java.util.Locale

/** How the face colours a line. [code] is the complication's ranged value the face reads (`watchface.xml`). */
enum class LineKind(val code: Int) { NONE(0), EVENT(1), NOW(2), LATER(3), REMINDER(4), LATE(5) }

/** Where a tap on a line goes. */
enum class LineOpens { AGENDA, REMINDERS, GLANCES }

/** One line of the face: [lead] in the narrow column ("17:30", "home", "late"), [title] beside it. */
data class FaceLine(val kind: LineKind, val lead: String = "", val title: String = "") {
    val opens: LineOpens get() = if (kind == LineKind.REMINDER || kind == LineKind.LATE) LineOpens.REMINDERS else LineOpens.AGENDA

    companion object {
        val NONE = FaceLine(LineKind.NONE)
    }
}

/**
 * The large line: [title], and under it [detail] ("17:30–18:30"). [countdownTo]: the moment the face
 * counts down to in front of the detail, 0 for none; [ends]: it counts to the end of what is on now.
 */
data class FaceNext(val kind: LineKind, val title: String, val detail: String = "", val countdownTo: Long = 0, val ends: Boolean = false)

/** A day of the agenda screen. */
data class AgendaDay(val name: String, val events: List<AgendaEvent>)

/** An event on the ring: from [start] to [end], cut to the next twelve hours. */
data class RingArc(val start: Long, val end: Long, val lane: Int)

/**
 * What the watch face shows at a moment, from the phone's [WatchAgenda] alone (docs/watch-face.md).
 * [changes] are the moments at which that differs, so the watch prepares the coming hours in one go
 * and the face moves on by itself.
 */
class FaceModel(private val agenda: WatchAgenda, private val zone: ZoneId, private val locale: Locale = Locale.getDefault()) {

    private val timed = agenda.events.filter { !it.allDay && it.title.isNotBlank() }.sortedBy { it.start }

    /** What is on, or next: the last to start of what is on now, giving way [HANDOVER] before the next one starts. */
    private fun nextEvent(now: Long): AgendaEvent? {
        val ahead = timed.firstOrNull { it.start > now }
        val on = timed.lastOrNull { it.start <= now && now < it.end }
        return if (on == null || (ahead != null && ahead.start - now <= HANDOVER)) ahead ?: on else on
    }

    fun next(now: Long): FaceNext? {
        val e = nextEvent(now)
        if (e == null) {
            val r = reminders(now).firstOrNull() ?: return null
            return FaceNext(r.kind, r.title, if (r.lead.firstOrNull()?.isDigit() == true) r.lead else r.lead.replaceFirstChar { it.titlecase(locale) })
        }
        val span = clock(e.start) + if (e.end > e.start) "–" + clock(e.end) else ""
        return when {
            e.start <= now -> FaceNext(LineKind.NOW, e.title, "until " + clock(e.end), countdownTo = e.end, ends = true)
            e.start - now <= COUNT_FROM -> FaceNext(LineKind.EVENT, e.title, span, countdownTo = e.start)
            day(e.start) == day(now) -> FaceNext(LineKind.EVENT, e.title, span)
            else -> FaceNext(LineKind.LATER, e.title, dayName(e.start, now) + " " + span)
        }
    }

    /**
     * The [count] lines under the large one: the coming events, then the reminders. Each has half of
     * them, and what one leaves free the other takes, so nothing is hidden behind an empty line.
     */
    fun lines(now: Long, count: Int): List<FaceLine> {
        val events = events(now)
        // With no event at all the large line is the first reminder.
        val reminders = reminders(now).drop(if (nextEvent(now) == null) 1 else 0)
        val forReminders = minOf(reminders.size, maxOf(count / 2, count - events.size))
        val lines = events.take(count - forReminders) + reminders.take(forReminders)
        return lines + List(count - lines.size) { FaceLine.NONE }
    }

    private fun events(now: Long): List<FaceLine> {
        val large = nextEvent(now)
        val today = day(now)
        val rest = timed.filter { it !== large && it.end > now }
        val (soon, later) = rest.partition { day(it.start) <= today }
        val allDay = agenda.events.filter { it.allDay && it.start <= now && now < it.end && it.title.isNotBlank() }
        return soon.map { FaceLine(if (it.start <= now) LineKind.NOW else LineKind.EVENT, clock(it.start), it.title) } +
            allDay.map { FaceLine(LineKind.EVENT, "today", it.title) } +
            later.map { FaceLine(LineKind.LATER, clock(it.start), dayName(it.start, now) + " · " + it.title) }
    }

    /** Late first, then today's by time, then the ones waiting for a moment, then the coming days' and the rest. */
    private fun reminders(now: Long): List<FaceLine> {
        val today = day(now)
        fun late(r: AgendaReminder) = r.at > 0 && (if (r.timed) r.at <= now else day(r.at) < today) && now - r.at < LATE_FOR
        fun rank(r: AgendaReminder) = when {
            late(r) -> 0
            r.at > now && r.timed && day(r.at) == today -> 1
            r.at > 0 && !r.timed && day(r.at) == today -> 2
            r.moment.isNotEmpty() -> 3
            r.at > now -> 4
            else -> 5
        }
        return agenda.reminders.filter { it.title.isNotBlank() }
            .sortedWith(compareBy({ rank(it) }, { if (rank(it) in 1..4) it.at else 0 }))
            .map { r ->
                when (rank(r)) {
                    0 -> FaceLine(LineKind.LATE, "late", r.title)
                    1 -> FaceLine(LineKind.REMINDER, clock(r.at), r.title)
                    2 -> FaceLine(LineKind.REMINDER, "today", r.title)
                    3 -> FaceLine(LineKind.REMINDER, if (r.moment == "place") "○" else r.moment, r.title)
                    4 -> FaceLine(LineKind.REMINDER, dayName(r.at, now, short = true), r.title)
                    else -> FaceLine(LineKind.REMINDER, "○", r.title)
                }
            }
    }

    /** The add-ons' line: the first glance whose moment is still ahead. */
    fun glance(now: Long): AgendaGlance? = agenda.glances.filter { it.at > now && it.title.isNotBlank() }.minByOrNull { it.at }

    /** Whether its countdown shows: in the last hour, when it is short enough for the line. */
    fun counts(g: AgendaGlance, now: Long): Boolean = g.at - now <= GLANCE_COUNT_FROM

    /** Every glance still ahead, by its source. */
    fun glances(now: Long): Map<String, List<AgendaGlance>> = agenda.glances.filter { it.at > now && it.title.isNotBlank() }.sortedBy { it.at }.groupBy { it.source }

    /** The coming events under their days, all-day ones first in each. */
    fun days(now: Long): List<AgendaDay> = agenda.events.filter { it.end > now && it.title.isNotBlank() }
        .groupBy { maxOf(day(it.start), day(now)) }.toSortedMap()
        .map { (d, events) ->
            val name = when (d) {
                day(now) -> "Today"
                day(now).plusDays(1) -> "Tomorrow"
                else -> d.dayOfWeek.getDisplayName(TextStyle.FULL, Locale.ENGLISH) + " " + d.dayOfMonth
            }
            AgendaDay(name, events.sortedWith(compareBy({ !it.allDay }, { it.start })))
        }

    /** The events of the next twelve hours, for the ring; one that overlaps another runs beside it (lane 1). */
    fun ring(now: Long): List<RingArc> {
        val until = now + RING_SPAN
        val out = ArrayList<RingArc>()
        for (e in timed) {
            if (e.end <= now || e.start >= until || e.end <= e.start) continue
            // What is on since long ago would wrap onto the hours ahead.
            val start = maxOf(e.start, now - RING_BEHIND)
            val end = minOf(e.end, until - RING_BEHIND)
            if (end <= start) continue
            val beside = out.any { it.lane == 0 && it.end > start && it.start < end }
            out += RingArc(start, end, if (beside) 1 else 0)
        }
        return out
    }

    /** The reminders with a time in the next twelve hours, as points on the ring. */
    fun ringPoints(now: Long): List<Long> = agenda.reminders.filter { it.timed && it.at > now && it.at < now + RING_SPAN - RING_BEHIND }.map { it.at }

    /** The moments after [now] at which any of the above changes, soonest first, at most [MAX_CHANGES]. */
    fun changes(now: Long): List<Long> {
        val out = sortedSetOf<Long>()
        for (e in timed) out += listOf(e.start - RING_SPAN + RING_BEHIND, e.start - COUNT_FROM, e.start - HANDOVER, e.start, e.end)
        for (r in agenda.reminders) if (r.at > 0) out += listOf(r.at, r.at - RING_SPAN + RING_BEHIND)
        for (g in agenda.glances) out += listOf(g.at - GLANCE_COUNT_FROM, g.at)
        // The names of the days change at midnight.
        for (d in 1L..WatchAgenda.DAYS) out += day(now).plusDays(d).atStartOfDay(zone).toInstant().toEpochMilli()
        return out.filter { it > now }.take(MAX_CHANGES)
    }

    private fun day(ms: Long): LocalDate = Instant.ofEpochMilli(ms).atZone(zone).toLocalDate()

    fun clock(ms: Long): String = Instant.ofEpochMilli(ms).atZone(zone).let { String.format(Locale.ROOT, "%d:%02d", it.hour, it.minute) }

    private fun dayName(ms: Long, now: Long, short: Boolean = false): String {
        val d = day(ms)
        return if (!short && d == day(now).plusDays(1)) "Tomorrow" else d.dayOfWeek.getDisplayName(TextStyle.SHORT, Locale.ENGLISH)
    }

    companion object {
        private const val MINUTE = 60_000L
        private const val HOUR = 60 * MINUTE
        /** The next event takes the large line this long before it starts, also while another is on. */
        const val HANDOVER = 10 * MINUTE
        /** The countdown shows from this long before. */
        const val COUNT_FROM = 3 * HOUR
        const val GLANCE_COUNT_FROM = HOUR
        const val RING_SPAN = 12 * HOUR
        /** How much of what already happened stays on the ring behind the hour. */
        const val RING_BEHIND = HOUR / 2
        /** A reminder is late for this long; after that it is one without a time. */
        const val LATE_FOR = 3 * 24 * HOUR
        const val MAX_CHANGES = 40
    }
}
