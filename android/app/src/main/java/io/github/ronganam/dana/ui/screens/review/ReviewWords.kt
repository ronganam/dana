package io.github.ronganam.dana.ui.screens.review

import io.github.ronganam.dana.data.models.ReviewDay
import io.github.ronganam.dana.data.models.ReviewItem
import io.github.ronganam.dana.data.models.ReviewMoney
import io.github.ronganam.dana.data.models.ReviewStats
import io.github.ronganam.dana.data.models.WeeklyReview
import io.github.ronganam.dana.ui.components.isolate
import io.github.ronganam.dana.ui.components.quoted
import java.time.DayOfWeek
import java.time.LocalDate
import java.time.format.DateTimeFormatter
import java.time.temporal.IsoFields
import java.util.Locale

/** The weekly review's words (pure, tested in `ReviewWordsTest`). */
object ReviewWords {
    private val SHORT = DateTimeFormatter.ofPattern("EEE d MMM", Locale.ENGLISH)
    private val RANGE = DateTimeFormatter.ofPattern("d MMM", Locale.ENGLISH)

    /** The full name of each action, as the menu lists it (the server's ids stay the same). */
    private val LABELS = mapOf(
        "complete" to "Mark done", "reschedule" to "Give it a new date", "delete" to "Delete", "move_group" to "Move to another list",
        "keep" to "Keep as is", "remind_at_moment" to "Remind me at a good moment", "to_project" to "Make it a project note",
        "someday" to "Someday (no date)", "break_down" to "Break it down",
        "accept" to "Accept", "dismiss" to "Dismiss", "target" to "Set a monthly target", "done" to "Mark done", "reach_out" to "Remind me to reach out", "snooze" to "Snooze until…",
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

    /** "Tomorrow" inside a sentence is "tomorrow"; a weekday keeps its capital. */
    private fun inSentence(date: String?): String? = date?.let { if (it == "Today" || it == "Tomorrow") it.lowercase() else it }

    /** The proposed change as its trailing control says it: "New date · Mon 14 Dec", "Mark done", "Move to Work". */
    fun choiceLabel(item: ReviewItem, today: LocalDate): String {
        val date = inSentence(dateWords(item.dueDate, today))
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
            "accept" -> when (item.type) { "person_proposal" -> "Save it"; "suggestion" -> "Add it"; else -> "Accept" }
            else -> menuLabel(item.action)
        }
    }

    /** What Dana does with one item, as a line under its name: "Moves to tomorrow", "Gets a first step". */
    fun willDo(item: ReviewItem, today: LocalDate): String {
        if (!item.changes) return "Stays as it is"
        val date = inSentence(dateWords(item.dueDate, today))
        return when (item.action) {
            "reschedule" -> date?.let { "Moves to $it" } ?: "Gets a new date"
            "reach_out" -> "Dana reminds you to reach out" + (date?.let { if (it == "today" || it == "tomorrow") " $it" else " on $it" } ?: "")
            "snooze" -> date?.let { "Snoozed until $it" } ?: "Snoozed"
            "move_group" -> item.group?.takeIf { it.isNotBlank() }?.let { "Moves to ${isolate(it)}" } ?: "Moves to another list"
            "remind_at_moment" -> "Comes back at a good moment"
            "to_project" -> "Becomes a project note"
            "someday" -> "Moves to Someday"
            "break_down" -> "Gets a first step"
            "complete" -> "Gets marked done"
            "done" -> "Gets closed"
            "delete" -> "Will be deleted"
            "dismiss" -> "Gets dismissed"
            "accept" -> when (item.type) { "person_proposal" -> "Gets saved"; "suggestion" -> "Gets added"; else -> "Accepted" }
            else -> choiceLabel(item, today)
        }
    }

    /** An item's name in a group that already says "Save": "Robin's birthday". */
    fun shortName(item: ReviewItem): String =
        if (item.type == "person_proposal") item.title.removePrefix("Save ").replaceFirstChar { it.uppercase() } else item.title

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

