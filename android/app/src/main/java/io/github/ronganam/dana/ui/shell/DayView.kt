package io.github.ronganam.dana.ui.shell

import androidx.compose.animation.core.Animatable
import androidx.compose.animation.core.animateFloatAsState
import androidx.compose.animation.core.tween
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.BoxWithConstraints
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxHeight
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.offset
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.outlined.Home
import androidx.compose.material.icons.outlined.WbSunny
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.State
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.produceState
import androidx.compose.runtime.remember
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.draw.drawBehind
import androidx.compose.ui.geometry.CornerRadius
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.Size
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.PathEffect
import androidx.compose.ui.graphics.StrokeCap
import androidx.compose.ui.graphics.drawscope.Stroke
import androidx.compose.ui.graphics.graphicsLayer
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.layout.onSizeChanged
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.rememberTextMeasurer
import androidx.compose.ui.text.style.TextDirection
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.IntOffset
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import io.github.ronganam.dana.ui.components.RollingText
import io.github.ronganam.dana.ui.components.arrive
import io.github.ronganam.dana.ui.screens.reminders.DayTrack
import io.github.ronganam.dana.ui.screens.reminders.TrackItem
import io.github.ronganam.dana.ui.screens.reminders.assignLanes
import io.github.ronganam.dana.ui.screens.reminders.dayTrack
import io.github.ronganam.dana.ui.screens.reminders.reminderHue
import io.github.ronganam.dana.ui.screens.reminders.remindWhenFor
import io.github.ronganam.dana.ui.screens.reminders.trackEnd
import io.github.ronganam.dana.ui.theme.Motion
import io.github.ronganam.dana.ui.theme.circuitColors
import io.github.ronganam.dana.ui.theme.hues
import io.github.ronganam.dana.ui.theme.motionOff
import io.github.ronganam.dana.ui.theme.tabular
import io.github.ronganam.dana.ui.viewmodels.MainViewModel
import kotlinx.coroutines.delay
import java.time.LocalDateTime
import java.time.format.DateTimeFormatter
import java.util.Locale
import kotlin.math.roundToInt

/** The current time, updated on the minute. */
@Composable
fun rememberNow(): State<LocalDateTime> = produceState(LocalDateTime.now()) {
    while (true) {
        val now = LocalDateTime.now()
        value = now
        delay((60 - now.second) * 1000L - now.nano / 1_000_000 + 50)
    }
}

private val HM = DateTimeFormatter.ofPattern("HH:mm")

/** "Fri 27 Nov" (off the composition: the locale is read here, not in a composable). */
private fun dateLabel(t: LocalDateTime): String = t.format(DateTimeFormatter.ofPattern("EEE d MMM", Locale.getDefault()))

/** An hour tick's label: "15:00", or the day's short name at midnight. */
private fun hourLabel(t: LocalDateTime): String =
    if (t.hour == 0) t.format(DateTimeFormatter.ofPattern("EEE", Locale.getDefault())) else t.format(HM)

/**
 * The day strip over Reminders: one calm row — "Now 20:46" and the next
 * timed thing ("Next 21:30 · Call the bank") over the coming hours as a thin
 * line (calendar events as sky stretches, each reminder a ring in its list's
 * colour, three or four hour labels) — then On waking and Home, the two
 * moments that are not a time. Every part takes a drop: a reminder dragged
 * onto the line is set to the nearest half hour under the finger (shown on
 * the line with its time), onto On waking / Home to that moment. A tap on
 * the next thing opens it ([onOpenReminder]); a tap on Now shows today.
 * [compact]: the cover screen, where it only shows while there is something
 * timed or a drag is going on.
 */
