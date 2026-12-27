package io.github.ronganam.dana.day

import io.github.ronganam.dana.data.models.CalendarEvent
import io.github.ronganam.dana.data.models.NowRef
import io.github.ronganam.dana.data.network.NowApi
import io.github.ronganam.dana.push.LiveActivities
import io.github.ronganam.dana.ui.screens.day.DayModel
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test
import java.time.LocalDate

/** The day line as the server writes it (`server/tests/fixtures/day_web.json`; server docs/day.md). */
class DayContractTest {
    private val line = NowApi.parse(javaClass.classLoader!!.getResource("day_web.json")!!.readText()).line!!

    @Test
    fun `the queue, what happened and its ways back`() {
        assertEquals("2026-12-15", line.day)
        assertEquals(listOf("notif:n-gal", "task:t-fired"), line.queue.first)
        assertEquals(listOf("notif:n-ha"), line.queue.rest)
        assertEquals(listOf("notif:n-gal" to "Reply to Gal", "task:t-fired" to "Send the signed form"), line.needs?.map { it.key to it.title })
        assertEquals(listOf("task:t-fired" to "done"), line.needs?.last()?.acts?.map { it.id to it.action })
        assertNull("nothing new to know", line.know)
        assertNull(line.briefing)
        assertEquals(7, line.earlier.count)
        assertEquals("Dana did 2 things, noticed 2, you finished 1, 1 call, 1 event", line.earlier.summary)
        assertEquals(listOf("event", "watch", "done", "noticed", "call", "done", "noticed"), line.earlier.entries.map { it.kind })
        val paid = line.earlier.entries.last { it.kind == "done" }
        assertTrue(paid.byDana)
        assertEquals("taskauto:t-dana", paid.back)
        assertEquals("undo" to "Not done", paid.act?.action to paid.act?.label)
        // What the user did has no way back here.
        assertNull(line.earlier.entries[2].back)
        assertEquals(NowRef("task", "t-mine"), line.earlier.entries[2].ref)
    }

    @Test
    fun `now, ahead, without a time, tomorrow and someday`() {
        assertEquals("Until 17:30", DayModel.itemLine(line.happening.single()))
        assertEquals(listOf("17:30", "18:00", "When you leave Work · about 18:30", "19:20", "20:00", "When you get in the car"), line.ahead.map(DayModel::whenWords))
        val leaving = line.ahead[2]
        assertEquals(listOf("Take the parcel from the desk", "Trains home", "Shopping: 2 things to buy"), leaving.items.map { it.title })
        assertTrue(leaving.items[1].byDana)
        // When to leave: worked out by Dana, not done by her; it opens the event, as the event's own line does.
        val (leave, dentist) = line.ahead.subList(3, 5).map { it.items.single() }
        assertTrue(DayModel.isLeave(leave) && !DayModel.isLeave(dentist))
        assertEquals("35 min from Work", DayModel.itemLine(leave))
        assertEquals(NowRef("event", "e-dent"), leave.ref)
        assertEquals(leave.ref, dentist.ref)
        assertTrue(DayModel.opens(leave.ref))
        assertEquals(listOf("Gal's birthday", "Pay the building fee"), line.anytime.map { it.title })
        val tomorrow = line.tomorrow!!
        assertFalse(tomorrow.open)
        assertEquals("\u206809:30 Stand-up\u2069 · 2 more", DayModel.tomorrowSummary(tomorrow.first, tomorrow.count))
        assertEquals("When you wake up", DayModel.tomorrowLine(tomorrow.items[0]))
        assertEquals(2, line.someday?.count)
        assertNull(line.someday?.suggestion)
        assertTrue(line.calendarOk)
    }

    @Test
    fun `a line with missing, null and new fields still reads`() {
        val bare = NowApi.parse("""{"line": {}}""").line!!
        assertTrue(bare.queue.first.isEmpty() && bare.ahead.isEmpty() && bare.earlier.entries.isEmpty())
        assertNull(bare.tomorrow)
        assertNull("an older server has no list", bare.needs)
        val know = NowApi.parse("""{"line": {"know": {"count": 3, "ids": ["a", "b", "c"], "open": "/screens/x/y", "lines": [{"title": "Arrived at Work"}, {}]}}}""").line!!.know!!
        assertEquals(listOf(3, listOf("Arrived at Work"), "/screens/x/y"), listOf(know.count, know.titles, know.open))
        val odd = NowApi.parse(
            """{"line": {"day": null, "queue": null, "briefing": {"edition": "evening", "headline": "A quiet evening", "points": 1}, "earlier": null,
               "happening": null, "ahead": [{"key": "x", "items": [{"kind": "event"}]}, {"items": [{"title": "Lunch", "someday_new": 1}], "time": "13:00"}],
               "anytime": [null, {"title": "Pay"}], "tomorrow": {"items": []}, "someday": {"count": 0}, "from_a_newer_server": {}}}"""
        ).line!!
        assertEquals("This evening's briefing · 1 point", DayModel.briefingLine(odd.briefing!!))
        assertEquals(listOf("Lunch"), odd.ahead.flatMap { p -> p.items.map { it.title } })
        assertNotNull(odd.ahead.single().key)
        assertEquals(listOf("Pay"), odd.anytime.map { it.title })
        assertNull(odd.tomorrow)
        assertNull(odd.someday)
        // An older server sends no line at all.
        assertNull(NowApi.parse("""{"items": []}""").line)
    }

    @Test
    fun `what Dana noticed has its answers and where it leads`() {
        val (renews, music) = line.earlier.entries.filter { it.noticed }
        assertTrue(renews.byDana)
        assertEquals("On 29 December, 1,200 ₪", DayModel.entryLine(renews))
        assertEquals(listOf("useful", "knew", "less"), renews.answers.map { it.action })
        assertEquals(setOf("say:s1"), renews.answers.map { it.id }.toSet())
        assertEquals(LiveActivities.Open.Screen("money"), LiveActivities.inApp(renews.open))
        // Answered already: the note says how, and nothing asks again.
        assertEquals("Useful · 25 ₪, it was 20 ₪", DayModel.entryLine(music))
        assertTrue(music.answers.isEmpty() && music.open == null)
    }

    @Test
    fun `an opened event says when it is`() {
        val today = LocalDate.of(2026, 12, 15)
        fun words(start: String?, end: String? = null, allDay: Boolean = false) = DayModel.eventWhen(CalendarEvent("e", "Dentist", start, end, allDay), today)
        assertEquals("Today 20:00 to 20:45", words("2026-12-15T20:00:00", "2026-12-15T20:45:00"))
        assertEquals("Tomorrow 22:00 to Thursday 17 December 01:00", words("2026-12-16T22:00:00", "2026-12-17T01:00:00"))
        assertEquals("Today, all day", words("2026-12-15", "2026-12-16", allDay = true))
        assertEquals("Yesterday to Thursday 17 December", words("2026-12-14", "2026-12-18", allDay = true))
        assertNull(words(null))
    }

    @Test
    fun `the day to scale and its sentence`() {
        val track = line.track!!
        assertEquals(listOf("Planning", "1:1 with Noa", "Call the garage"), track.blocks.take(3).map { it.title })
        assertTrue(track.today && track.blocks.first().on)
        assertNull("a reminder takes no time", track.blocks[2].end)
        assertEquals("When you leave Work", track.blocks[3].label)
        val moment = line.moment!!
        assertEquals("event" to "Room 4", moment.tone to moment.text)
        assertTrue(track.blocks.any { it.key == moment.block })
        assertEquals("Gal", line.needs?.first()?.who)
    }
}
