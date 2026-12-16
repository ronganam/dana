package io.github.ronganam.dana.ui.screens.review

import io.github.ronganam.dana.data.models.ReviewItem
import io.github.ronganam.dana.data.models.ReviewMoney
import io.github.ronganam.dana.data.models.ReviewOutcome
import io.github.ronganam.dana.data.models.ReviewResult
import io.github.ronganam.dana.data.models.ReviewStats
import io.github.ronganam.dana.data.models.WeeklyReview
import io.github.ronganam.dana.data.network.PeopleApi
import io.github.ronganam.dana.ui.components.isolate
import io.github.ronganam.dana.ui.components.quoted
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Test
import java.time.LocalDate

/** The weekly review's words and the review it reads (`GET /api/review/latest`). */
class ReviewWordsTest {
    private val today = LocalDate.of(2026, 12, 7) // a Monday

    @Test
    fun theWeekAndWhatApplyDoes() {
        assertEquals("Week 50 · 7–13 Dec", ReviewWords.weekLabel("2026-W50"))
        assertEquals("Week 49 · 30 Nov–6 Dec", ReviewWords.weekLabel("2026-W49"))
        val move = ReviewItem(ref = "a", action = "reschedule", enabled = true)
        val delete = ReviewItem(ref = "b", action = "delete", enabled = true)
        assertEquals("Apply 1 change", ReviewWords.applyLabel(listOf(move)))
        // A deletion is never one of "the changes".
        assertEquals("Apply 2 changes and 1 deletion", ReviewWords.applyLabel(listOf(move, move.copy(ref = "c"), delete)))
        assertEquals("Delete 1 thing", ReviewWords.applyLabel(listOf(delete)))
        assertEquals("Nothing to apply", ReviewWords.applyLabel(listOf(delete.copy(enabled = false))))
        assertEquals("10 added · 2 late", ReviewWords.countsLine(ReviewStats(created = 10, overdue = 2)))
        assertEquals("4 less than a usual week", ReviewWords.spendLine(ReviewMoney(spent = 6, usual = 10)) { "$it" })
        assertEquals("About a usual week", ReviewWords.spendLine(ReviewMoney(spent = 100, usual = 101)) { "$it" })
    }

    @Test
    fun aVerbOrTheThingItself() {
        assertEquals("Give 3 reminders new dates", ReviewWords.groupTitle("reschedule", "task", 3))
        assertEquals("Save 2 details about people", ReviewWords.groupTitle("accept", "person_proposal", 2))
        val passport = ReviewItem(type = "task", title = "Renew the passport", action = "remind_at_moment", enabled = true)
        assertEquals("Comes back at a good moment", ReviewWords.willDo(passport, today))
        assertEquals("Moves to tomorrow", ReviewWords.willDo(passport.copy(action = "reschedule", dueDate = "2026-12-08"), today))
        assertEquals("Dana reminds you to reach out on Wednesday", ReviewWords.willDo(passport.copy(action = "reach_out", dueDate = "2026-12-09"), today))
        assertEquals("Stays as it is", ReviewWords.willDo(passport.copy(enabled = false), today))
        assertEquals("Delete ${quoted("Renew the passport")}?", ReviewWords.question(passport.copy(action = "delete")))
        assertEquals("Robin's birthday", ReviewWords.shortName(ReviewItem(type = "person_proposal", title = "Save Robin's birthday")))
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
    fun whyAndFacts() {
        val late = ReviewItem(why = "overdue", facts = listOf("due 2026-12-06 (1 days ago)", "snoozed 3 times"))
        assertEquals("Overdue" to true, ReviewWords.why(late))
        assertEquals("Due 6 Dec (1 days ago) · Snoozed 3 times", ReviewWords.facts(late).filter { it !in "\u2068\u2069" })
        assertEquals("Overdue", ReviewWords.facts(late.copy(facts = emptyList())))
        assertEquals("Waiting on you" to false, ReviewWords.why(ReviewItem(why = "old_suggestion")))
    }

    @Test
    fun outcomesInWords() {
        val moved = ReviewItem(ref = "a", action = "reschedule", dueDate = "2026-12-13")
        assertEquals("Moved to Sunday", ReviewWords.outcomeLine(ReviewOutcome("a", "reschedule", ok = true), moved, today))
        assertEquals("Marked done", ReviewWords.outcomeLine(ReviewOutcome("b", "complete", ok = true), null, today))
        assertEquals("Couldn't: Not found", ReviewWords.outcomeLine(ReviewOutcome("c", "delete", ok = false, error = "Not found."), null, today))
        assertEquals("Ran the add-on", ReviewWords.outcomeLine(ReviewOutcome("d", "addon_thing", ok = true, result = "Ran the add-on"), null, today))
        assertEquals("3 changes made", ReviewWords.doneTitle(WeeklyReview(result = ReviewResult(applied = 3))))
        assertEquals("Nothing changed", ReviewWords.doneTitle(WeeklyReview(result = ReviewResult(applied = 0, failed = 2))))
        assertEquals("1 change couldn't be made.", ReviewWords.failedLine(WeeklyReview(result = ReviewResult(applied = 2, failed = 1))))
        // Something dealt with since isn't a failure.
        val since = ReviewOutcome("e", "dismiss", ok = false, error = "suggestion is no longer pending")
        assertEquals("Already dealt with, nothing to change", ReviewWords.outcomeLine(since, null, today))
        assertEquals("1 was already dealt with.", ReviewWords.failedLine(WeeklyReview(result = ReviewResult(applied = 2, failed = 1, items = listOf(since)))))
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