@Composable
fun DayView(
    viewModel: MainViewModel,
    onNow: () -> Unit,
    onOpenReminder: (String) -> Unit,
    modifier: Modifier = Modifier,
    compact: Boolean = false
) {
    val events by viewModel.dayController.events.collectAsState()
    val tasks by viewModel.tasksController.tasks.collectAsState()
    val now by rememberNow()
    LaunchedEffect(now.toLocalDate()) { viewModel.dayController.refreshIfStale() }
    val drop = LocalDayDrop.current
    val c = circuitColors
    val track = remember(events, tasks, now) { dayTrack(events, tasks, now, trackEnd(now)) }
    val dragging = drop?.dragging != null
    if (compact && track.items.isEmpty() && !dragging) return
    val hovered = (drop?.hovered as? DaySlot.At)?.time
    val next = track.items.firstOrNull { !it.start.isBefore(now) }

    Row(
        modifier.fillMaxWidth()
            .then(if (compact) Modifier.padding(horizontal = 16.dp, vertical = 8.dp).clip(RoundedCornerShape(24.dp)).background(MaterialTheme.colorScheme.surfaceContainerLow) else Modifier)
            .padding(start = 20.dp, end = 12.dp, top = 12.dp, bottom = 10.dp),
        verticalAlignment = Alignment.CenterVertically
    ) {
        Column(Modifier.weight(1f)) {
            Row(Modifier.fillMaxWidth().heightIn(min = 24.dp), verticalAlignment = Alignment.CenterVertically) {
                Text(
                    "Now ${now.format(HM)}",
                    style = MaterialTheme.typography.titleMedium.tabular(),
                    color = c.accent,
                    modifier = Modifier.clip(RoundedCornerShape(8.dp)).clickable(onClick = onNow)
                )
                Spacer(Modifier.width(12.dp))
                val line = when {
                    hovered != null -> "Set to ${hovered.format(HM)}"
                    dragging -> "Drop on a time, waking or home"
                    next != null -> "Next ${next.start.format(HM)} · ${io.github.ronganam.dana.ui.components.isolate(next.title)}"
                    track.allDay.isNotEmpty() -> track.allDay.first()
                    else -> "Nothing timed until ${track.end.format(HM)}"
                }
                Text(
                    line,
                    style = MaterialTheme.typography.bodyMedium,
                    color = if (hovered != null) c.accent else c.inkSoft,
                    maxLines = 1,
                    overflow = TextOverflow.Ellipsis,
                    modifier = Modifier.weight(1f)
                        .then(if (next?.task != null && !dragging) Modifier.clickable { onOpenReminder(next.task.id) } else Modifier)
                )
            }
            Line(track, hovered, dragging, Modifier.fillMaxWidth().padding(top = 6.dp))
        }
        Spacer(Modifier.width(12.dp))
        MomentTarget(DaySlot.OnWaking, Icons.Outlined.WbSunny, "On waking", track.waking.size, drop?.hovered == DaySlot.OnWaking, dragging)
        Spacer(Modifier.width(8.dp))
        MomentTarget(DaySlot.AtHome, Icons.Outlined.Home, "Home", track.home.size, drop?.hovered == DaySlot.AtHome, dragging)
    }
}

