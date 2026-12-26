package io.github.ronganam.dana.day

import io.github.ronganam.dana.data.models.NowPayload
import io.github.ronganam.dana.data.network.NowApi
import io.github.ronganam.dana.ui.screens.day.DayModel
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test
import java.time.LocalDate
import java.time.LocalTime

/** What a screen shows of the day: which cards ask, what an older server's payload says of it, the small screens' short forms. */
class DayModelTest {
    private fun card(id: String, kind: String = "reminder", title: String = id, extra: String = "") =
        """{"id":"$id","kind":"$kind","title":"$title","primary":{"action":"done","label":"Done"}$extra}"""

    private fun payload(line: String, vararg cards: String, more: String = "") =
        NowApi.parse("""{"items":[${cards.joinToString(",")}]$more,"line":$line}""")

    private fun cards(p: NowPayload, hidden: Set<String> = emptySet()) =
        DayModel.cards(p.line!!, p.held, p.items.filter { it.id !in hidden }, p.quiet)

    @Test
    fun `cards follow the queue, approvals whole and first`() {
        val p = payload(
            """{"queue":{"first":["notif:1","approval:main","task:1"],"rest":["money:1","approval:late"]}}""",
            card("money:1", "money"), card("task:1"), card("approval:late", "approval"), card("approval:main", "approval"), card("notif:1", "notification")
        )
        val c = cards(p)
        assertEquals(listOf("approval:main", "approval:late"), c.approvals.map { it.id })
        assertEquals(listOf("notif:1", "task:1"), c.cards.map { it.id })
        assertEquals(listOf("money:1"), c.rest.map { it.id })
        assertEquals(4, c.asks)
        assertEquals("1 can wait", DayModel.waitWords(c.waits))
        // The first one answered: the next takes its place before the server says so.
        assertEquals(listOf("task:1"), cards(p, setOf("notif:1")).cards.map { it.id })
    }

    @Test
    fun `a card the queue forgot waits, an approval still asks, one Earlier tells is left out`() {
        val p = payload(
            """{"queue":{"first":[],"rest":[]},"earlier":{"entries":[{"title":"Pay the plumber","by":"dana","act":{"id":"taskauto:1","action":"undo"}}]}}""",
            card("task:9"), card("approval:x", "approval"), card("taskauto:1", "taskauto")
        )
        val c = cards(p)
        assertEquals(listOf("approval:x"), c.approvals.map { it.id })
        assertTrue(c.cards.isEmpty())
        assertEquals(listOf("task:9"), c.rest.map { it.id })
    }

    /** What a server from before the day line sends: its strip of hours and moments, and today without a time. */
    private val older = NowApi.parse(
        """{"items":[${(1..6).joinToString(",") { card("task:$it") }},${card("approval:main", "approval")}],
           "day":{"calendar":false,"slots":[
             {"key":"14","label":"14:00","items":[{"title":"Coffee","kind":"event","event_id":"e1","time":"14:10"},{"title":"Call the plumber","kind":"reminder","task_id":"t1","time":"14:40"}]},
             {"key":"19","label":"19:00","items":[{"title":"Gym","kind":"event"}]},
             {"key":"home","label":"At home","items":[{"title":"Take out the trash","kind":"reminder","task_id":"t3"}]}],
             "today":[{"title":"Call the plumber","kind":"reminder","task_id":"t1"},{"title":"Pay the electricity","kind":"reminder","task_id":"t4"}]}}"""
    )

    @Test
    fun `an older server's payload reads as a line`() {
        val line = DayModel.line(older, LocalTime.of(14, 30))
        assertNull(line.day)
        assertEquals(listOf("approval:main", "task:1", "task:2", "task:3", "task:4", "task:5"), line.queue.first)
        assertEquals(listOf("task:6"), line.queue.rest)
        // Coffee is past; an untimed item takes its hour; a place comes after the times; a thing already ahead is not said twice.
        assertEquals(listOf("14:40", "19:00", "When you get home"), line.ahead.map(DayModel::whenWords))
        assertEquals(listOf("Pay the electricity"), line.anytime.map { it.title })
        assertEquals("Sunday 6 December", DayModel.dateWords(line, LocalDate.of(2026, 12, 6)))
        assertTrue(!line.calendarOk && line.earlier.entries.isEmpty() && line.tomorrow == null)
    }

