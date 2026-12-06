package io.github.ronganam.dana.ui.screens.review

import io.github.ronganam.dana.data.models.ReviewItem
import io.github.ronganam.dana.data.models.ReviewOutcome
import io.github.ronganam.dana.data.models.ReviewResult
import io.github.ronganam.dana.data.models.ReviewSection
import io.github.ronganam.dana.data.models.ReviewStats
import io.github.ronganam.dana.data.models.WeeklyReview
import io.github.ronganam.dana.data.network.PeopleApi
import io.github.ronganam.dana.ui.components.isolate
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Test
import java.time.LocalDate

/** The weekly review's words, its sections and the review it reads (`GET /api/review/latest`). */
class ReviewWordsTest {
    private val today = LocalDate.of(2026, 12, 7) // a Monday

    @Test
    fun theWeekAsASentence() {
        assertEquals("You finished 5 things and added 14; 7 slipped past their date.", ReviewWords.weekSentence(ReviewStats(done = 5, created = 14, overdue = 7)))
        assertEquals("You finished 1 thing, and nothing slipped.", ReviewWords.weekSentence(ReviewStats(done = 1)))
        assertEquals("1 slipped past its date.", ReviewWords.weekSentence(ReviewStats(overdue = 1)))
        assertNull(ReviewWords.weekSentence(ReviewStats()))
        assertEquals("Week 50 · 7–13 Dec", ReviewWords.weekLabel("2026-W50"))
        assertEquals("Week 49 · 30 Nov–6 Dec", ReviewWords.weekLabel("2026-W49"))
        assertEquals("Apply 1 change", ReviewWords.applyLabel(1))
        assertEquals("Apply 9 changes", ReviewWords.applyLabel(9))
    }

    @Test
    fun datesAreShortAndRelative() {
        assertEquals("Today", ReviewWords.dateWords("2026-12-07", today))
        assertEquals("Tomorrow", ReviewWords.dateWords("2026-12-08", today))
        assertEquals("Sunday", ReviewWords.dateWords("2026-12-13", today))
        assertEquals("21 Dec", ReviewWords.dateWords("2026-12-21", today))
        assertEquals("1 Dec", ReviewWords.dateWords("2026-12-01", today))
        assertNull(ReviewWords.dateWords(null, today))
    }

    @Test
    fun theChoiceAsItsControlSaysIt() {
        fun item(action: String, due: String? = null, group: String? = null) = ReviewItem(ref = "r", type = "task", action = action, dueDate = due, group = group)
        assertEquals("Move to Sunday", ReviewWords.choiceLabel(item("reschedule", "2026-12-13"), today))
        assertEquals("New date", ReviewWords.choiceLabel(item("reschedule"), today))
        assertEquals("Snooze to 21 Dec", ReviewWords.choiceLabel(item("snooze", "2026-12-21"), today))
        assertEquals("Remind me Wednesday", ReviewWords.choiceLabel(item("reach_out", "2026-12-09"), today))
        assertEquals("Move to ${isolate("Shopping")}", ReviewWords.choiceLabel(item("move_group", group = "Shopping"), today))
        assertEquals("Mark done", ReviewWords.choiceLabel(item("complete"), today))
        assertEquals("Keep", ReviewWords.choiceLabel(item("keep"), today))
        // The menu offers the server's actions, else the known ones for the type.
        assertEquals(listOf("reach_out", "keep"), ReviewItem(type = "person").choices)
        assertEquals(listOf("complete", "snooze", "keep"), ReviewItem(type = "task", actions = listOf("complete", "snooze", "keep")).choices)
    }

    @Test
    fun whyAndDetail() {
        val late = ReviewItem(why = "overdue", facts = listOf("due 2026-12-06 (1 days ago)", "snoozed 3 times"))
        assertEquals("Overdue" to true, ReviewWords.why(late))
        // A raw date fact doesn't read as words: the next one does.
        assertEquals("snoozed 3 times", ReviewWords.detail(late))
        assertEquals("Overdue · Sunday is clear", ReviewWords.supporting(late.copy(reason = "Sunday is clear")))
        assertEquals("Waiting on you" to false, ReviewWords.why(ReviewItem(why = "old_suggestion")))
    }

