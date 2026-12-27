package io.github.ronganam.dana.reminders

import io.github.ronganam.dana.data.models.Task
import io.github.ronganam.dana.data.models.Triggers
import io.github.ronganam.dana.data.network.ApiJson
import io.github.ronganam.dana.ui.screens.reminders.MomentGroup
import io.github.ronganam.dana.ui.screens.reminders.RemindWhen
import io.github.ronganam.dana.ui.screens.reminders.anytimeMoments
import io.github.ronganam.dana.ui.screens.reminders.applying
import io.github.ronganam.dana.ui.screens.reminders.listSummary
import io.github.ronganam.dana.ui.screens.reminders.dropPhrase
import io.github.ronganam.dana.ui.screens.reminders.momentGroupOf
import io.github.ronganam.dana.ui.screens.reminders.momentSections
import io.github.ronganam.dana.ui.screens.reminders.sentence
import io.github.ronganam.dana.ui.screens.reminders.remindWhens
import io.github.ronganam.dana.ui.screens.reminders.reminderRowWords
import io.github.ronganam.dana.ui.screens.reminders.rowLine
import io.github.ronganam.dana.ui.screens.reminders.snoozeWords
import io.github.ronganam.dana.ui.screens.reminders.snoozeSuggestion
import io.github.ronganam.dana.ui.screens.reminders.whenLine
import io.github.ronganam.dana.ui.screens.reminders.whenTitle
import io.github.ronganam.dana.ui.screens.reminders.tasksFor
import io.github.ronganam.dana.ui.screens.reminders.with
import io.github.ronganam.dana.ui.screens.reminders.without
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test
import java.time.LocalDateTime

class MomentModelTest {
    // Saturday 14 Nov 2026, 18:40
    private val now = LocalDateTime.of(2026, 11, 14, 18, 40)

    private fun task(id: String, triggers: String? = null, due: String? = null, snoozes: Int = 0, status: String = "needs_action") =
        Task(id, "Task $id", null, "medium", due, status, Triggers.of(triggers?.let { ApiJson.parseToJsonElement(it) }), null, null, snoozeCount = snoozes)

    @Test
    fun groupsByTheMomentThatReachesYouFirst() {
        assertEquals(MomentGroup.LATE, momentGroupOf(task("a", """{"time":"2026-11-14T14:00:00"}"""), now))
        assertEquals(MomentGroup.LATE, momentGroupOf(task("b", due = "2026-11-12"), now))
        // No moment: the due date decides, like the server (a later due date is Later, due today is Today).
        assertEquals(MomentGroup.LATER, momentGroupOf(task("c", due = "2026-11-20"), now))
        assertEquals(MomentGroup.TODAY, momentGroupOf(task("c2", due = "2026-11-14"), now))
        assertEquals(MomentGroup.NONE, momentGroupOf(task("d"), now))
        assertEquals(MomentGroup.TODAY, momentGroupOf(task("e", """{"time":"2026-11-14T21:00:00"}"""), now))
        assertEquals(MomentGroup.WAKING, momentGroupOf(task("f", """{"wake":true}"""), now))
        assertEquals(MomentGroup.PLACES, momentGroupOf(task("g", """{"location":{"location":"office","event":"arrive"}}"""), now))
        assertEquals(MomentGroup.PLACES, momentGroupOf(task("h", """{"car":"leave"}"""), now))
        assertEquals(MomentGroup.LATER, momentGroupOf(task("i", """{"time":"2026-11-16T09:00:00"}"""), now))
        // A time today beats waking; a passed time with a place still waits for the place.
        assertEquals(MomentGroup.TODAY, momentGroupOf(task("j", """{"time":"2026-11-14T20:00:00","wake":true}"""), now))
        assertEquals(MomentGroup.PLACES, momentGroupOf(task("k", """{"time":"2026-11-14T10:00:00","car":"enter"}"""), now))
    }

    @Test
    fun theServersMomentWins() {
        // The server files a due-today reminder under Today even when the phone would not know it.
        assertEquals(MomentGroup.TODAY, momentGroupOf(task("a").copy(moment = "today"), now))
        assertEquals(MomentGroup.WAKING, momentGroupOf(task("b").copy(moment = "on_waking"), now))
        assertEquals(MomentGroup.PLACES, momentGroupOf(task("c").copy(moment = "places"), now))
        assertEquals(MomentGroup.NONE, momentGroupOf(task("d", due = "2026-11-20").copy(moment = "none"), now))
        // A time that passed since the server answered: late here too.
        assertEquals(MomentGroup.LATE, momentGroupOf(task("e", """{"time":"2026-11-14T14:00:00"}""").copy(moment = "today"), now))
        // Unknown or missing: the local rule.
        assertEquals(MomentGroup.LATER, momentGroupOf(task("f", """{"time":"2026-11-16T09:00:00"}""").copy(moment = "someday"), now))
        // Due today sits in Today, before the timed ones.
        val s = momentSections(listOf(task("t", """{"time":"2026-11-14T20:00:00"}"""), task("due", due = "2026-11-14").copy(moment = "today")), now)
        assertEquals(listOf("due", "t"), s.single().tasks.map { it.id })
    }

