package io.github.ronganam.dana.widgets

import io.github.ronganam.dana.data.network.ApiJson
import io.github.ronganam.dana.data.network.NowApi
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test
import java.time.LocalDateTime

/** What the home screen says at a minute the server was not asked about (docs/widgets.md). */
class WidgetDayTest {
    private val day = NowApi.parse("""{"now": "2026-12-15T14:20+02:00",
      "items": [{"id": "loops:open", "kind": "loops", "title": "Open loops", "blocks": [{"type": "checks", "key": "ids", "options": [
        {"label": "Answer Maya", "value": "3", "draft": {"type": "draft", "loop_id": "3", "to": "Maya", "made_at": "x", "options": [{"label": "Reply", "text": "Yes!"}]}},
        {"label": "Answer Gal", "value": "4", "draft": {"type": "draft", "loop_id": "4", "to": "Gal", "made_at": "x", "options": [{"label": "Reply", "text": "It is at"}], "missing": ["the address"]}}]}]}],
      "line": {"day": "2026-12-15",
        "needs": {"count": 2, "items": [{"key": "loop:3", "who": "Maya", "title": "Answer Maya", "card": "loops:open"}, {"key": "loop:4", "who": "Gal", "title": "Answer Gal", "card": "loops:open"},
          {"key": "approval:main", "title": "Delete it?", "card": "approval:main"}]},
        "moment": {"tone": "day", "scene": "home", "title": "Free until 17:00", "text": "Then the dentist", "until": "2026-12-15T17:00+02:00"},
        "tomorrow": {"date": "2026-12-16", "count": 2, "first": "09:30 Stand-up", "items": [{"title": "Stand-up", "kind": "event", "time": "09:30", "until": "10:00"}, {"title": "Fair", "kind": "event"}]},
        "track": {"today": true, "from": "2026-12-15T14:20+02:00", "to": "2026-12-15T23:00+02:00",
          "blocks": [{"key": "a", "title": "Dentist", "kind": "event", "start": "2026-12-15T17:00+02:00", "end": "2026-12-15T18:00+02:00", "note": "Clinic ; 12 Harbour Street, Rivertown"},
            {"key": "b", "title": "Call the bank", "kind": "reminder", "start": "2026-12-15T19:00+02:00"}],
          "free": [{"from": "2026-12-15T14:20+02:00", "to": "2026-12-15T17:00+02:00", "words": "2½ hours free"}]}},
      "glances": [{"source": "Rail", "title": "14:27", "text": "home", "note": "platform 2", "at": "${iso("14:27")}"}, {"source": "Rail", "title": "15:27", "text": "home", "note": "platform 1", "at": "${iso("15:27")}"}]}""")

    private fun iso(hm: String) = LocalDateTime.parse("2026-12-15T$hm").atZone(java.time.ZoneId.systemDefault()).toOffsetDateTime().toString()
    private fun at(s: String): LocalDateTime = LocalDateTime.parse(s)
    private val read = at("2026-12-15T14:20")
    private fun moment(now: String) = WidgetDay.moment(day, at(now), read)

    @Test fun `the sentence is the server's until something comes near`() {
        assertEquals("Free until 17:00", moment("2026-12-15T14:20").title)
        val soon = moment("2026-12-15T16:32")
        assertTrue("Dentist" in soon.title)
        assertEquals(at("2026-12-15T17:00"), soon.countTo)
        assertEquals(WidgetDay.Act.NAVIGATE, soon.act)
        assertTrue("Clinic" in soon.text && "Harbour" !in soon.text)
    }

    @Test fun `what is on shows how far it is, from its own start`() {
        val on = moment("2026-12-15T17:30")
        assertEquals(at("2026-12-15T17:00"), on.from)
        assertEquals(at("2026-12-15T18:00"), on.to)
        assertTrue(on.text.startsWith("Until 18:00"))
    }

    @Test fun `what has passed is gone, and free time shrinks`() {
        val t = WidgetDay.track(day.line, at("2026-12-15T15:30"))!!
        assertEquals("1½ hours free", t.free.single().words)
        assertEquals(listOf("b"), WidgetDay.track(day.line, at("2026-12-15T18:01"))!!.blocks.map { it.key })
        assertTrue(WidgetDay.track(day.line, at("2026-12-15T16:30"))!!.free.isEmpty())
    }

    @Test fun `a day read yesterday goes on with its tomorrow`() {
        val t = WidgetDay.track(day.line, at("2026-12-16T08:00"))!!
        assertEquals("Stand-up", t.blocks.single().title)
        assertEquals(listOf("Fair"), WidgetDay.allDay(day.line, at("2026-12-16T08:00")))
        assertNotNull(moment("2026-12-16T09:00").countTo)
        assertNull(WidgetDay.track(day.line, at("2026-12-18T08:00")))
        // One in the morning is still the evening before.
        assertTrue(WidgetDay.track(day.line, at("2026-12-16T01:00"))!!.blocks.isEmpty())
    }

    @Test fun `departures roll on by themselves, then the day's own next`() {
        assertEquals(listOf("platform 2", "platform 1"), WidgetDay.next(day, at("2026-12-15T14:20")).map { it.note })
        assertEquals(at("2026-12-15T15:27"), WidgetDay.next(day, at("2026-12-15T14:27")).first().at)
        assertEquals("Dentist", WidgetDay.next(day, at("2026-12-15T15:28")).first().title)
    }

    @Test fun `only an answer that is whole and needs nothing is sent from the home screen`() {
        val (maya, gal, approval) = WidgetDay.needs(day)
        assertEquals("Yes!", WidgetDay.sendable(maya) { true })
        assertNull(WidgetDay.sendable(maya) { false })
        assertNull(WidgetDay.sendable(gal) { true })
        assertNull(WidgetDay.sendable(approval) { true })
        assertEquals(listOf("loop:4", "approval:main"), WidgetDay.needs(day, setOf("loop:3")).map { it.key })
    }

    @Test fun `it is drawn again when something begins, not every minute`() {
        assertTrue(WidgetDay.changed(day, at("2026-12-15T15:59"), at("2026-12-15T16:00")))
        assertFalse(WidgetDay.changed(day, at("2026-12-15T16:01"), at("2026-12-15T16:02")))
    }

    @Test fun `the server's kept answers are read`() {
        val text = javaClass.classLoader!!.getResource("kept_web.json")!!.readText()
        val items = (ApiJson.parseToJsonElement(text) as JsonObject)["items"] as JsonArray
        val kept = items.map { ApiJson.decodeFromJsonElement(Kept.serializer(), it).drawable() }
        assertEquals(setOf(Kept.READY, Kept.WORKING, Kept.FAILED), kept.map { it.state }.toSet())
        assertTrue(kept.filter { it.state == Kept.READY }.all { it.blocks.isNotEmpty() && it.at != null })
    }
}
