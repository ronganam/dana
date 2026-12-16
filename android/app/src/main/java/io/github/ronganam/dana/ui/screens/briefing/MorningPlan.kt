package io.github.ronganam.dana.ui.screens.briefing

import io.github.ronganam.dana.data.models.BriefAbout
import io.github.ronganam.dana.data.models.BriefLoop
import io.github.ronganam.dana.data.models.BriefTask
import io.github.ronganam.dana.data.models.CallSuggestion
import io.github.ronganam.dana.data.models.MorningBriefing
import io.github.ronganam.dana.ui.components.isolate
import java.time.LocalDate

/** What a row of the Morning page does when tapped, or with its one button. */
sealed interface MorningAct {
    /** Open a route of the app (`inbox`, `loops`, `money`, `jobs/<id>`…). */
    data class Open(val route: String) : MorningAct
    data class Reminder(val id: String) : MorningAct
    data class Person(val id: String) : MorningAct
    data class DoneTask(val id: String, val title: String) : MorningAct
    data class DoneLoop(val id: String, val title: String) : MorningAct
}

/** What a row is, for its icon. */
enum class MorningKind {
    EVENT, WEATHER, REMINDER, LATE, REPLY, WAITING, INBOX, SUGGESTION, BIRTHDAY, PERSON, BILL, MONEY, UNUSUAL, WATCH, WATCH_OK, JOB, CALL, TRAIN, ADDON, DANA
}

/**
 * One row. [ref] (`tasks/<id>`) names its item, so a handled one is the same
 * everywhere; [done] is its button ("Done"), [open] its tap.
 */
data class MorningRow(
    val key: String, val title: String, val supporting: String? = null, val kind: MorningKind = MorningKind.DANA,
    val ref: String = "", val open: MorningAct? = null, val done: MorningAct? = null,
    val handled: Boolean = false,
    /** Finished on this page (so it can be undone here), not somewhere else since. */
    val here: Boolean = false, val suggestion: CallSuggestion? = null,
    /** A value at the end of the row (a bill's amount, minor units). */
    val amount: Long? = null, val estimated: Boolean = false,
) {
    /** It waits on you and is late: the one warm kind of row. */
    val warm: Boolean get() = !handled && (kind == MorningKind.LATE || kind == MorningKind.UNUSUAL || kind == MorningKind.WATCH_OK || kind == MorningKind.JOB)
}

/** "Also today": rows that can wait, folded under one line when there are several of a kind. */
data class AlsoGroup(val key: String, val title: String, val supporting: String, val kind: MorningKind, val rows: List<MorningRow>)

/** The Morning page as it is drawn. Every item is said once: one a point is about isn't listed again below. */
data class MorningPlan(
    /** Dana's points, each with what it is about. */
    val matters: List<MorningRow>,
    /** What else waits on you, most pressing first. */
    val needs: List<MorningRow>,
    /** Open loops waiting on you that the briefing doesn't list. */
    val moreLoops: Int,
    val inbox: MorningRow?,
    val also: List<AlsoGroup>,
)

/** A stretch of the day's timeline. */
sealed interface DayEntry {
    data class Line(val line: DayLine, val past: Boolean, val next: Boolean) : DayEntry
    /** Nothing planned for an hour or more. */
    data class Free(val from: Int, val to: Int) : DayEntry
    /** The time now; [freeUntil]: nothing is on until then. */
    data class Now(val minutes: Int, val freeUntil: Int?, val over: Boolean) : DayEntry
}

/** The day: what lasts all of it, what is already over (folded when it is a lot), then the rest by time. */
data class DayPlan(val allDay: List<String>, val earlier: List<DayLine>, val entries: List<DayEntry>) {
    val empty: Boolean get() = allDay.isEmpty() && earlier.isEmpty() && entries.none { it is DayEntry.Line }
}

/** What the Morning page shows and in which order (pure, tested in `MorningPlanTest`; the web's is `moments-core.js`). */
object MorningPlanner {
    /** Rows of "Needs you" shown before "Show more". */
    const val NEEDS_SHOWN = 5
    /** A free stretch worth saying (minutes). */
    const val FREE = 60
    /** More lines over than this fold into "N earlier". */
    const val EARLIER_SHOWN = 1

