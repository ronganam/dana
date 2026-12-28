package io.github.ronganam.dana.ui.screens.briefing

import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.outlined.CalendarToday
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.*
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.draw.drawBehind
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.StrokeCap
import androidx.compose.ui.graphics.drawscope.Stroke
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.rememberTextMeasurer
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.text.style.TextDirection
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import io.github.ronganam.dana.ui.components.isolate
import io.github.ronganam.dana.ui.theme.circuitColors
import io.github.ronganam.dana.ui.theme.tabular

/** How the day's line passes a row. */
private enum class Dot { EVENT, NEXT, REMINDER, NOW, NONE }

/**
 * The day as one panel: what lasts all day as a line on top, then a
 * continuous line through the timed events and reminders, with the time now
 * marked on it, free stretches named, and what is over dimmed (folded under
 * "N earlier" when there are several).
 */
@Composable
internal fun DayTimeline(plan: DayPlan, empty: String, onReminder: (String) -> Unit, modifier: Modifier = Modifier) {
    val c = circuitColors
    var earlier by rememberSaveable { mutableStateOf(false) }
    Column(
        modifier.fillMaxWidth().clip(RoundedCornerShape(24.dp)).background(MaterialTheme.colorScheme.surfaceContainerLow).padding(vertical = 10.dp)
    ) {
        if (plan.allDay.isNotEmpty()) Row(Modifier.fillMaxWidth().padding(horizontal = 16.dp, vertical = 8.dp)) {
            Icon(Icons.Outlined.CalendarToday, contentDescription = "All day", tint = c.inkSoft, modifier = Modifier.padding(top = 2.dp).size(18.dp))
            Text(
                plan.allDay.joinToString(" · ") { isolate(it) },
                style = MaterialTheme.typography.bodyMedium.copy(textAlign = TextAlign.Left, textDirection = TextDirection.Ltr),
                color = c.inkSoft, modifier = Modifier.padding(start = 12.dp).weight(1f)
            )
        }
        if (plan.entries.none { it is DayEntry.Line } && plan.earlier.isEmpty()) Text(
            empty, style = MaterialTheme.typography.bodyLarge, color = c.inkSoft, modifier = Modifier.padding(horizontal = 16.dp, vertical = 12.dp)
        )
        val rows = plan.entries
        val foldedFirst = plan.earlier.isNotEmpty()
        if (foldedFirst) {
            Stop("", Dot.NONE, first = true, last = rows.isEmpty(), onClick = { earlier = !earlier }) {
                Text(if (earlier) "Hide earlier" else "${plan.earlier.size} earlier", style = MaterialTheme.typography.labelLarge, color = c.accent)
            }
            if (earlier) plan.earlier.forEach { Event(it, past = true, next = false, first = false, last = false, onReminder) }
        }
        rows.forEachIndexed { i, e ->
            val first = i == 0 && !foldedFirst
            val last = i == rows.lastIndex
            when (e) {
                is DayEntry.Line -> Event(e.line, e.past, e.next, first, last, onReminder)
                is DayEntry.Free -> Stop("", Dot.NONE, first, last, slim = true) {
                    Text(MorningWords.freeLine(e), style = MaterialTheme.typography.bodyMedium, color = c.mute)
                }
                is DayEntry.Now -> Stop(MorningWords.clock(e.minutes), Dot.NOW, first, last, slim = true, timeColor = c.accent) {
                    Text(MorningWords.nowLine(e), style = MaterialTheme.typography.labelLarge, color = c.accent)
                }
            }
        }
    }
}

@Composable
private fun Event(l: DayLine, past: Boolean, next: Boolean, first: Boolean, last: Boolean, onReminder: (String) -> Unit) {
    val c = circuitColors
    Stop(
        l.time, if (l.reminder) Dot.REMINDER else if (next) Dot.NEXT else Dot.EVENT, first, last, past = past,
        timeColor = if (past) c.mute else c.ink, onClick = if (l.reminder && l.id.isNotBlank()) ({ onReminder(l.id) }) else null
    ) {
        Text(
            l.title, style = MaterialTheme.typography.titleMedium.copy(textDirection = TextDirection.Content, textAlign = TextAlign.Left),
            color = if (past) c.mute else c.ink, maxLines = 2, overflow = TextOverflow.Ellipsis, modifier = Modifier.fillMaxWidth()
        )
        if (l.supporting.isNotBlank()) Text(
            l.supporting, style = MaterialTheme.typography.bodyMedium.copy(textDirection = TextDirection.Content, textAlign = TextAlign.Left),
            color = if (past) c.mute else c.inkSoft, maxLines = 2, overflow = TextOverflow.Ellipsis, modifier = Modifier.fillMaxWidth().padding(top = 2.dp)
        )
    }
}

/** One stop on the line: the time, the line with its node, the words. The line's column is measured by the words, so it never breaks. */
@Composable
private fun Stop(
    time: String, dot: Dot, first: Boolean, last: Boolean, past: Boolean = false, slim: Boolean = false, timeColor: Color = circuitColors.ink,
    onClick: (() -> Unit)? = null, content: @Composable ColumnScope.() -> Unit
) {
    val c = circuitColors
    val surface = MaterialTheme.colorScheme.surfaceContainerLow
    val timeStyle: TextStyle = MaterialTheme.typography.titleMedium.tabular()
    val wire = c.wire
    // The same on every stop, whatever the text size, so the line is one line.
    val measurer = rememberTextMeasurer()
    val density = LocalDensity.current
    val timeWidth = remember(measurer, timeStyle, density) { with(density) { measurer.measure("00:00", timeStyle).size.width.toDp() } + 4.dp }
    val node = when { dot == Dot.NOW || dot == Dot.NEXT -> c.accent; past -> c.nodeDim; else -> c.node }
    Row(
        Modifier.fillMaxWidth().height(IntrinsicSize.Min).then(if (onClick != null) Modifier.clickable(onClick = onClick) else Modifier)
            .heightIn(min = if (slim) 32.dp else 48.dp).padding(horizontal = 16.dp)
    ) {
        Text(
            time, style = timeStyle, color = timeColor, maxLines = 1,
            modifier = Modifier.widthIn(min = timeWidth).padding(top = if (slim) 4.dp else 8.dp)
        )
        Box(
            Modifier.width(36.dp).fillMaxHeight().drawBehind {
                val x = size.width / 2
                val y = if (slim) 16.dp.toPx() else 20.dp.toPx()
                val w = 2.dp.toPx()
                if (!first) drawLine(wire, Offset(x, 0f), Offset(x, y), w)
                if (!last) drawLine(wire, Offset(x, y), Offset(x, size.height), w)
                val r = 5.dp.toPx()
                when (dot) {
                    Dot.NONE -> Unit
                    Dot.NOW -> { drawCircle(surface, r + 3.dp.toPx(), Offset(x, y)); drawCircle(node, r, Offset(x, y)) }
                    Dot.REMINDER -> {
                        drawCircle(surface, r + 1.dp.toPx(), Offset(x, y))
                        drawLine(node, Offset(x - 4.dp.toPx(), y), Offset(x + 4.dp.toPx(), y), w, cap = StrokeCap.Round)
                    }
                    else -> { drawCircle(surface, r + 1.dp.toPx(), Offset(x, y)); drawCircle(node, r, Offset(x, y), style = Stroke(w)) }
                }
            }
        )
        Column(Modifier.weight(1f).padding(top = if (slim) 5.dp else 8.dp, bottom = if (slim) 7.dp else 12.dp), content = content)
    }
}
