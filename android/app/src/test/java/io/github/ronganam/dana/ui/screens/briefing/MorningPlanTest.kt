package io.github.ronganam.dana.ui.screens.briefing

import io.github.ronganam.dana.data.models.MorningBriefing
import io.github.ronganam.dana.data.network.ApiJson
import io.github.ronganam.dana.data.network.PeopleApi
import io.github.ronganam.dana.data.network.SuggestionList
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.jsonObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test
import java.time.LocalDate

/** What the Morning page shows, from the fixture the web's test reads too (`server/tests/fixtures/moments_web.json`). */
class MorningPlanTest {
    private val today = LocalDate.of(2026, 12, 9)
    private val fixture: JsonObject = ApiJson.parseToJsonElement(checkNotNull(javaClass.classLoader!!.getResource("moments_web.json")).readText()).jsonObject
    private fun briefing(key: String): MorningBriefing = PeopleApi.briefingDayOf("""{"briefing":${fixture[key]}}""")!!
    private val suggestions = ApiJson.decodeFromJsonElement(SuggestionList.serializer(), fixture["suggestions"]!!).items

    @Test
    fun pointsCarryWhatTheyAreAbout() {
        val m = MorningPlanner.plan(briefing("briefing"), suggestions, today).matters
        // The day and the sky, drawn elsewhere on the page, come last.
        assertEquals(
            listOf(MorningKind.REPLY, MorningKind.BILL, MorningKind.BIRTHDAY, MorningKind.UNUSUAL, MorningKind.EVENT, MorningKind.WEATHER), m.map { it.kind }
        )
        assertEquals(MorningAct.DoneLoop("l1", "Sign the lease"), m[0].done)
        assertEquals("Sign the lease", m[0].supporting)
        assertNull(m[4].open)
    }

    @Test
    fun nothingIsSaidTwice() {
        val plan = MorningPlanner.plan(briefing("briefing"), suggestions, today)
        val said = plan.matters.map { it.ref }.filter { it.isNotEmpty() }.toSet()
        val below = plan.needs + plan.also.flatMap { it.rows }
        assertTrue(below.none { it.ref in said })
        assertEquals(listOf(MorningKind.JOB, MorningKind.WATCH_OK, MorningKind.LATE), plan.needs.take(3).map { it.kind })
        assertEquals(9, plan.moreLoops)
        assertEquals("16 notifications need you", plan.inbox?.title)
    }

    @Test
    fun finishedHereOrSomewhereElse() {
        val here = MorningPlanner.plan(briefing("briefing"), suggestions, today, handled = setOf("loops/l1")).matters[0]
        assertTrue(here.handled && here.here)
        // The live briefing: the loop was closed since it was made.
        val gone = MorningPlanner.plan(briefing("briefing_live"), suggestions, today).matters[0]
        assertTrue(gone.handled)
        assertFalse(gone.here || gone.warm)
    }

    @Test
    fun theDayWithItsFreeStretches() {
        val b = briefing("briefing")
        val day = MorningPlanner.day(b, 8 * 60 + 20)
        assertEquals(2, day.allDay.size)
        assertEquals(DayEntry.Now(8 * 60 + 20, freeUntil = 9 * 60 + 30, over = false), day.entries.first())
        assertEquals(listOf("Free 09:45–11:00", "Free 13:30–16:15", "Free 16:45–18:00"), day.entries.filterIsInstance<DayEntry.Free>().map { MorningWords.freeLine(it) })
        assertEquals("Standup", day.entries.filterIsInstance<DayEntry.Line>().single { it.next }.line.title)
        // In the afternoon what is over folds away; another day has no "now".
        assertTrue(MorningPlanner.day(b, 15 * 60).earlier.size > 1)
        assertTrue(MorningPlanner.day(b, null).entries.none { it is DayEntry.Now })
        assertTrue(MorningPlanner.day(briefing("briefing_quiet"), 8 * 60).entries.none { it is DayEntry.Line })
    }
}
