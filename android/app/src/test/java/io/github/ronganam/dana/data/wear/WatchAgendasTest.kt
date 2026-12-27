package io.github.ronganam.dana.data.wear

import io.github.ronganam.dana.data.models.CalendarEvent
import io.github.ronganam.dana.data.models.LocationTrigger
import io.github.ronganam.dana.data.models.Task
import io.github.ronganam.dana.data.models.Triggers
import io.github.ronganam.dana.data.network.NowApi
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test
import java.time.ZonedDateTime

class WatchAgendasTest {
    private val now = ZonedDateTime.parse("2026-12-15T14:00:00+02:00[Asia/Jerusalem]")
    private fun ms(s: String) = ZonedDateTime.parse("$s+02:00").toInstant().toEpochMilli()

    @Test
    fun theEventsOfTheComingDaysThatHaveNotEnded() {
        fun e(title: String, start: String, end: String, allDay: Boolean = false) = CalendarEvent(title, title, start, end, allDay)
        val out = WatchAgendas.events(listOf(
            e("Tomorrow", "2026-12-16T09:00:00+02:00", "2026-12-16T09:30:00+02:00"),
            e("Over", "2026-12-15T09:00:00+02:00", "2026-12-15T10:00:00+02:00"),
            e("On", "2026-12-15T11:30:00Z", "2026-12-15T12:30:00Z"),
            e("On", "2026-12-15T13:30:00+02:00", "2026-12-15T14:30:00+02:00"),
            e("Trip", "2026-12-15", "2026-12-17", allDay = true),
            e("Far", "2026-12-28T09:00:00+02:00", "2026-12-28T10:00:00+02:00"),
        ), now)
        // What is over today is still on the ruler of the day.
        assertEquals(listOf("Over", "Trip", "On", "Tomorrow"), out.map { it.title })
        assertEquals(ms("2026-12-15T13:30:00"), out[2].start)
        assertTrue(out[1].allDay)
    }

    @Test
    fun remindersSayWhenTheyAskOrWhatTheyWaitFor() {
        val out = WatchAgendas.reminders(listOf(
            Task(id = "a", title = "Someday"),
            Task(id = "b", title = "Milk", triggers = Triggers(location = LocationTrigger("Home", "arrive"))),
            Task(id = "c", title = "Call", triggers = Triggers(time = "2026-12-15T18:00:00")),
            Task(id = "d", title = "Tax", dueDate = "2026-12-15"),
            Task(id = "e", title = "Old", triggers = Triggers(time = "2026-10-01T18:00:00")),
            Task(id = "f", title = "Done", status = "completed"),
            Task(id = "g", title = "Office", priority = "high", triggers = Triggers(location = LocationTrigger("Work", "leave"))),
        ), now)
        assertEquals(listOf("d", "c", "g", "b", "a", "e"), out.map { it.id })
        assertEquals(ms("2026-12-15T18:00:00") to true, out[1].at to out[1].timed)
        assertEquals(ms("2026-12-15T00:00:00") to false, out[0].at to out[0].timed)
        assertEquals(listOf("place", "home", "", ""), out.drop(2).map { it.moment })
    }

    @Test
    fun glancesComeWithNow() {
        val now = NowApi.parse("""{"items":[],"glances":[{"source":"Trains","title":"17:42","text":"home","note":"platform 3","icon":"train-front","at":"2026-12-15T17:42:00+02:00"},{"title":"x"}]}""")
        val out = WatchAgendas.glances(now.glances)
        assertEquals(1, out.size)
        assertEquals(ms("2026-12-15T17:42:00"), out[0].at)
        assertEquals("17:42 home", out[0].title + " " + out[0].text)
    }
}