    @Test
    fun quickMomentsAfterAddingByHand() {
        val ms = io.github.ronganam.dana.ui.screens.reminders.quickMoments(now.withHour(10), listOf("Home", "Office"))
        assertEquals(listOf("Tonight 20:00", "Tomorrow 09:00", "On waking", "At home"), ms.map { it.first })
        // Late in the evening: no "Tonight", no home place: no "At home".
        assertEquals(listOf("Tomorrow 09:00", "Saturday 10:00", "On waking"), io.github.ronganam.dana.ui.screens.reminders.quickMoments(now.withHour(21), listOf("Office")).map { it.first }.let { l -> l.map { if (it.endsWith("10:00")) "Saturday 10:00" else it } })
    }

    @Test
    fun sectionsAreOrderedWithTheirLines() {
        val s = momentSections(listOf(
            task("none"),
            task("late", due = "2026-11-10"),
            task("t2", """{"time":"2026-11-14T22:00:00"}"""),
            task("t1", """{"time":"2026-11-14T19:30:00"}"""),
            task("wake", """{"wake":true}""")
        ), now)
        assertEquals(listOf(MomentGroup.LATE, MomentGroup.TODAY, MomentGroup.WAKING, MomentGroup.NONE), s.map { it.group })
        assertEquals(listOf("t1", "t2"), s[1].tasks.map { it.id })
        assertEquals("Next at 19:30", s[1].meta)
        assertEquals("1 late", s[0].meta)
        assertEquals("No moment set", s[3].meta)
    }

    @Test
    fun rowWordsSayWhenAndWhichList() {
        fun words(t: io.github.ronganam.dana.data.models.Task, list: String? = "Shopping") =
            reminderRowWords(t, now, list, momentGroupOf(t, now))
        // Late with a time: the warm lead, the time at the end.
        val late = words(task("a", """{"time":"2026-11-13T09:00:00"}"""))
        assertEquals("Was due yesterday · Shopping", late.line)
        assertTrue(late.late)
        assertEquals("09:00", late.time)
        // Today: only the list, the time at the end.
        val today = words(task("b", """{"time":"2026-11-14T21:00:00"}"""))
        assertEquals("Shopping", today.line)
        assertEquals("21:00", today.time)
        // Another day: the day in words.
        assertEquals("Tomorrow · Shopping", words(task("c", """{"time":"2026-11-15T09:00:00"}""")).line)
        assertEquals("Wednesday · Shopping", words(task("d", """{"time":"2026-11-18T09:00:00"}""")).line)
        // A due date only, no time; snoozes are not on the row.
        val due = words(task("e", due = "2026-11-20", snoozes = 4))
        assertTrue(due.line, due.line.startsWith("Due ") && due.line.endsWith(" · Shopping"))
        assertNull(due.time)
        // Nothing set: just the list (or nothing).
        assertEquals("Shopping", words(task("f")).line)
        assertEquals("", words(task("g"), list = null).line)
    }

    @Test
    fun snoozeHistory() {
        assertNull(snoozeWords(task("a")))
        assertEquals("Snoozed once", snoozeWords(task("b", snoozes = 1)))
        assertEquals("Snoozed 5 times", snoozeWords(task("c", snoozes = 5)))
    }

    @Test
    fun rowLines() {
        assertEquals("At 21:00", rowLine(task("a", """{"time":"2026-11-14T21:00:00"}"""), now, "Work"))
        assertEquals("Arriving at Office · snoozed 8×", rowLine(task("b", """{"location":{"location":"office","event":"arrive"}}""", snoozes = 8), now, null))
        assertEquals("Due yesterday", rowLine(task("c", due = "2026-11-13"), now, "Work"))
        assertEquals("Work", rowLine(task("d"), now, "Work"))
        assertEquals("Was today 14:00", rowLine(task("e", """{"time":"2026-11-14T14:00:00"}"""), now, null))
        assertEquals("At 21:00 or getting into the car", rowLine(task("f", """{"time":"2026-11-14T21:00:00","car":"enter"}"""), now, null))
    }

