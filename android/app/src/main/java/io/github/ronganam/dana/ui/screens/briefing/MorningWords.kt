package io.github.ronganam.dana.ui.screens.briefing

import io.github.ronganam.dana.data.models.BriefWeather
import io.github.ronganam.dana.data.models.MorningBriefing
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

/** The Morning page's words (pure). */
object MorningWords {
    private val DATE = DateTimeFormatter.ofPattern("EEEE d MMMM", Locale.ENGLISH)

    /** The quiet line over the headline: "Good morning · Wednesday 9 December". */
    fun kicker(hour: Int, today: LocalDate): String = when (hour) {
        in 5..11 -> "Good morning"
        in 12..17 -> "Good afternoon"
        else -> "Good evening"
    } + " · " + today.format(DATE)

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
}