    private val ISO = Regex("""\d{4}-\d{2}-\d{2}""")

    /** A fact in words: "due 2026-12-02 (10 days ago)" → "Due 2 Dec (10 days ago)". */
    fun fact(text: String): String =
        ISO.replace(text.trim()) { m -> day(m.value)?.format(RANGE) ?: m.value }.replaceFirstChar { it.uppercase() }

    /** Everything known about an item as one line: its facts in words ("Overdue" only when nothing says more). */
    fun facts(item: ReviewItem): String = item.facts.filter { it.isNotBlank() }.joinToString(" · ") { isolate(fact(it)) }.ifBlank { why(item).first }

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

    /** What Apply will do, deletions said apart: "Apply 11 changes", "Apply 11 changes and 1 deletion". */
    fun applyLabel(items: List<ReviewItem>): String {
        val deletes = items.count { it.changes && it.action == "delete" }
        val changes = items.count { it.changes } - deletes
        return when {
            changes == 0 && deletes == 0 -> "Nothing to apply"
            changes == 0 -> "Delete ${n(deletes, "thing")}"
            deletes == 0 -> "Apply ${n(changes, "change")}"
            else -> "Apply ${n(changes, "change")} and ${n(deletes, "deletion")}"
        }
    }

    /** A verb group's row: what Dana does with how many. [type] is the items' type (accepting a detail isn't accepting a suggestion). */
    fun groupTitle(action: String, type: String, count: Int): String {
        val many = count != 1
        val them = if (type == "task") (if (many) "$count reminders" else "a reminder") else if (many) "$count things" else "one thing"
        return when (action) {
            "reschedule" -> if (many) "Give $them new dates" else "Give $them a new date"
            "complete" -> "Mark $them done"
            "delete" -> "Delete $them"
            "move_group" -> if (many) "Move $them to other lists" else "Move $them to another list"
            "remind_at_moment" -> "Bring back $them at a good moment"
            "to_project" -> if (many) "Turn $them into project notes" else "Turn $them into a project note"
            "someday" -> "Move $them to Someday"
            "break_down" -> "Find a first step for $them"
            "reach_out" -> if (many) "Remind you to reach out to $count people" else "Remind you to reach out to someone"
            "snooze" -> "Snooze $them"
            "accept" -> when (type) {
                "person_proposal" -> if (many) "Save $count details about people" else "Save a detail about someone"
                "suggestion" -> if (many) "Add $count suggestions" else "Add a suggestion"
                else -> "Accept $them"
            }
            "dismiss" -> if (type == "suggestion") if (many) "Dismiss $count old suggestions" else "Dismiss an old suggestion" else "Dismiss $them"
            "done" -> if (many) "Close $count open loops" else "Close an open loop"
            else -> menuLabel(action) + ": " + n(count, "thing")
        }
    }

    /** The yes of a proposal that waits for it. */
    fun yes(item: ReviewItem): String = when (item.action) {
        "delete" -> "Delete"
        "target" -> "Set target"
        "accept" -> if (item.type == "saving") "Go for it" else "Accept"
        else -> menuLabel(item.action)
    }

    /** The question a proposal asks, naming what it is about: "Delete ‘Call the bank’?". */
    fun question(item: ReviewItem): String = quoted(item.title).let { what ->
        when (item.action) {
            "delete" -> "Delete $what?"
            "target" -> "Set a monthly target for $what?"
            "accept" -> if (item.type == "saving") "Go for $what?" else "Accept $what?"
            else -> "${menuLabel(item.action)}: $what?"
        }
    }

    fun events(count: Int): String = if (count == 0) "nothing planned" else n(count, "event")

    /** "Tuesday 15 Dec". */
    fun weekday(d: ReviewDay): String = day(d.date)?.let { "${it.format(WEEKDAY)} ${it.format(RANGE)}" } ?: d.weekday

