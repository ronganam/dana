package io.github.ronganam.dana.ui.screens.review

import io.github.ronganam.dana.data.models.ReviewItem
import io.github.ronganam.dana.data.models.ReviewStats
import io.github.ronganam.dana.data.models.WeeklyReview
import io.github.ronganam.dana.ui.components.isolate
import java.time.DayOfWeek
import java.time.LocalDate
import java.time.format.DateTimeFormatter
import java.time.temporal.IsoFields
import java.util.Locale

/** A section of the review with its items, in the server's order. */
data class ReviewGroup(val key: String, val title: String, val items: List<ReviewItem>, val more: Int = 0) {
    val changes: Int get() = items.count { it.changes }
}

/** The weekly review's words (pure, tested in `ReviewWordsTest`). */
object ReviewWords {
    private val SHORT = DateTimeFormatter.ofPattern("EEE d MMM", Locale.ENGLISH)
    private val RANGE = DateTimeFormatter.ofPattern("d MMM", Locale.ENGLISH)

    /** The full name of each action, as the menu lists it (the server's ids stay the same). */
    private val LABELS = mapOf(
        "complete" to "Mark done", "reschedule" to "Give it a new date", "delete" to "Delete", "move_group" to "Move to another list",
        "keep" to "Keep as is", "remind_at_moment" to "Remind me at a good moment", "to_project" to "Make it a project note",
        "someday" to "Someday (no date)", "break_down" to "Break it down",
        "accept" to "Accept", "dismiss" to "Dismiss", "reach_out" to "Remind me to reach out", "snooze" to "Snooze until…",
    )

    /** The menu's words for [action]. */
    fun menuLabel(action: String): String = LABELS[action] ?: action.replace('_', ' ').replaceFirstChar { it.uppercase() }

    private fun day(iso: String?): LocalDate? = iso?.take(10)?.let { runCatching { LocalDate.parse(it) }.getOrNull() }

    private val WEEKDAY = DateTimeFormatter.ofPattern("EEEE", Locale.ENGLISH)

    /** A date in words relative to [today], short for a control: "Tomorrow", "Wednesday" (this week), "14 Dec". */
    fun dateWords(iso: String?, today: LocalDate): String? {
        val d = day(iso) ?: return null
        return when {
            d == today -> "Today"
            d == today.plusDays(1) -> "Tomorrow"
            d.isAfter(today) && d.isBefore(today.plusDays(7)) -> d.format(WEEKDAY)
            else -> d.format(RANGE)
        }
    }

    /** The proposed change as its trailing control says it: "New date · Mon 14 Dec", "Mark done", "Move to Work". */
    fun choiceLabel(item: ReviewItem, today: LocalDate): String {
        val date = dateWords(item.dueDate, today)
        return when (item.action) {
            "reschedule" -> date?.let { "Move to $it" } ?: "New date"
            "reach_out" -> date?.let { "Remind me $it" } ?: "Remind me"
            "snooze" -> date?.let { "Snooze to $it" } ?: "Snooze"
            "move_group" -> item.group?.takeIf { it.isNotBlank() }?.let { "Move to ${isolate(it)}" } ?: "Move"
            "keep" -> "Keep"
            "remind_at_moment" -> "Good moment"
            "to_project" -> "Project note"
            "someday" -> "Someday"
            "break_down" -> "Break it down"
            else -> menuLabel(item.action)
        }
    }

    /** Why an item is here, in words, and whether it slipped (warm). */
    fun why(item: ReviewItem): Pair<String, Boolean> = when (item.why) {
        "overdue" -> "Overdue" to true
        "snoozed_often" -> "Snoozed a lot" to true
        "stale" -> "Untouched for weeks" to false
        "worn_out" -> "Put off for too long" to true
        "old_suggestion" -> "Waiting on you" to false
        "drifting" -> "Been a while" to true
        "" -> "" to false
        else -> item.why.replace('_', ' ').replaceFirstChar { it.uppercase() } to false
    }

    /** Dana's reason, else the item's first fact that reads as words (a raw date like "due 2026-12-06" doesn't). */
    fun detail(item: ReviewItem): String =
        item.reason.trim().ifEmpty { item.facts.firstOrNull { !Regex("""\d{4}-\d{2}-\d{2}""").containsMatchIn(it) }.orEmpty() }

    /** The row's one supporting line: why it's here, then Dana's reason (or the item's first fact). */
    fun supporting(item: ReviewItem): String {
        val (why, _) = why(item)
        val more = detail(item)
        return listOf(why, more).filter { it.isNotBlank() }.joinToString(" · ")
    }

    /** "2026-W46" → "Week 46 · 9–15 Nov". */
    fun weekLabel(week: String?): String? {
        val m = Regex("""(\d{4})-W(\d{1,2})""").find(week ?: return null) ?: return week
        val (y, w) = m.destructured
        return runCatching {
            val monday = LocalDate.of(y.toInt(), 6, 1).with(IsoFields.WEEK_OF_WEEK_BASED_YEAR, w.toLong()).with(DayOfWeek.MONDAY)
            val sunday = monday.plusDays(6)
            val start = if (monday.month == sunday.month) monday.dayOfMonth.toString() else monday.format(RANGE)
            "Week ${w.toInt()} · $start–${sunday.format(RANGE)}"
        }.getOrDefault("Week ${w.toInt()}")
    }

