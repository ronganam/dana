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
    val minutes: Int,
    /** When it ends, when known. */
    val endMinutes: Int? = null,
    /** A reminder's id. */
    val id: String = ""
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

    /** The quiet line over the headline: "Good morning · Wednesday 9 December", "Tomorrow · Thursday 10 December". */
    fun kicker(b: MorningBriefing?, evening: Boolean, hour: Int, today: LocalDate): String = title(b, evening, hour) + " · " + dateLine(b, today, evening)

    private fun deg(v: Double?): String? = v?.let { "${it.roundToInt()}°" }

    /** "Rainy, 11°, up to 16° · 68% chance of rain": one quiet line (null without weather). */
    fun weatherLine(w: BriefWeather?): String? {
        w ?: return null
        val condition = w.condition.replace('-', ' ').trim().let { if (it == "partlycloudy") "partly cloudy" else it }.replaceFirstChar { it.uppercase() }
        val high = w.high?.takeIf { w.temperature == null || it.roundToInt() > w.temperature.roundToInt() }
        val now = listOfNotNull(condition.takeIf { it.isNotEmpty() }, deg(w.temperature), deg(high)?.let { "up to $it" }).joinToString(", ")
        val rain = w.rainChance?.takeIf { it >= 20 }?.let { "$it% chance of rain" }
        return listOf(now, rain).filter { !it.isNullOrBlank() }.joinToString(" · ").ifBlank { null }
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
                ).joinToString(" · ").replaceFirstChar { it.uppercase() },
                allDay = allDay, reminder = false, minutes = at ?: -1, endMinutes = at?.let { minutes(e.end)?.takeIf { end -> end > it } }
            )
        }
        val reminders = b.reminders.mapNotNull { r ->
            val at = minutes(r.time) ?: return@mapNotNull null
            DayLine(r.time.trim().take(5), r.title, "Reminder", allDay = false, reminder = true, minutes = at, id = r.id)
        }
        return (events + reminders).sortedWith(compareBy({ !it.allDay }, { it.minutes }))
    }

    fun clock(m: Int) = "%02d:%02d".format(Locale.ENGLISH, m / 60 % 24, m % 60)

    /** "Free 13:30–16:15". */
    fun freeLine(e: DayEntry.Free): String = "Free ${clock(e.from)}–${clock(e.to)}"

    fun nowLine(e: DayEntry.Now): String = when {
        e.over -> "Nothing else on the calendar today"
        e.freeUntil != null -> "Free until ${clock(e.freeUntil)}"
        else -> "Now"
    }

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

    fun reachLine(r: BriefReachOut): String = r.daysSince?.let { d ->
        "Last talked $d days ago" + (r.typicalGapDays?.takeIf { it in 1 until d }?.let { ", usually every $it" } ?: "")
    } ?: "It's been a while"

    /** An add-on's section key as a heading: "school_run" → "School run". */
    fun sectionTitle(key: String): String = key.replace('_', ' ').trim().replaceFirstChar { it.uppercase() }

    /** The Inbox row's supporting line: what else waits there besides what needs you. */
    fun inboxLine(b: MorningBriefing): String {
        val more = b.inboxActive - b.inboxNeedsYou
        return if (more > 0) "And $more more waiting in your Inbox" else "In your Inbox"
    }

    fun count(n: Int, one: String, many: String = one + "s") = if (n == 1) "1 $one" else "$n $many"
}