    @Test
    fun outcomesInWords() {
        val moved = ReviewItem(ref = "a", action = "reschedule", dueDate = "2026-12-13")
        assertEquals("Moved to Sunday", ReviewWords.outcomeLine(ReviewOutcome("a", "reschedule", ok = true), moved, today))
        assertEquals("Marked done", ReviewWords.outcomeLine(ReviewOutcome("b", "complete", ok = true), null, today))
        assertEquals("Couldn't: Not found", ReviewWords.outcomeLine(ReviewOutcome("c", "delete", ok = false, error = "Not found."), null, today))
        assertEquals("Ran the add-on", ReviewWords.outcomeLine(ReviewOutcome("d", "addon_thing", ok = true, result = "Ran the add-on"), null, today))
        assertEquals("Done — 3 changes made", ReviewWords.doneTitle(WeeklyReview(result = ReviewResult(applied = 3))))
        assertEquals("Nothing changed", ReviewWords.doneTitle(WeeklyReview(result = ReviewResult(applied = 0, failed = 2))))
        assertEquals("Week 50 · 7–13 Dec · 1 change couldn't be made", ReviewWords.doneLine(WeeklyReview(week = "2026-W50", result = ReviewResult(applied = 2, failed = 1))))
    }

    @Test
    fun sectionsInTheServersOrder() {
        val items = listOf(
            ReviewItem(ref = "1", type = "person", section = "people", action = "reach_out", enabled = true),
            ReviewItem(ref = "2", type = "task", section = "tasks", action = "complete", enabled = true),
            ReviewItem(ref = "3", type = "task", section = "tasks", action = "keep"),
            ReviewItem(ref = "4", type = "thing", section = "school", action = "keep"),
        )
        val r = WeeklyReview(sections = listOf(ReviewSection("tasks", "Reminders that slipped"), ReviewSection("people", "")))
        val groups = ReviewWords.groups(r, items)
        assertEquals(listOf("Reminders that slipped", "People", "Other"), groups.map { it.title })
        assertEquals("1 of 2 to change", ReviewWords.sectionLine(groups[0]))
        assertEquals("1 to change", ReviewWords.sectionLine(groups[1]))
        assertEquals("Nothing to change", ReviewWords.sectionLine(groups[2]))
        // An older server without sections: grouped by type.
        val old = ReviewWords.groups(WeeklyReview(), items.map { it.copy(section = null) })
        assertEquals(listOf("Reminders", "People", "Other"), old.map { it.title })
    }

    @Test
    fun readsTheReview() {
        val r = PeopleApi.reviewOf(
            """
            {"review": {"id": "rv1", "week": "2026-W50", "status": "applied", "headline": "A good week", "summary": ["Lighter next week"],
              "groups": ["General", "Shopping"],
              "items": [{"ref": "t1", "type": "task", "title": "Book the dentist", "why": "overdue", "facts": ["due 2026-12-01"],
                         "action": "reschedule", "due_date": "2026-12-13", "enabled": true, "section": "tasks",
                         "actions": ["reschedule", "complete", "snooze", "keep"]}],
              "sections": [{"key": "tasks", "title": "Reminders that slipped", "count": 1, "more": 2}],
              "stats": {"done": 4, "done_titles": ["Renew the passport"], "created": 9, "open": 12, "overdue": 3},
              "next_week": {"events": 6, "busiest": {"weekday": "Wednesday", "count": 3}},
              "result": {"applied": 1, "failed": 0, "items": [{"ref": "t1", "action": "reschedule", "ok": true, "result": "Moved"}]}}}
            """.trimIndent()
        )!!
        assertEquals("applied", r.status)
        assertEquals(listOf("reschedule", "complete", "snooze", "keep"), r.items.single().choices)
        assertEquals("tasks", r.items.single().section)
        assertEquals(2, r.sections.single().more)
        assertEquals(4, r.stats?.done)
        assertEquals("Wednesday", r.nextWeek?.busiest?.weekday)
        assertEquals(1, r.applied)
        assertEquals("Moved", r.result?.items?.single()?.result)
    }
}
