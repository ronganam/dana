package io.github.ronganam.dana.ui.screens.day

import androidx.compose.foundation.Canvas
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.offset
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.layout.wrapContentWidth
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.outlined.DirectionsCar
import androidx.compose.material.icons.outlined.Event
import androidx.compose.material.icons.outlined.Home
import androidx.compose.material.icons.outlined.Notifications
import androidx.compose.material.icons.outlined.ShoppingCart
import androidx.compose.material.icons.outlined.Train
import androidx.compose.material.icons.outlined.Visibility
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.remember
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.Path
import androidx.compose.ui.graphics.StrokeJoin
import androidx.compose.ui.graphics.drawscope.Stroke
import androidx.compose.ui.graphics.lerp
import androidx.compose.ui.graphics.luminance
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.semantics.clearAndSetSemantics
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.text.style.TextDirection
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import io.github.ronganam.dana.data.models.DayTrackData
import io.github.ronganam.dana.data.models.FreeTime
import io.github.ronganam.dana.data.models.TrackBlock
import io.github.ronganam.dana.ui.components.isolate
import io.github.ronganam.dana.ui.theme.ThemeSettings
import io.github.ronganam.dana.ui.theme.circuitColors
import io.github.ronganam.dana.ui.theme.tabular
import java.time.LocalDateTime

/** The Day's three sizes: its sentence, what it says, and what goes beside it. */
internal object DayText {
    val big @Composable get() = MaterialTheme.typography.displayMedium.copy(fontWeight = FontWeight.Bold, fontSize = 36.sp, lineHeight = 40.sp)
    val main @Composable get() = MaterialTheme.typography.titleLarge.copy(fontWeight = FontWeight.Bold, fontSize = 20.sp, lineHeight = 26.sp)
    val plain @Composable get() = MaterialTheme.typography.titleLarge.copy(fontWeight = FontWeight.Normal, fontSize = 20.sp, lineHeight = 26.sp)
    val small @Composable get() = MaterialTheme.typography.bodyMedium.copy(fontSize = 15.sp, lineHeight = 20.sp)
}

private fun TextStyle.asWritten() = copy(textDirection = TextDirection.Content, textAlign = TextAlign.Left)

/** What stands for a kind on the track and on its page. */
internal fun trackIcon(b: TrackBlock, train: Boolean): ImageVector = when {
    b.key == WAY_HOME -> if (train) Icons.Outlined.Train else Icons.Outlined.Home
    b.kind == "train" -> Icons.Outlined.Train
    b.kind == "trip" || b.kind == "leave" -> Icons.Outlined.DirectionsCar
    b.kind == "shopping" -> Icons.Outlined.ShoppingCart
    b.kind == "watch" -> Icons.Outlined.Visibility
    b.kind == "event" -> Icons.Outlined.Event
    else -> Icons.Outlined.Notifications
}

/** The usual way home's key (server core/day_track.py). */
internal const val WAY_HOME = "way_home"

/** The words beside the track start here: the hours, the track, the wires. */
private val HOURS = 34.dp
private val TRACK = 48.dp
private val WORDS = 100.dp

/**
 * The day true to scale: the hours, a track with a solid block for everything that takes time, and beside it one line
 * for each and a tinted shape for the free time between them, as tall as it is long. [selected]: what the pane beside
 * it shows. [compact]: half a screen, so a long name goes before its end time.
 */
