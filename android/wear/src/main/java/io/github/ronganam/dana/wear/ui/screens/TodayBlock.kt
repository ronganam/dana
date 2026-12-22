package io.github.ronganam.dana.wear.ui.screens

import androidx.compose.foundation.layout.*
import androidx.compose.runtime.Composable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.res.pluralStringResource
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.semantics.heading
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.wear.compose.material.Text
import io.github.ronganam.dana.protocol.DanaSnapshot
import io.github.ronganam.dana.protocol.WatchPoint
import io.github.ronganam.dana.wear.R
import io.github.ronganam.dana.wear.ui.components.HueDot
import io.github.ronganam.dana.wear.ui.theme.DanaType
import io.github.ronganam.dana.wear.ui.theme.DanaWear
import java.time.LocalDate
import java.time.format.TextStyle as DateStyle

/** What the watch's idle screen says ("06:52" in the showreel): a greeting, a name, up to three dot lines. */
data class WatchToday(val greeting: Greeting, val name: String?, val lines: List<Line>) {
    enum class Greeting { MORNING, AFTERNOON, EVENING, NIGHT }
    enum class Kind { EVENT, INBOX, TASK, OVERDUE, OTHER }

    /** One dot line; [count] is set for [Kind.INBOX] (its text is a plural). */
    data class Line(val kind: Kind, val text: String, val count: Int = 0)

    companion object {
        private const val MAX_LINES = 3

        /** The greeting for [hour]: morning 5–11, afternoon 12–17, evening 18–22, else night. */
        fun greeting(hour: Int): Greeting = when (hour) {
            in 5..11 -> Greeting.MORNING
            in 12..17 -> Greeting.AFTERNOON
            in 18..22 -> Greeting.EVENING
            else -> Greeting.NIGHT
        }

        /**
         * From the phone's snapshot (null: none yet): the day's points, what is
         * on now first, then what is ahead ("Standup 09:30"), with the people
         * waiting for an answer as the third line; three lines at most. An older
         * phone sends no points: the next events, then due tasks (overdue first
         * as the phone sorts them). [userName]'s first word is the title.
         */
        fun build(snapshot: DanaSnapshot?, hour: Int, userName: String, nowMs: Long = System.currentTimeMillis()): WatchToday {
            val s = snapshot ?: DanaSnapshot()
            val points = s.day?.filter { it.shownAt(nowMs) }
            val lines = if (points != null) buildList {
                val inbox = s.inboxNeeds?.takeIf { it > 0 }
                val shown = points.map { p -> Line(kindOf(p), listOf(p.title, p.at).filter { it.isNotBlank() }.joinToString(" ")) }
                addAll(shown.take(if (inbox == null) MAX_LINES else MAX_LINES - 1))
                inbox?.let { add(Line(Kind.INBOX, "", it)) }
            } else buildList {
                s.events.take(2).forEach { e -> add(Line(Kind.EVENT, listOf(e.title, e.time).filter { it.isNotBlank() }.joinToString(" "))) }
                s.inboxNeeds?.takeIf { it > 0 }?.let { add(Line(Kind.INBOX, "", it)) }
                s.tasks.forEach { t -> add(Line(if (t.due == "overdue") Kind.OVERDUE else Kind.TASK, t.title)) }
            }.filter { it.kind == Kind.INBOX || it.text.isNotBlank() }.take(MAX_LINES)
            return WatchToday(greeting(hour), userName.trim().split(Regex("\\s+")).firstOrNull()?.takeIf { it.isNotEmpty() }, lines)
        }

        private fun kindOf(p: WatchPoint): Kind = when {
            p.asks -> Kind.OVERDUE
            p.kind == "event" -> Kind.EVENT
            p.kind == "reminder" -> Kind.TASK
            else -> Kind.OTHER
        }
    }
}

/**
 * The idle screen's block, centred and readable at a glance: the greeting in sentence case (soft ink; a [status]
 * in its place while there is one), the first
 * name large in the system sans (the weekday when the name is unknown), then up to three plain lines, each with a
 * small dot for its kind (events sky, tasks amber, "needs you" and overdue warm).
 */
@Composable
fun TodayBlock(today: WatchToday, modifier: Modifier = Modifier, status: String? = null) {
    val greeting = stringResource(
        when (today.greeting) {
            WatchToday.Greeting.MORNING -> R.string.greeting_morning
            WatchToday.Greeting.AFTERNOON -> R.string.greeting_afternoon
            WatchToday.Greeting.EVENING -> R.string.greeting_evening
            WatchToday.Greeting.NIGHT -> R.string.greeting_night
        }
    )
    val title = today.name ?: LocalDate.now().dayOfWeek.getDisplayName(DateStyle.FULL, androidx.compose.ui.platform.LocalLocale.current.platformLocale)
    Column(modifier.fillMaxWidth(), horizontalAlignment = Alignment.CenterHorizontally) {
        // A status ("Listening…", "Phone not found") takes the greeting's line: no room for both above the mic.
        Text(status ?: greeting, style = DanaType.Supporting.copy(fontSize = 14.sp), color = DanaWear.InkSoft, maxLines = 1, overflow = TextOverflow.Ellipsis)
        Text(
            title,
            style = DanaType.Name,
            color = DanaWear.Ink,
            textAlign = TextAlign.Center,
            maxLines = 1,
            overflow = TextOverflow.Ellipsis,
            modifier = Modifier.padding(bottom = 8.dp).semantics { heading() }
        )
        if (today.lines.isNotEmpty()) Column(Modifier.width(IntrinsicSize.Max), verticalArrangement = Arrangement.spacedBy(4.dp)) {
            today.lines.forEach { line ->
                val text = if (line.kind == WatchToday.Kind.INBOX) pluralStringResource(R.plurals.today_needs_you, line.count, line.count) else line.text
                Row(verticalAlignment = Alignment.CenterVertically) {
                    HueDot(line.kind.hue())
                    Spacer(Modifier.width(8.dp))
                    Text(
                        text,
                        style = DanaType.Body.copy(fontFeatureSettings = "tnum"),
                        color = DanaWear.Ink,
                        maxLines = 1,
                        overflow = TextOverflow.Ellipsis
                    )
                }
            }
        }
    }
}

private fun WatchToday.Kind.hue(): Color = when (this) {
    WatchToday.Kind.EVENT -> DanaWear.Sky
    WatchToday.Kind.INBOX -> DanaWear.Warm
    WatchToday.Kind.TASK -> DanaWear.Amber
    WatchToday.Kind.OVERDUE -> DanaWear.Warm
    WatchToday.Kind.OTHER -> DanaWear.InkSoft
}