    /** "10 added · 19 still open · 2 late". */
    fun countsLine(s: ReviewStats): String =
        listOfNotNull("${s.created} added".takeIf { s.created > 0 }, "${s.open} still open".takeIf { s.open > 0 }, "${s.overdue} late".takeIf { s.overdue > 0 }).joinToString(" · ")

    /** "₪448 less than a usual week" (null without a usual one). */
    fun spendLine(m: ReviewMoney, amount: (Long) -> String): String? {
        if (m.usual <= 0) return null
        val gap = m.spent - m.usual
        return when {
            kotlin.math.abs(gap) * 20 < m.usual -> "About a usual week"
            gap < 0 -> "${amount(-gap)} less than a usual week"
            else -> "${amount(gap)} more than a usual week"
        }
    }

    /** It couldn't be changed because it no longer waits: not a failure worth an alarm. */
    fun alreadyDone(o: io.github.ronganam.dana.data.models.ReviewOutcome): Boolean =
        !o.ok && Regex("no longer|already|is gone", RegexOption.IGNORE_CASE).containsMatchIn(o.error.orEmpty())

    /**
     * What a made change did, in words, from the choice the user applied ([chosen], with its date / list):
     * "Marked done", "Moved to Sunday", "Snoozed until 21 Dec"; the server's own words for an action this doesn't know.
     */
    fun outcomeLine(o: io.github.ronganam.dana.data.models.ReviewOutcome, chosen: ReviewItem?, today: LocalDate): String {
        if (alreadyDone(o)) return "Already dealt with, nothing to change"
        if (!o.ok) return "Couldn't: " + (o.error?.trim()?.trimEnd('.') ?: "it failed")
        val date = inSentence(dateWords(chosen?.dueDate, today))
        return when (o.action ?: chosen?.action) {
            "complete" -> "Marked done"
            "delete" -> "Deleted"
            "reschedule" -> date?.let { "Moved to $it" } ?: "Given a new date"
            "snooze" -> date?.let { "Snoozed until $it" } ?: "Snoozed"
            "reach_out" -> date?.let { "Reminder to reach out $it" } ?: "Reminder to reach out"
            "move_group" -> chosen?.group?.let { "Moved to ${isolate(it)}" } ?: "Moved to another list"
            "accept" -> when (chosen?.type) { "person_proposal" -> "Saved"; "suggestion" -> "Added"; else -> "Accepted" }
            "target" -> "Target set"
            "done" -> "Closed"
            "dismiss" -> "Dismissed"
            "remind_at_moment" -> "Dana reminds you at a good moment"
            "to_project" -> "Made a project note"
            "someday" -> "Moved to Someday"
            "break_down" -> o.result?.removePrefix("first step: ")?.substringBefore(" (due ")
                ?.takeIf { it.isNotBlank() }?.let { "First step added: $it" } ?: "First step added"
            else -> o.result?.takeIf { it.isNotBlank() } ?: "Done"
        }
    }

    /** "7 changes made" (or what happened when nothing or something failed). */
    fun doneTitle(r: WeeklyReview): String {
        val applied = r.applied ?: 0
        return when {
            applied == 0 && (r.failed ?: 0) > 0 -> "Nothing changed"
            applied == 0 -> "Done"
            else -> "${n(applied, "change")} made"
        }
    }

    /** "1 change couldn't be made.", and apart from it what was already dealt with (null when all were made). */
    fun failedLine(r: WeeklyReview): String? {
        val already = r.result?.items.orEmpty().count { alreadyDone(it) }
        val failed = (r.failed ?: 0) - already
        return listOfNotNull(
            "${n(failed, "change")} couldn't be made.".takeIf { failed > 0 },
            "$already ${if (already == 1) "was" else "were"} already dealt with.".takeIf { already > 0 },
        ).joinToString(" ").ifBlank { null }
    }
}