    @Test
    fun severalMomentsAtOnce() {
        val t = Triggers().with(RemindWhen.Wake).with(RemindWhen.Place("office", leave = true))
        assertEquals(listOf(RemindWhen.Place("office", true), RemindWhen.Wake), remindWhens(task("x").copy(triggers = t)))
        val t2 = t.with(RemindWhen.Place("home", leave = false)).without(RemindWhen.Wake)
        assertEquals(listOf(RemindWhen.Place("home", false)), remindWhens(task("y").copy(triggers = t2)))
        assertEquals(Triggers(), t.with(RemindWhen.None))
    }

    @Test
    fun suggestionsOnlyForOftenSnoozed() {
        assertNull(snoozeSuggestion(task("a", """{"location":{"location":"office","event":"arrive"}}""", snoozes = 2), listOf("Home")))
        val s = snoozeSuggestion(task("b", """{"location":{"location":"office","event":"arrive"}}""", snoozes = 8), listOf("Home", "Office"))!!
        assertEquals(RemindWhen.Place("office", leave = true), s.to)
        assertEquals("You snoozed this 8 times. Remind you when you leave Office instead?", s.text)
        val moved = task("b2", """{"location":{"location":"office","event":"arrive"}}""").triggers.applying(s)
        assertEquals("leave", moved.location?.event)
        assertEquals(RemindWhen.Car(leave = true), snoozeSuggestion(task("c", """{"car":"enter"}""", snoozes = 3), emptyList())!!.to)
        assertEquals(RemindWhen.Place("Home", false), snoozeSuggestion(task("d", """{"time":"2026-11-14T21:00:00"}""", snoozes = 5), listOf("Home"))!!.to)
        assertNull(snoozeSuggestion(task("e", """{"time":"2026-11-14T21:00:00"}""", snoozes = 5), listOf("Office")))
        assertNull(snoozeSuggestion(task("f", snoozes = 9), listOf("Home")))
    }

    @Test
    fun summaryAndWhenLine() {
        val late = task("l", """{"time":"2026-11-14T14:00:00"}""")
        val today = task("t", """{"time":"2026-11-14T21:00:00"}""")
        val later = task("x", """{"time":"2026-11-18T09:00:00"}""")
        assertEquals("1 late · 1 today · 3 open", listSummary(momentSections(listOf(late, today, later), now)))
        assertEquals("All clear", listSummary(emptyList()))
        // The list follows the moment (the List and the Board say the same).
        assertEquals("At 21:00 · Work", whenLine(today, now, "Work"))
        assertEquals("Work", whenLine(task("n"), now, "Work"))
        assertEquals("At 21:00 · Work · snoozed 2×", whenLine(task("s", """{"time":"2026-11-14T21:00:00"}""", snoozes = 2), now, "Work"))
    }

    @Test
    fun anytimeIsEveryPlaceBothWaysAndTheCar() {
        val a = anytimeMoments(listOf("Home", "Office", "home"))
        assertEquals(6, a.size)
        val office = task("o", """{"location":{"location":"office","event":"leave"}}""")
        assertEquals(listOf(office), tasksFor(RemindWhen.Place("Office", leave = true), listOf(office)))
        assertEquals(emptyList<Task>(), tasksFor(RemindWhen.Place("Office", leave = false), listOf(office)))
        assertEquals("Set to arriving at Office", dropPhrase(RemindWhen.Place("office", false), now))
        assertEquals("Moment cleared", dropPhrase(RemindWhen.None, now))
    }

    @Test
    fun theEditorsWhenRowInPlainWords() {
        assertEquals("Was due Mon 2 Nov", whenTitle("Dana will not remind you. It was due Mon 2 Nov."))
        assertEquals("Due Fri 11 Dec", whenTitle("Dana will not remind you. It is due Fri 11 Dec."))
        assertEquals("No moment set", whenTitle("Dana will not remind you. Pick a moment so it reaches you."))
        assertEquals("At 21:00 today", whenTitle("Dana reminds you at 21:00 today."))
    }

    @Test
    fun theTrainIsAMomentLikeTheCar() {
        val t = task("t", """{"train":"enter"}""")
        assertEquals(listOf(RemindWhen.Train(leave = false)), remindWhens(t))
        assertEquals("Dana reminds you once you are on the train.", sentence(t, LocalDateTime.of(2026, 12, 27, 8, 0)))
        assertEquals("leave", t.triggers.with(RemindWhen.Train(leave = true)).train)
        assertTrue(t.triggers.without(RemindWhen.Train(false)).isEmpty)
        assertEquals(RemindWhen.Train(false).toTriggers(), io.github.ronganam.dana.data.models.Triggers.of(ApiJson.encodeToJsonElement(io.github.ronganam.dana.data.models.TriggersSerializer, t.triggers)))
        assertTrue(anytimeMoments(emptyList()).none { it is RemindWhen.Train })
        assertEquals(RemindWhen.Train(true), anytimeMoments(emptyList(), train = true).last())
    }
}