    /** Points shown on one column before "Show more". */
    const val POINTS_SHOWN = 4

    /** [handled]: refs (`tasks/<id>`) dealt with on this page. */
    fun plan(b: MorningBriefing, suggestions: List<CallSuggestion>, today: LocalDate, handled: Set<String> = emptySet()): MorningPlan {
        val said = b.points.mapIndexedNotNull { i, p ->
            if (p.isBlank() || p.trim() == b.headline.trim()) null else Triple(i, p, b.about.getOrNull(i) ?: BriefAbout())
        }
        // What the page draws anyway (the day, the sky) comes after what only a point says.
        val matters = said.map { (i, p, a) -> point(i, p, a, b, today, handled) }
            .sortedBy { it.kind == MorningKind.EVENT || it.kind == MorningKind.WEATHER }
        val covered = said.mapNotNull { (_, _, a) -> "${a.section}/${a.id}".takeIf { a.id.isNotBlank() } }.toSet()
        fun List<MorningRow>.rest() = filter { it.ref.isEmpty() || it.ref !in covered }.map { it.copy(handled = it.ref in handled, here = it.ref in handled) }

        val mine = b.loops.filter { it.direction != "waiting_on_them" }
        val needs = (
            b.jobs.map { MorningRow("job_" + it.id, it.title, it.ask.ifBlank { "Dana needs an answer" }, MorningKind.JOB, "jobs/${it.id}", MorningAct.Open("jobs/${it.id}")) } +
                b.watchesWaiting.mapIndexed { i, t -> MorningRow("held$i", t, "Waiting for your OK", MorningKind.WATCH_OK, open = MorningAct.Open("watching")) } +
                b.due.map { task(it, today) } +
                mine.mapIndexed { i, l -> loop(l, i) } +
                b.moneyUnusual.map { MorningRow("u_" + it.transactionId + it.title, it.title, listOf("Unusual charge", it.why).filter { w -> w.isNotBlank() }.joinToString(" · "), MorningKind.UNUSUAL, "money/${it.transactionId.ifBlank { it.title }}", MorningAct.Open("money")) }
            ).rest()
        val inbox = if (b.inboxNeedsYou <= 0) null else MorningRow(
            "inbox", MorningWords.count(b.inboxNeedsYou, "notification needs you", "notifications need you"),
            b.inboxPoints.take(2).joinToString("\n").ifBlank { MorningWords.inboxLine(b) }, MorningKind.INBOX, open = MorningAct.Open("inbox")
        )
        return MorningPlan(matters, needs, (b.loopsOnMe - mine.size).coerceAtLeast(0), inbox, also(b, suggestions) { it.rest() })
    }