    private fun n(count: Int, one: String, many: String = one + "s") = if (count == 1) "1 $one" else "$count $many"

    /**
     * The week in one sentence, counts as words: "You finished 5 things and added 8; 3 slipped past their date."
     * Null when nothing is known.
     */
    fun weekSentence(s: ReviewStats?): String? {
        s ?: return null
        val did = buildList {
            if (s.done > 0) add("finished ${n(s.done, "thing")}")
            if (s.created > 0) add("added ${s.created}")
        }
        val head = if (did.isEmpty()) null else "You " + did.joinToString(" and ")
        val slipped = when (s.overdue) {
            0 -> null
            1 -> "1 slipped past its date"
            else -> "${s.overdue} slipped past their date"
        }
        return when {
            head != null && slipped != null -> "$head; $slipped."
            head != null -> "$head, and nothing slipped."
            slipped != null -> slipped.replaceFirstChar { it.uppercase() } + "."
            else -> null
        }
    }

    fun applyLabel(changes: Int): String = when (changes) {
        0 -> "Nothing to apply"
        1 -> "Apply 1 change"
        else -> "Apply $changes changes"
    }

    /**
     * What a made change did, in words, from the choice the user applied ([chosen], with its date / list):
     * "Marked done", "Moved to Sunday", "Snoozed until 21 Dec"; the server's own words for an action this doesn't know.
     */
    fun outcomeLine(o: io.github.ronganam.dana.data.models.ReviewOutcome, chosen: ReviewItem?, today: LocalDate): String {
        if (!o.ok) return "Couldn't: " + (o.error?.trim()?.trimEnd('.') ?: "it failed")
        val date = dateWords(chosen?.dueDate, today)
        return when (o.action ?: chosen?.action) {
            "complete" -> "Marked done"
            "delete" -> "Deleted"
            "reschedule" -> date?.let { "Moved to $it" } ?: "Given a new date"
            "snooze" -> date?.let { "Snoozed until $it" } ?: "Snoozed"
            "reach_out" -> date?.let { "Reminder to reach out $it" } ?: "Reminder to reach out"
            "move_group" -> chosen?.group?.let { "Moved to ${isolate(it)}" } ?: "Moved to another list"
            "accept" -> "Accepted"
            "dismiss" -> "Dismissed"
            "remind_at_moment" -> "Dana reminds you at a good moment"
            "to_project" -> "Made a project note"
            "someday" -> "Moved to Someday"
            "break_down" -> o.result?.removePrefix("first step: ")?.substringBefore(" (due ")
                ?.takeIf { it.isNotBlank() }?.let { "First step added: $it" } ?: "First step added"
            else -> o.result?.takeIf { it.isNotBlank() } ?: "Done"
        }
    }

    /** "Done — 7 changes made" (or what happened when nothing or something failed). */
    fun doneTitle(r: WeeklyReview): String {
        val applied = r.applied ?: 0
        return when {
            applied == 0 && (r.failed ?: 0) > 0 -> "Nothing changed"
            applied == 0 -> "Done"
            else -> "Done — ${n(applied, "change")} made"
        }
    }

    /** The finished page's supporting line. */
    fun doneLine(r: WeeklyReview): String {
        val failed = r.failed ?: 0
        return listOfNotNull(
            weekLabel(r.week),
            failed.takeIf { it > 0 }?.let { "${n(it, "change")} couldn't be made" }
        ).joinToString(" · ")
    }

    /** What a section's tick reads: "2 of 3 to change", "Nothing to change". */
    fun sectionLine(g: ReviewGroup): String = when (g.changes) {
        0 -> "Nothing to change"
        g.items.size -> if (g.items.size == 1) "1 to change" else "All ${g.items.size} to change"
        else -> "${g.changes} of ${g.items.size} to change"
    }

    private val TYPE_TITLES = listOf("task" to "Reminders", "suggestion" to "Suggestions waiting", "person" to "People", "loop" to "Open loops")

    /**
     * The review's sections with their items: the server's `sections` in order
     * (by each item's `section`), anything else under "Other"; an older server
     * without sections is grouped by item type.
     */
    fun groups(r: WeeklyReview, items: List<ReviewItem>): List<ReviewGroup> {
        if (r.sections.isEmpty() && items.all { it.section == null }) {
            val known = TYPE_TITLES.map { (type, title) -> ReviewGroup(type, title, items.filter { it.type == type }) }
            val rest = items.filter { i -> TYPE_TITLES.none { it.first == i.type } }
            return (known + ReviewGroup("", "Other", rest)).filter { it.items.isNotEmpty() }
        }
        val listed = r.sections.map { s -> ReviewGroup(s.key, s.title.ifBlank { s.key.replace('_', ' ').replaceFirstChar { it.uppercase() } }, items.filter { it.section == s.key }, s.more) }
        val keys = r.sections.map { it.key }.toSet()
        val rest = items.filter { it.section !in keys }
        return (listed + ReviewGroup("", "Other", rest)).filter { it.items.isNotEmpty() }
    }
}
