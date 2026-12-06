package io.github.ronganam.dana.ui.screens.briefing

import io.github.ronganam.dana.data.models.BriefBirthday
import io.github.ronganam.dana.data.models.BriefLoop
import io.github.ronganam.dana.data.models.BriefReachOut
import io.github.ronganam.dana.data.models.BriefTask
import io.github.ronganam.dana.data.models.BriefWeather
import io.github.ronganam.dana.data.models.MorningBriefing
import io.github.ronganam.dana.ui.components.isolate
import java.time.LocalDate
import java.time.format.DateTimeFormatter
import java.util.Locale
import kotlin.math.roundToInt

/** One line of the day's timeline: a calendar event or a timed reminder. */
data class DayLine(
    /** "09:30", or "All day". */
    val time: String,
    val title: String,
    /** The place, "Until 11:00", "Reminder"… one plain line. */
    val supporting: String,
    val allDay: Boolean,
    val reminder: Boolean,
    /** Minutes since midnight (all-day: -1), for the order and "next". */
    val minutes: Int
)

/** The Morning page's words (pure, tested in `MorningWordsTest`). */
object MorningWords {
    private val DATE = DateTimeFormatter.ofPattern("EEEE d MMMM", Locale.ENGLISH)
    private val SHORT = DateTimeFormatter.ofPattern("EEE d MMM", Locale.ENGLISH)

    /** The page's title: the greeting for the morning edition, "Tomorrow" for the evening one. */
    fun title(b: MorningBriefing?, evening: Boolean, hour: Int): String = when {
        evening || b?.evening == true -> "Tomorrow"
        hour in 5..11 -> "Good morning"
        hour in 12..17 -> "Good afternoon"
        else -> "Good evening"
    }

    /** "Monday 7 December": the day the briefing speaks for (today, or tomorrow for the evening edition). */
    fun dateLine(b: MorningBriefing?, today: LocalDate, evening: Boolean): String {
        val day = b?.forDate?.let { runCatching { LocalDate.parse(it.take(10)) }.getOrNull() }
            ?: if (evening) today.plusDays(1) else today
        return day.format(DATE)
    }

    private fun deg(v: Double?): String? = v?.let { "${it.roundToInt()}°" }

    /** "Sunny, 18° · high 22°, low 12° · 40% chance of rain": one quiet line (null without weather). */
    fun weatherLine(w: BriefWeather?): String? {
        w ?: return null
        val now = listOfNotNull(w.condition.trim().replaceFirstChar { it.uppercase() }.takeIf { it.isNotEmpty() }, deg(w.temperature)).joinToString(", ")
        val range = listOfNotNull(deg(w.high)?.let { "high $it" }, deg(w.low)?.let { "low $it" }).joinToString(", ")
        val rain = w.rainChance?.takeIf { it >= 20 }?.let { "$it% chance of rain" }
        return listOf(now, range, rain).filter { !it.isNullOrBlank() }.joinToString(" · ").ifBlank { null }
    }

    private fun minutes(hhmm: String): Int? {
        val m = Regex("""^(\d{1,2}):(\d{2})""").find(hhmm.trim()) ?: return null
        return m.groupValues[1].toInt() * 60 + m.groupValues[2].toInt()
    }

    /** The day as one timeline: all-day events first, then events and timed reminders by time. */
    fun dayLines(b: MorningBriefing): List<DayLine> {
        val events = b.events.map { e ->
            val at = minutes(e.time)
            val allDay = at == null
            DayLine(
                time = if (allDay) "All day" else e.time.trim().take(5),
                title = e.title,
                supporting = listOfNotNull(
                    e.location.trim().takeIf { it.isNotEmpty() },
                    e.end.trim().takeIf { !allDay && it.isNotEmpty() && minutes(it) != null }?.let { "until ${it.take(5)}" }
                ).joinToString(" · ").replaceFirstChar { it.uppercase() }.ifEmpty { "Calendar" },
                allDay = allDay, reminder = false, minutes = at ?: -1
            )
        }
        val reminders = b.reminders.mapNotNull { r ->
            val at = minutes(r.time) ?: return@mapNotNull null
            DayLine(r.time.trim().take(5), r.title, "Reminder", allDay = false, reminder = true, minutes = at)
        }
        return (events + reminders).sortedWith(compareBy({ !it.allDay }, { it.minutes }))
    }

    /** The first line still ahead of [nowMinutes] (its time is drawn in the accent); null when none or for tomorrow's page. */
    fun nextIndex(lines: List<DayLine>, nowMinutes: Int): Int? =
        lines.indexOfFirst { !it.allDay && it.minutes >= nowMinutes }.takeIf { it >= 0 }

    /** A due reminder's line: "Was due Sat 28 Nov" (late) or "Due today". */
    fun dueLine(t: BriefTask, today: LocalDate): String {
        val d = t.dueDate?.let { runCatching { LocalDate.parse(it.take(10)) }.getOrNull() }
        return when {
            d == null -> if (t.overdue) "Late" else "Due today"
            d == today -> "Due today"
            d == today.minusDays(1) -> "Was due yesterday"
            d.isBefore(today) -> "Was due ${d.format(SHORT)}"
            d == today.plusDays(1) -> "Due tomorrow"
            else -> "Due ${d.format(SHORT)}"
        }
    }

    /** "Waiting on you · Gal" / "You're waiting on Gal", plus the deadline when there is one. */
    fun loopLine(l: BriefLoop): String {
        val who = l.who.trim()
        val head = if (l.direction == "waiting_on_them") (if (who.isEmpty()) "You're waiting on a reply" else "You're waiting on ${isolate(who)}")
        else listOfNotNull("Waiting on you", who.takeIf { it.isNotEmpty() }?.let(::isolate)).joinToString(" · ")
        val by = l.deadline?.take(10)?.let { runCatching { LocalDate.parse(it) }.getOrNull() }?.let { "by ${it.format(SHORT)}" }
        return listOfNotNull(head, by).joinToString(" · ")
    }

    fun birthdayLine(b: BriefBirthday): String = when (b.inDays) {
        0 -> "Birthday today"
        1 -> "Birthday tomorrow"
        else -> "Birthday in ${b.inDays} days"
    }

    fun reachLine(r: BriefReachOut): String = r.daysSince?.let { "Last talked $it days ago" } ?: "It's been a while"

    /** An add-on's section key as a heading: "school_run" → "School run". */
    fun sectionTitle(key: String): String = key.replace('_', ' ').trim().replaceFirstChar { it.uppercase() }

    /** The Inbox row's line: "2 need you · 6 waiting". */
    fun inboxLine(b: MorningBriefing): String =
        listOfNotNull(
            if (b.inboxNeedsYou == 1) "1 needs you" else "${b.inboxNeedsYou} need you",
            b.inboxActive.takeIf { it > b.inboxNeedsYou }?.let { "$it waiting" }
        ).joinToString(" · ")

    fun count(n: Int, one: String, many: String = one + "s") = if (n == 1) "1 $one" else "$n $many"
}