@Composable
internal fun DayTrackView(
    track: DayTrackData, now: LocalDateTime, perHour: Float, solid: String?, selected: String?, train: Boolean, compact: Boolean,
    onBlock: (TrackEntry) -> Unit, onFree: (FreeTime) -> Unit, modifier: Modifier = Modifier
) {
    val c = circuitColors
    val dark = MaterialTheme.colorScheme.background.luminance() < 0.5f
    val sun = if (dark) lerp(c.accent, MaterialTheme.colorScheme.background, 0.25f) else ThemeSettings.tone.colors.sun
    val onSun = if (dark) MaterialTheme.colorScheme.background else c.ink
    val panel = MaterialTheme.colorScheme.surfaceContainerLow
    val line = 28f * LocalDensity.current.fontScale.coerceAtLeast(1f)
    val layout = remember(track, perHour, line) { TrackLayout(track, perHour, line) }
    val lead = solid?.takeIf { k -> layout.rows.any { it.entry.key == k } } ?: layout.rows.firstOrNull()?.entry?.key
    val nowY = if (track.today) layout.y(now).coerceAtMost(layout.height - TrackLayout.PAD) else -100f

    Box(modifier.fillMaxWidth().height(layout.height.dp)) {
        Box(Modifier.offset(x = HOURS + 6.dp).width(TRACK).fillMaxSize().clip(RoundedCornerShape(24.dp)).background(panel))
        val step = if (perHour < 44f) 2 else 1
        layout.hours.forEach { h ->
            Box(Modifier.offset(x = HOURS + 27.dp, y = (h.y - 1).dp).size(6.dp, 2.dp).background(c.mute.copy(alpha = 0.4f)))
            if (h.hour % step == 0 && kotlin.math.abs(h.y - nowY) > 24) Text(
                "${h.hour}", style = DayText.small.tabular().copy(textAlign = TextAlign.Right), color = c.inkSoft,
                modifier = Modifier.offset(y = (h.y - 10).coerceIn(0f, layout.height - 20).dp).width(HOURS - 4.dp).clearAndSetSemantics {}
            )
        }
        layout.gaps.forEach { g -> Free(g, "day:free:${g.free.from}" == selected, onFree) }
        layout.rows.forEach { r ->
            val b = r.entry.first
            val fill = if (r.entry.key == lead) c.accentFilled else sun
            // Something without a length, while something else goes on: at the track's edge, so it covers nothing.
            val inside = b.end == null && layout.rows.any { o -> o !== r && o.entry.first.let { it.end != null && !it.start.isAfter(b.start) && it.end.isAfter(b.start) } }
            val laneWidth = TRACK / b.lanes
            val tall = r.bottom - r.top - 2
            Box(
                Modifier.offset(x = HOURS + 6.dp + if (inside) TRACK - 12.dp else laneWidth * b.lane, y = r.top.dp).size(if (inside) 12.dp else laneWidth - if (b.lanes > 1) 2.dp else 0.dp, tall.coerceAtLeast(TrackLayout.POINT).dp)
                    .clip(RoundedCornerShape((tall / 2).coerceIn(3f, 14f).dp)).background(if (inside) c.accentFilled else fill)
                    .clickable(onClick = { onBlock(r.entry) }).clearAndSetSemantics {},
                contentAlignment = Alignment.Center
            ) {
                if (tall >= 26 && b.lanes < 3) Icon(trackIcon(b, train), contentDescription = null, tint = if (r.entry.key == lead) c.onAccentFilled else onSun, modifier = Modifier.size(if (b.lanes == 1) 22.dp else 17.dp))
            }
            Wire(r, line, b, fill)
            Line(r, line, r.entry.key == selected, compact, onBlock)
        }
        if (track.today) {
            Text(
                "Now", style = DayText.small.copy(fontWeight = FontWeight.Bold, textAlign = TextAlign.Right), color = c.accent, maxLines = 1, softWrap = false,
                modifier = Modifier.offset(y = (nowY - 10).coerceAtLeast(0f).dp).width(HOURS).wrapContentWidth(Alignment.End, unbounded = true).clearAndSetSemantics {}
            )
            Box(Modifier.offset(x = HOURS + 4.dp, y = (nowY - 1.5f).dp).size(TRACK + 4.dp, 3.dp).clip(RoundedCornerShape(2.dp)).background(c.accent))
        }
    }
}

/** From a block to its words, which may stand a little lower. */
@Composable
private fun Wire(r: TrackLayout.Row, line: Float, b: TrackBlock, color: Color) {
    Canvas(Modifier.offset(x = HOURS + 6.dp).size(WORDS - HOURS - 6.dp, 1.dp)) {
        val x0 = TRACK.toPx() * (b.lane + 1) / b.lanes
        val middle = r.lineTop + line / 2
        val from = middle.coerceIn(r.top + 3, (r.bottom - 3).coerceAtLeast(r.top + 3))
        val end = size.width - 3.dp.toPx()
        drawPath(
            Path().apply { moveTo(x0, from.dp.toPx()); lineTo(TRACK.toPx() + 4.dp.toPx(), from.dp.toPx()); lineTo(end - 3.dp.toPx(), middle.dp.toPx()); lineTo(end, middle.dp.toPx()) },
            color, style = Stroke(2.dp.toPx(), join = StrokeJoin.Round)
        )
    }
}

