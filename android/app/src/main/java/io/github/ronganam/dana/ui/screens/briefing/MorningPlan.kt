package io.github.ronganam.dana.ui.screens.briefing

import io.github.ronganam.dana.data.models.BriefAbout
import io.github.ronganam.dana.data.models.MorningBriefing

/** Where a fact of the briefing leads. */
sealed interface MorningAct {
    /** Open a route of the app (`inbox`, `loops`, `money`, `jobs/<id>`, `ideas/<id>`…). */
    data class Open(val route: String) : MorningAct
    data class Reminder(val id: String) : MorningAct
    data class Person(val id: String) : MorningAct
}

/** One of Dana's facts about the day: its words, the part of the day it is about (its icon) and where that lives. */
data class MorningFact(val text: String, val section: String, val open: MorningAct?)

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

/** What the Morning page shows (pure). */
object MorningPlanner {
    /** A free stretch worth saying (minutes). */
    const val FREE = 60
    /** More lines over than this fold into "N earlier". */
    const val EARLIER_SHOWN = 1
    /** The facts said under the headline. */
    const val FACTS = 3

    /** The first few facts that are still so; what the page draws anyway (the day, the sky) after what only a fact says. */
    fun facts(b: MorningBriefing): List<MorningFact> = b.points.mapIndexedNotNull { i, p ->
        val a = b.about.getOrNull(i) ?: BriefAbout()
        MorningFact(p, a.section, open(a)).takeIf { p.isNotBlank() && p.trim() != b.headline.trim() && !a.gone }
    }.sortedBy { it.section == "events" || it.section == "weather" }.take(FACTS)

    private fun open(a: BriefAbout): MorningAct? = when (a.section) {
        "tasks" -> if (a.id.isBlank()) MorningAct.Open("reminders") else MorningAct.Reminder(a.id)
        "people" -> if (a.id.isBlank()) MorningAct.Open("people") else MorningAct.Person(a.id)
        "jobs" -> MorningAct.Open(if (a.id.isBlank()) "jobs" else "jobs/${a.id}")
        "loops", "inbox", "calls", "money" -> MorningAct.Open(a.section)
        "watches" -> MorningAct.Open("watching")
        else -> null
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
