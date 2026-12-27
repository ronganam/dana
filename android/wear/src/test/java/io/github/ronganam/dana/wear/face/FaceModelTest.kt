package io.github.ronganam.dana.wear.face

import io.github.ronganam.dana.protocol.AgendaEvent
import io.github.ronganam.dana.protocol.AgendaGlance
import io.github.ronganam.dana.protocol.AgendaReminder
import io.github.ronganam.dana.protocol.WatchAgenda
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Test
import java.time.LocalDateTime
import java.time.ZoneId
import java.util.Locale

class FaceModelTest {
    private val zone = ZoneId.of("Asia/Jerusalem")
    private fun at(s: String) = LocalDateTime.parse("2026-12-$s").atZone(zone).toInstant().toEpochMilli()
    private fun event(title: String, start: String, end: String) = AgendaEvent(title, at(start), at(end))
    private fun model(events: List<AgendaEvent> = emptyList(), reminders: List<AgendaReminder> = emptyList(), glances: List<AgendaGlance> = emptyList()) =
        FaceModel(WatchAgenda(events, reminders, glances), zone, Locale.ENGLISH)

    private val day = listOf(event("Review", "15T14:00", "15T15:00"), event("Lunch", "15T15:00", "15T16:00"), event("Dinner", "15T20:00", "15T22:00"), event("Stand-up", "16T09:30", "16T09:45"))

    @Test
    fun theLargeLineIsWhatIsOnThenTheNextOne() {
        val m = model(day)
        assertEquals(FaceNext(LineKind.EVENT, "Review", "14:00–15:00", at("15T14:00")), m.next(at("15T13:00")))
        assertEquals(FaceNext(LineKind.EVENT, "Review", "14:00–15:00"), m.next(at("15T09:00")))
        assertEquals(FaceNext(LineKind.NOW, "Review", "until 15:00", at("15T15:00"), ends = true), m.next(at("15T14:30")))
        // Ten minutes before the next one starts it takes over.
        assertEquals("Lunch", m.next(at("15T14:50"))?.title)
        assertEquals(FaceNext(LineKind.LATER, "Stand-up", "Tomorrow 09:30–09:45".replace("09:", "9:")), m.next(at("15T22:00")))
        assertNull(m.next(at("16T10:00")))
    }

    @Test
    fun eventsAndRemindersShareTheLinesAndNoLineIsWasted() {
        val reminders = listOf(
            AgendaReminder("a", "Someday"), AgendaReminder("b", "Milk", moment = "home"),
            AgendaReminder("c", "Bill", at("15T12:00"), timed = true), AgendaReminder("d", "Call", at("15T18:00"), timed = true),
        )
        assertEquals(
            listOf("15:00 Lunch", "20:00 Dinner", "late Bill", "18:00 Call"),
            model(day, reminders).lines(at("15T13:00"), 4).map { it.lead + " " + it.title }
        )
        assertEquals(
            listOf("9:30 Tomorrow · Stand-up", "late Bill", "18:00 Call", "home Milk"),
            model(day.takeLast(2), reminders).lines(at("15T13:00"), 4).map { it.lead + " " + it.title }
        )
        assertEquals(LineKind.NONE, model(day.take(2)).lines(at("15T13:00"), 4).last().kind)
        // Nothing in the calendar: the first reminder is the large line, once.
        val alone = model(reminders = reminders)
        assertEquals("Bill", alone.next(at("15T13:00"))?.title)
        assertEquals("Call", alone.lines(at("15T13:00"), 4).first().title)
    }

    @Test
    fun theRulerRunsFromSixToMidnightWithOverlapsUnderneath() {
        val m = model(day + event("Call", "15T20:30", "15T21:00") + event("Early", "15T05:00", "15T07:48"), listOf(AgendaReminder("d", "Ring", at("15T18:00"), timed = true)))
        val blocks = m.hours(at("15T13:00"))
        assertEquals(listOf(0, 0, 0, 0, 1), blocks.map { it.lane })
        assertEquals(HourBlock(0f, 0.1f, 0), blocks.first())
        assertEquals(0.5f, m.hourNow(at("15T15:00")))
        assertEquals(listOf(2 / 3f), m.hourPoints(at("15T13:00")))
    }

    @Test
    fun theDayListsWhatIsLeftWithTheFreeTimeBetween() {
        val reminders = listOf(AgendaReminder("c", "Bill", at("15T12:00"), timed = true), AgendaReminder("d", "Call", at("15T18:00"), timed = true), AgendaReminder("a", "Someday"))
        val m = model(day, reminders)
        val rows = m.today(at("15T14:30")).map {
            when (it) {
                is DayRow.Event -> it.event.title + if (it.on) " on" else ""
                is DayRow.Reminder -> it.reminder.title + if (it.late) " late" else ""
                is DayRow.Free -> m.clock(it.from) + "-" + m.clock(it.to)
            }
        }
        assertEquals(listOf("Bill late", "Review on", "Lunch", "16:00-18:00", "Call", "18:00-20:00", "Dinner"), rows)
        assertEquals(listOf("Someday"), m.anytime(at("15T14:30")).map { it.title })
    }

    @Test
    fun itShowsTheSameBetweenTwoChanges() {
        val m = model(day, listOf(AgendaReminder("d", "Call", at("15T18:00"), timed = true)), listOf(AgendaGlance("t", title = "17:42", at = at("15T17:42")), AgendaGlance("t", title = "18:12", at = at("15T18:12"))))
        fun shown(t: Long) = listOf(m.today(t).filter { it !is DayRow.Free }, m.next(t), m.lines(t, 4), m.glance(t), m.glance(t)?.let { m.counts(it, t) })
        var t = at("15T13:07")
        val changes = m.changes(t).toMutableList()
        var last = shown(t)
        while (t < at("16T12:00")) {
            t += 60_000
            val changed = changes.firstOrNull()?.let { it <= t } == true
            while (changes.firstOrNull()?.let { it <= t } == true) changes.removeAt(0)
            if (!changed) assertEquals("at $t", last, shown(t))
            last = shown(t)
        }
        assertEquals("18:12", m.glance(at("15T17:42"))?.title)
    }
}
