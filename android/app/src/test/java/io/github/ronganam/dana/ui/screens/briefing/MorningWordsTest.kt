package io.github.ronganam.dana.ui.screens.briefing

import io.github.ronganam.dana.data.models.BriefEvent
import io.github.ronganam.dana.data.models.BriefLoop
import io.github.ronganam.dana.data.models.BriefReminder
import io.github.ronganam.dana.data.models.BriefTask
import io.github.ronganam.dana.data.models.BriefWeather
import io.github.ronganam.dana.data.models.MorningBriefing
import io.github.ronganam.dana.data.network.PeopleApi
import io.github.ronganam.dana.ui.components.isolate
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test
import java.time.LocalDate

/** The Morning page's words and the briefing it reads (`GET /api/briefing/today`). */
class MorningWordsTest {
    private val today = LocalDate.of(2026, 12, 7)

    @Test
    fun titleAndDate() {
        assertEquals("Good morning", MorningWords.title(null, evening = false, hour = 7))
        assertEquals("Good afternoon", MorningWords.title(null, evening = false, hour = 14))
        assertEquals("Good evening", MorningWords.title(null, evening = false, hour = 21))
        assertEquals("Tomorrow", MorningWords.title(MorningBriefing(edition = "evening"), evening = false, hour = 21))
        assertEquals("Monday 7 December", MorningWords.dateLine(null, today, evening = false))
        assertEquals("Tuesday 8 December", MorningWords.dateLine(null, today, evening = true))
        assertEquals("Tuesday 8 December", MorningWords.dateLine(MorningBriefing(forDate = "2026-12-08"), today, evening = false))
    }

    @Test
    fun weatherIsOneQuietLine() {
        assertEquals(
            "Partly cloudy, 17° · high 21°, low 12° · 30% chance of rain",
            MorningWords.weatherLine(BriefWeather("partly cloudy", 17.4, "C", 21.0, 12.0, 30))
        )
        // A small chance of rain isn't worth saying.
        assertEquals("Sunny, 18°", MorningWords.weatherLine(BriefWeather("Sunny", 18.0, rainChance = 10)))
        assertNull(MorningWords.weatherLine(null))
    }

    @Test
    fun theDayIsOneTimelineAllDayFirst() {
        val b = MorningBriefing(
            events = listOf(
                BriefEvent("Dentist", "11:00", "11:30", "Main St clinic"),
                BriefEvent("Gal's birthday"),
                BriefEvent("Standup", "09:30", "09:45"),
            ),
            reminders = listOf(BriefReminder(title = "Water the plants", time = "10:00"), BriefReminder(title = "No time")),
        )
        val lines = MorningWords.dayLines(b)
        assertEquals(listOf("Gal's birthday", "Standup", "Water the plants", "Dentist"), lines.map { it.title })
        assertEquals(listOf("All day", "09:30", "10:00", "11:00"), lines.map { it.time })
        assertEquals("Calendar", lines[0].supporting)
        assertEquals("Main St clinic · until 11:30", lines[3].supporting)
        assertEquals("Reminder", lines[2].supporting)
        // Next after 09:40 is the reminder at 10:00 (the all-day event never is).
        assertEquals(2, MorningWords.nextIndex(lines, 9 * 60 + 40))
        assertNull(MorningWords.nextIndex(lines, 23 * 60))
    }

    @Test
    fun dueAndLoopLines() {
        assertEquals("Due today", MorningWords.dueLine(BriefTask(title = "a", dueDate = "2026-12-07"), today))
        assertEquals("Was due yesterday", MorningWords.dueLine(BriefTask(title = "a", dueDate = "2026-12-06"), today))
        assertEquals("Was due Sat 28 Nov", MorningWords.dueLine(BriefTask(title = "a", dueDate = "2026-11-28T09:00:00"), today))
        assertEquals("Late", MorningWords.dueLine(BriefTask(title = "a", overdue = true), today))
        assertEquals("Waiting on you · ${isolate("Gal")}", MorningWords.loopLine(BriefLoop("Reply", "Gal", "waiting_on_me")))
        assertEquals(
            "You're waiting on ${isolate("Robin")} · by Wed 9 Dec",
            MorningWords.loopLine(BriefLoop("The lease", "Robin", "waiting_on_them", "2026-12-09"))
        )
    }

    @Test
    fun inboxLineSaysWhatElseWaits() {
        assertEquals("And 4 more waiting in your Inbox", MorningWords.inboxLine(MorningBriefing(inboxNeedsYou = 2, inboxActive = 6)))
        assertEquals("In your Inbox", MorningWords.inboxLine(MorningBriefing(inboxNeedsYou = 2, inboxActive = 2)))
    }

    @Test
    fun readsTheWholeBriefing() {
        val b = PeopleApi.briefingDayOf(
            """
            {"briefing": {"date": "2026-12-07", "edition": "morning", "headline": "A full day", "points": ["Take a jacket"],
              "data": {"weekday": "Monday", "calendar_ok": true,
                "weather": {"condition": "Rain", "temperature": 12.5, "high": 14, "low": 9, "rain_chance": 80.0},
                "events": [{"title": "Standup", "time": "09:30", "end": "09:45"}, {"title": ""}],
                "tasks": {"due": [{"id": "t1", "title": "Pay the water bill", "due_date": "2026-12-05", "overdue": true}],
                          "reminders_today": [{"id": "r1", "title": "Call Maya", "time": "18:00"}]},
                "inbox": {"needs_you": 2, "active": 5},
                "loops": {"waiting_on_me": 1, "top": [{"title": "Send the photos", "who": "Gal", "direction": "waiting_on_me"}]},
                "suggestions": {"count": 3, "top": ["Dentist on Monday"]},
                "people": {"birthdays": [{"id": "p1", "name": "Robin", "in_days": 2}], "reach_out": [{"name": "Maya", "days_since": 40}]},
                "money": {"due": [{"label": "Rent", "amount": 450000}], "unusual": []},
                "section_points": {"weather": ["Rain"], "school_run": ["Pick up at 13:00"], "empty": []}}}}
            """.trimIndent()
        )!!
        assertEquals("A full day", b.headline)
        assertEquals("2026-12-07", b.forDate)
        assertFalse(b.evening)
        assertEquals(80, b.weather?.rainChance)
        assertEquals(listOf("Standup"), b.events.map { it.title })
        assertTrue(b.due.single().overdue)
        assertEquals("Call Maya", b.reminders.single().title)
        assertEquals(2 to 5, b.inboxNeedsYou to b.inboxActive)
        assertEquals("Gal", b.loops.single().who)
        assertEquals(3, b.suggestionsCount)
        assertEquals(2, b.birthdays.single().inDays)
        assertEquals(40, b.reachOut.single().daysSince)
        assertEquals(450000L, b.moneyDue.single().amount)
        // Only an add-on's section with lines is drawn as plain lines.
        assertEquals(listOf("school_run" to listOf("Pick up at 13:00")), b.otherSections)
        assertNull(PeopleApi.briefingDayOf("""{"briefing": null}"""))
    }
}