    /** A point with its section's icon; what it opens or finishes is the item it names. */
    private fun point(i: Int, text: String, a: BriefAbout, b: MorningBriefing, today: LocalDate, handled: Set<String>): MorningRow {
        val ref = if (a.id.isBlank()) "" else "${a.section}/${a.id}"
        val row = MorningRow("p$i", text, ref = ref, handled = a.gone || (ref.isNotEmpty() && ref in handled), here = ref.isNotEmpty() && ref in handled)
        return when (a.section) {
            "events" -> row.copy(kind = MorningKind.EVENT)
            "weather" -> row.copy(kind = MorningKind.WEATHER)
            "tasks" -> {
                val t = (b.due + b.important).firstOrNull { it.id == a.id }
                val timed = b.reminders.firstOrNull { it.id == a.id }
                row.copy(
                    kind = if (t?.overdue == true) MorningKind.LATE else MorningKind.REMINDER,
                    supporting = (t?.title ?: timed?.title)?.takeIf { !text.contains(it) },
                    open = if (a.id.isBlank()) MorningAct.Open("reminders") else MorningAct.Reminder(a.id),
                    done = (t?.title ?: timed?.title)?.let { MorningAct.DoneTask(a.id, it) }
                )
            }
            "loops" -> {
                val l = b.loops.firstOrNull { it.id.isNotBlank() && it.id == a.id }
                val theirs = l?.direction == "waiting_on_them"
                row.copy(
                    kind = if (theirs) MorningKind.WAITING else MorningKind.REPLY,
                    supporting = l?.title?.takeIf { !text.contains(it) }, open = MorningAct.Open("loops"),
                    done = l?.let { MorningAct.DoneLoop(it.id, it.title) }
                )
            }
            "inbox" -> row.copy(kind = MorningKind.INBOX, open = MorningAct.Open("inbox"))
            "suggestions" -> row.copy(kind = MorningKind.SUGGESTION)
            "calls" -> row.copy(kind = MorningKind.CALL, open = MorningAct.Open("calls"))
            "people" -> row.copy(
                kind = if (b.birthdays.any { it.id == a.id || it.name == a.id }) MorningKind.BIRTHDAY else MorningKind.PERSON,
                open = (b.birthdays.map { it.id } + b.reachOut.map { it.id }).firstOrNull { it.isNotBlank() && it == a.id }?.let { MorningAct.Person(it) } ?: MorningAct.Open("people")
            )
            "money" -> row.copy(
                kind = when {
                    b.moneyUnusual.any { it.transactionId == a.id } && a.id.isNotBlank() -> MorningKind.UNUSUAL
                    b.moneyDue.any { it.label == a.id } -> MorningKind.BILL
                    else -> MorningKind.MONEY
                },
                open = MorningAct.Open("money")
            )
            "watches" -> row.copy(kind = MorningKind.WATCH, open = MorningAct.Open("watching"))
            "jobs" -> row.copy(kind = MorningKind.JOB, open = MorningAct.Open(if (a.id.isBlank()) "jobs" else "jobs/${a.id}"))
            "" -> row
            else -> row.copy(kind = addonKind(a.section))
        }
    }

    private fun task(t: BriefTask, today: LocalDate) = MorningRow(
        "t_" + t.id + t.title, t.title, MorningWords.dueLine(t, today), if (t.overdue) MorningKind.LATE else MorningKind.REMINDER,
        "tasks/${t.id.ifBlank { t.title }}",
        open = t.id.takeIf { it.isNotBlank() }?.let { MorningAct.Reminder(it) }, done = t.id.takeIf { it.isNotBlank() }?.let { MorningAct.DoneTask(it, t.title) }
    )

    private fun loop(l: BriefLoop, i: Int) = MorningRow(
        "l_" + l.id + i, l.title, MorningWords.loopLine(l), if (l.direction == "waiting_on_them") MorningKind.WAITING else MorningKind.REPLY,
        "loops/${l.id.ifBlank { l.title }}", open = MorningAct.Open("loops"), done = l.id.takeIf { it.isNotBlank() }?.let { MorningAct.DoneLoop(it, l.title) }
    )

    private fun addonKind(key: String) = if (Regex("train|rail|commute").containsMatchIn(key)) MorningKind.TRAIN else MorningKind.ADDON