    private val fixture = NowApi.parse(javaClass.classLoader!!.getResource("day_web.json")!!.readText()).line!!

    @Test
    fun `short forms for the small screens`() {
        val ahead = DayModel.ahead(fixture, max = 3)
        assertEquals(listOf("1:1 with Noa" to "17:30", "Call the garage" to "18:00", "Take the parcel from the desk" to "about 18:30"), ahead.map { it.title to it.at })
        assertEquals("When you leave Work", ahead[2].moment)
        assertEquals("Gal's birthday", DayModel.ahead(fixture, anytime = true).first().title)
        assertEquals(listOf("09:30"), DayModel.tomorrow(fixture).map { it.at }.filter { it.isNotEmpty() })
        // At one in the morning the line is still the day before.
        assertEquals("Tuesday 15 December", DayModel.dateWords(fixture, LocalDate.of(2026, 12, 16)))
    }

    @Test
    fun `the assistant sheet says what asks, what is on and the next two`() {
        val p = payload("""{"queue":{"first":["a","b","c"],"rest":["d"]}}""", card("a"), card("b"), card("c"), card("d"))
        val asks = DayModel.sheet(p.line!!, DayModel.needs(p.line!!, cards(p), emptySet()))
        assertEquals(listOf("a", "b"), asks.asks)
        assertEquals(1, asks.moreAsks)
        val day = DayModel.sheet(fixture, emptyList())
        assertEquals("Planning", day.happening?.title)
        assertEquals(listOf("1:1 with Noa", "Call the garage"), day.ahead.map { it.title })
        val quiet = payload("{}")
        assertTrue(DayModel.sheet(quiet.line!!, DayModel.needs(quiet.line!!, cards(quiet), emptySet())).quiet)
    }

    @Test
    fun `someday goes once its suggestion is answered and nothing is left`() {
        val line = payload("""{"someday":{"count":0,"suggestion":${card("someday:1", "someday")}}}""").line!!
        assertEquals("someday:1", DayModel.someday(line, emptySet())?.suggestion?.id)
        assertNull(DayModel.someday(line, setOf("someday:1")))
    }

    @Test
    fun `what needs the owner is the server's list without what was answered here`() {
        val line = payload("""{"queue":{"first":["loops","task:1"]},"needs":{"count":4,"items":[
            {"key":"loop:1","title":"Answer Maya","card":"loops"},{"key":"loop:2","title":"Call back Gal","card":"loops"},
            {"key":"task:1","title":"Water the plants","card":"task:1"},{"key":"live:phone:a","title":"Allow it?"},
            {"key":"held:h1","title":"Add an event","card":"held:h1"}]}}""").line!!
        val none = DayModel.cards(line, emptyList(), emptyList(), emptyList())
        assertEquals(5, DayModel.needs(line, none, emptySet()).size)
        assertEquals("a card with two asks", listOf("Water the plants", "Allow it?", "Add an event"), DayModel.needs(line, none, setOf("loops")))
        assertEquals("the held call was answered", 4, DayModel.needs(line, none, emptySet(), held = emptyList()).size)
        assertEquals("a folded card names what it holds", listOf("Answer Maya", "Call back Gal"), DayModel.holds(line, "loops"))
        assertEquals("one thing is the card's own title", emptyList<String>(), DayModel.holds(line, "task:1"))
        assertEquals(emptyList<String>(), DayModel.holds(null, "loops"))
        assertEquals("1 thing needs you", DayModel.needWords(1))
        assertEquals("5 things need you", DayModel.needWords(5))
    }

    @Test
    fun `from an older server the cards that ask and what waits live are what needs the owner`() {
        val p = payload("""{"queue":{"first":["a"],"rest":["b"]}}""", card("a"), card("b"))
        assertEquals(listOf("a", "Allow it?"), DayModel.needs(p.line!!, cards(p), emptySet(), liveWaiting = listOf("Allow it?")))
    }
}
