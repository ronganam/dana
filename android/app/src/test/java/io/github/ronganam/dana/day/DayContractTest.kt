package io.github.ronganam.dana.day

import io.github.ronganam.dana.data.models.NowRef
import io.github.ronganam.dana.data.network.NowApi
import io.github.ronganam.dana.ui.screens.day.DayModel
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

/** The day line as the server writes it (`server/tests/fixtures/day_web.json`; server docs/day.md). */
class DayContractTest {
    private val line = NowApi.parse(javaClass.classLoader!!.getResource("day_web.json")!!.readText()).line!!

    @Test
    fun `the queue, what happened and its ways back`() {
        assertEquals("2026-12-15", line.day)
        assertEquals(listOf("notif:n-gal", "task:t-fired"), line.queue.first)
        assertEquals(listOf("notif:n-ha"), line.queue.rest)
        assertNull(line.briefing)
        assertEquals(5, line.earlier.count)
        assertEquals("Dana did 2 things, you finished 1, 1 call, 1 event", line.earlier.summary)
        assertEquals(listOf("event", "watch", "done", "call", "done"), line.earlier.entries.map { it.kind })
        val paid = line.earlier.entries.last()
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
        assertEquals(listOf("17:30", "18:00", "When you leave Work · about 18:30", "When you get in the car"), line.ahead.map(DayModel::whenWords))
        val leaving = line.ahead[2]
        assertEquals(listOf("Take the parcel from the desk", "Trains home", "Shopping: 2 things to buy"), leaving.items.map { it.title })
        assertTrue(leaving.items[1].byDana)
        assertEquals(listOf("Gal's birthday", "Pay the building fee"), line.anytime.map { it.title })
        val tomorrow = line.tomorrow!!
        assertFalse(tomorrow.open)
        assertEquals("09:30 Stand-up · 2 more", DayModel.tomorrowSummary(tomorrow.first, tomorrow.count))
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

    /** As the server writes a `noticed` entry (server docs/day.md, "Earlier"; `addons/essentials/noticed.py`). */
    @Test
    fun `what Dana noticed has its answers and where it leads`() {
        val line = NowApi.parse(
            """{"line":{"earlier":{"count":2,"summary":"Dana noticed 2 things","entries":[
                {"at":"2026-12-15T12:30:00+02:00","time":"12:30","title":"The refund from the shoe shop is late","kind":"noticed","by":"dana",
                 "note":"Expected 3 December, 120 ₪","open":"/money",
                 "answers":[{"id":"say:5f0c","action":"useful","label":"Useful"},{"id":"say:5f0c","action":"less","label":"Less like this"},{"id":"say:5f0c"}],
                 "act":{"id":"say:5f0c","action":"less","label":"Less like this"}},
                {"time":"13:00","title":"A page changed","kind":"noticed","by":"dana","note":"Useful · New hours","open":null,"answers":null,"act":null}]}}}"""
        ).line!!
        val (late, answered) = line.earlier.entries
        assertTrue(late.noticed && late.byDana)
        assertEquals("Expected 3 December, 120 ₪", DayModel.entryLine(late))
        assertEquals(listOf("useful", "less"), late.answers.map { it.action })
        assertEquals(setOf("say:5f0c"), late.answers.map { it.id }.toSet())
        assertEquals("/money", late.open)
        assertTrue(answered.answers.isEmpty() && answered.open == null)
    }
}