    private fun also(b: MorningBriefing, suggestions: List<CallSuggestion>, rest: (List<MorningRow>) -> List<MorningRow>): List<AlsoGroup> = buildList {
        fun group(key: String, kind: MorningKind, rows: List<MorningRow>, title: (Int) -> String) {
            val left = rest(rows)
            if (left.isNotEmpty()) add(AlsoGroup(key, title(left.size), left.joinToString(" · ") { isolate(it.title) }, kind, left))
        }
        // An add-on's lines (a commute's next train) come first: they are about now. One already said as a point isn't repeated.
        val spoken = b.about.map { it.section }.toSet()
        b.otherSections.filter { it.first !in spoken }.forEach { (key, lines) ->
            val kind = addonKind(key)
            group("x_$key", kind, lines.mapIndexed { i, l -> MorningRow("$key$i", l, kind = kind) }) { MorningWords.sectionTitle(key) }
        }
        group("bills", MorningKind.BILL, b.moneyDue.mapIndexed { i, it ->
            MorningRow("m$i", it.label, if (it.estimated) "Due today · estimated" else "Due today", MorningKind.BILL, "money/${it.label}", MorningAct.Open("money"), amount = it.amount, estimated = it.estimated)
        }) { "$it bills due today" }
        group("people", MorningKind.PERSON, b.birthdays.map {
            MorningRow("b_" + it.id + it.name, it.name, MorningWords.birthdayLine(it), MorningKind.BIRTHDAY, "people/${it.id.ifBlank { it.name }}", it.id.takeIf { i -> i.isNotBlank() }?.let { i -> MorningAct.Person(i) })
        } + b.reachOut.map {
            MorningRow("r_" + it.id + it.name, it.name, MorningWords.reachLine(it), MorningKind.PERSON, "people/${it.id.ifBlank { it.name }}", it.id.takeIf { i -> i.isNotBlank() }?.let { i -> MorningAct.Person(i) })
        }) { "People to think of" }
        group("suggestions", MorningKind.SUGGESTION, suggestions.map {
            MorningRow("s_" + it.id, it.title, listOfNotNull(
                if (it.kind == "event") "For your calendar" else "As a reminder",
                it.source?.let { src -> src.contact?.takeIf { c -> c.isNotBlank() } ?: src.title?.takeIf { t -> t.isNotBlank() } }?.let { w -> "from ${isolate(w)}" }
            ).joinToString(" · "), MorningKind.SUGGESTION, suggestion = it)
        }) { "$it suggestions to add" }
        group("theirs", MorningKind.WAITING, b.loops.filter { it.direction == "waiting_on_them" }.mapIndexed { i, l -> loop(l, 100 + i) }) { "Waiting on $it people" }
        group("calls", MorningKind.CALL, b.calls.mapIndexed { i, t -> MorningRow("c$i", t, "Said in a call, for today", MorningKind.CALL, open = MorningAct.Open("calls")) }) { "$it things from calls" }
        group("watches", MorningKind.WATCH, b.watchesFired.mapIndexed { i, t -> MorningRow("w$i", t, "A watch fired since yesterday", MorningKind.WATCH, open = MorningAct.Open("watching")) } +
            b.watchesEnding.mapIndexed { i, t -> MorningRow("e$i", t, "This watch ends today", MorningKind.WATCH, open = MorningAct.Open("watching")) }) { "$it watches" }
        group("important", MorningKind.REMINDER, b.important.map { t -> task(t, LocalDate.MIN).copy(supporting = "Important, no date") }) { "$it important, no date" }
    }

    /** The day's timeline at [nowMinutes] (null: another day, so no "now" and nothing is over). */
    fun day(b: MorningBriefing, nowMinutes: Int?): DayPlan {
        val lines = MorningWords.dayLines(b)
        val timed = lines.filter { !it.allDay }
        val over = timed.filter { nowMinutes != null && (it.endMinutes ?: it.minutes) <= nowMinutes && it.minutes < nowMinutes }
        val ahead = timed - over.toSet()
        val next = ahead.firstOrNull { nowMinutes != null && it.minutes >= nowMinutes }
        val entries = mutableListOf<DayEntry>()
        val folded = over.size > EARLIER_SHOWN
        if (!folded) over.forEach { entries += DayEntry.Line(it, past = true, next = false) }
        val (started, coming) = ahead.partition { nowMinutes != null && it.minutes < nowMinutes }
        started.forEach { entries += DayEntry.Line(it, past = false, next = false) }
        if (nowMinutes != null && timed.isNotEmpty()) {
            val free = if (started.isEmpty()) next?.minutes?.takeIf { it - nowMinutes >= FREE / 2 } else null
            entries += DayEntry.Now(nowMinutes, free, over = ahead.isEmpty())
        }
        var busyUntil = started.maxOfOrNull { it.endMinutes ?: it.minutes }
        coming.forEach { l ->
            busyUntil?.let { if (l.minutes - it >= FREE) entries += DayEntry.Free(it, l.minutes) }
            entries += DayEntry.Line(l, past = false, next = l === next)
            // A reminder takes no time of its own.
            busyUntil = maxOf(busyUntil ?: 0, l.endMinutes ?: l.minutes)
        }
        return DayPlan(lines.filter { it.allDay }.map { it.title }, if (folded) over else emptyList(), entries)
    }
}