/** The coming hours as a thin line: events, reminders, Now, three or four hour labels, and the drop mark. */
@Composable
private fun Line(track: DayTrack, hovered: LocalDateTime?, dragging: Boolean, modifier: Modifier) {
    val c = circuitColors
    val h = hues
    val sky = h.sky
    val accent = c.accent
    val wire = c.wire
    val surface = MaterialTheme.colorScheme.surfaceContainerLow
    val reminderRings = track.items.filter { !it.isEvent }.map { it to (it.task?.let { t -> reminderHue(t) } ?: h.amber) }
    val labels = remember(track) {
        val hours = track.hours()
        if (hours.size <= 4) hours else (0 until 4).map { i -> hours[(i * (hours.size - 1)) / 3] }
    }
    val widthPx = remember { floatArrayOf(1f) }
    Column(modifier) {
        Box(
            Modifier.fillMaxWidth().height(20.dp)
                .onSizeChanged { widthPx[0] = it.width.coerceAtLeast(1).toFloat() }
                .dayDropArea("day_track") { p -> DaySlot.At(track.timeAt(p.x / widthPx[0])) }
                .drawBehind {
                    val y = size.height / 2
                    val sw = 2.dp.toPx()
                    if (dragging && hovered == null) drawRoundRect(accent.copy(alpha = 0.10f), cornerRadius = CornerRadius(10.dp.toPx()))
                    drawLine(wire, Offset(0f, y), Offset(size.width, y), sw, cap = StrokeCap.Round)
                    track.items.filter { it.isEvent }.forEach { e ->
                        val x0 = track.fraction(e.start) * size.width
                        val x1 = track.fraction(e.end ?: e.start) * size.width
                        drawLine(sky, Offset(x0, y), Offset(maxOf(x1, x0 + 4.dp.toPx()), y), 4.dp.toPx(), cap = StrokeCap.Round)
                    }
                    reminderRings.forEach { (item, hue) ->
                        val x = track.fraction(item.start) * size.width
                        drawCircle(surface, radius = 5.dp.toPx(), center = Offset(x, y))
                        drawCircle(hue, radius = 4.dp.toPx(), center = Offset(x, y), style = Stroke(2.dp.toPx()))
                    }
                    drawCircle(accent, radius = 4.dp.toPx(), center = Offset(4.dp.toPx(), y))
                    if (hovered != null) {
                        val x = track.fraction(hovered) * size.width
                        drawLine(accent, Offset(x, 0f), Offset(x, size.height), 1.5.dp.toPx(), pathEffect = PathEffect.dashPathEffect(floatArrayOf(3.dp.toPx(), 3.dp.toPx())))
                        drawCircle(accent, radius = 6.dp.toPx(), center = Offset(x, y))
                    }
                }
                .semantics { contentDescription = "The coming hours: ${track.items.size} timed" }
        )
        // A few hour labels under the line, spread across it (midnight says the day).
        BoxWithConstraints(Modifier.fillMaxWidth().height(16.dp)) {
            val w = maxWidth
            labels.forEachIndexed { i, t ->
                val f = track.fraction(t)
                Text(
                    hourLabel(t),
                    style = MaterialTheme.typography.labelSmall.tabular(),
                    color = if (t.hour == 0) c.accent else c.mute,
                    maxLines = 1,
                    modifier = Modifier.offset(x = (w * f - 14.dp).coerceIn(0.dp, (w - 32.dp).coerceAtLeast(0.dp)))
                )
            }
        }
    }
}

/** On waking / Home: a tonal drop target with its glyph and how many reminders wait for it. */
@Composable
private fun MomentTarget(slot: DaySlot, icon: ImageVector, label: String, count: Int, hovered: Boolean, dragging: Boolean) {
    val c = circuitColors
    val scale by animateFloatAsState(if (hovered) 1.06f else 1f, Motion.base(), label = "moment")
    Row(
        Modifier
            .heightIn(min = 48.dp)
            .graphicsLayer { scaleX = scale; scaleY = scale }
            .clip(RoundedCornerShape(16.dp))
            .background(if (hovered) c.accentTonal else MaterialTheme.colorScheme.surfaceContainerHigh)
            .then(if (dragging && !hovered) Modifier.drawBehind {
                drawRoundRect(
                    c.accent.copy(alpha = 0.7f), cornerRadius = CornerRadius(16.dp.toPx()),
                    style = Stroke(1.5.dp.toPx(), pathEffect = PathEffect.dashPathEffect(floatArrayOf(5.dp.toPx(), 4.dp.toPx())))
                )
            } else Modifier)
            .dayDropTarget(slot)
            .semantics { contentDescription = "$label, $count" }
            .padding(horizontal = 12.dp),
        verticalAlignment = Alignment.CenterVertically
    ) {
        Icon(icon, contentDescription = null, tint = if (hovered) c.onAccentTonal else c.inkSoft, modifier = Modifier.size(20.dp))
        if (count > 0) Text(
            count.toString(),
            style = MaterialTheme.typography.labelLarge.tabular(),
            color = if (hovered) c.onAccentTonal else c.ink,
            modifier = Modifier.padding(start = 6.dp)
        )
    }
}