@Composable
private fun Line(r: TrackLayout.Row, line: Float, selected: Boolean, compact: Boolean, onBlock: (TrackEntry) -> Unit) {
    val c = circuitColors
    val b = r.entry.first
    val time = "%02d:%02d".format(b.start.hour, b.start.minute)
    val until = b.end?.let { "%02d:%02d".format(it.hour, it.minute) }
    val more = r.entry.blocks.size - 1
    val tight = compact || LocalDensity.current.fontScale > 1.15f
    // The end is on the track already; words cut short are not.
    val tail = when {
        more > 0 -> "$more more"
        tight && b.title.length > (if (LocalDensity.current.fontScale > 1.15f) 6 else 14) -> null
        b.about -> "about"
        until != null -> "to $until"
        else -> null
    }
    val spoken = listOfNotNull(b.title, if (b.about) "about $time" else time, until?.let { "to $it" }, if (more > 0) "and $more more" else null).joinToString(", ")
    Row(
        Modifier.padding(start = WORDS - 2.dp).offset(y = r.lineTop.dp).fillMaxWidth().height(line.dp).clip(RoundedCornerShape(14.dp))
            .background(if (selected) MaterialTheme.colorScheme.surfaceContainerHighest else Color.Transparent)
            .clickable(role = Role.Button) { onBlock(r.entry) }.padding(start = 8.dp, end = 12.dp).semantics(mergeDescendants = true) { contentDescription = spoken },
        verticalAlignment = Alignment.CenterVertically
    ) {
        Text(time, style = DayText.small.tabular(), color = c.inkSoft, maxLines = 1, softWrap = false, modifier = Modifier.width(46.dp * LocalDensity.current.fontScale.coerceAtLeast(1f)).clearAndSetSemantics {})
        Text(b.title, style = DayText.main.asWritten(), color = c.ink, maxLines = 1, overflow = TextOverflow.Ellipsis, modifier = Modifier.weight(1f).clearAndSetSemantics {})
        if (tail != null) Text(tail, style = DayText.small.tabular(), color = c.inkSoft, maxLines = 1, softWrap = false, modifier = Modifier.padding(start = 8.dp).clearAndSetSemantics {})
    }
}

/** Free time: how long it is, and what could go in it when the shape is tall enough to say so. */
@Composable
private fun Free(g: TrackLayout.Gap, selected: Boolean, onFree: (FreeTime) -> Unit) {
    val c = circuitColors
    val scheme = MaterialTheme.colorScheme
    val tall = g.bottom - g.top
    val scale = LocalDensity.current.fontScale.coerceAtLeast(1f)
    Box(
        Modifier.padding(start = WORDS - 2.dp).offset(y = g.top.dp).fillMaxWidth().height(tall.dp)
            .clip(RoundedCornerShape(minOf(16f, tall / 2).dp)).background(if (selected) scheme.surfaceContainerHighest else scheme.surfaceContainerLow)
            .clickable(role = Role.Button) { onFree(g.free) }.padding(horizontal = 12.dp)
            .semantics(mergeDescendants = true) { if (tall < 26 * scale) contentDescription = g.free.words },
        contentAlignment = Alignment.CenterStart
    ) {
        if (tall >= 26 * scale) Column {
            Text(g.free.words, style = DayText.plain, color = c.inkSoft, maxLines = 1, overflow = TextOverflow.Ellipsis)
            val fits = g.free.fits
            if (fits.isNotEmpty() && tall >= 62 * scale) Text(
                isolate(fits.first().title) + if (fits.size > 1) " and ${fits.size - 1} more" else "",
                style = DayText.small.asWritten(), color = c.inkSoft, maxLines = 1, overflow = TextOverflow.Ellipsis, modifier = Modifier.fillMaxWidth()
            )
        }
    }
}
