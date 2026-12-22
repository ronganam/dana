package io.github.ronganam.dana.ui.screens.now

import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.*
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.outlined.AutoMode
import androidx.compose.material.icons.outlined.DirectionsBus
import androidx.compose.material.icons.outlined.DirectionsCar
import androidx.compose.material.icons.outlined.Laptop
import androidx.compose.material.icons.outlined.Sync
import androidx.compose.material.icons.outlined.Timer
import androidx.compose.material.icons.outlined.Train
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.*
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableLongStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Shape
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.semantics.heading
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import io.github.ronganam.dana.ui.components.ContentTitle
import io.github.ronganam.dana.ui.components.circuit.CircuitNode
import io.github.ronganam.dana.ui.components.circuit.GroupedSection
import io.github.ronganam.dana.ui.components.circuit.LocalNodeSurface
import io.github.ronganam.dana.ui.components.circuit.NodeShape
import io.github.ronganam.dana.ui.components.circuit.NodeSize
import io.github.ronganam.dana.ui.components.circuit.NodeState
import io.github.ronganam.dana.ui.components.circuit.StepLineMini
import io.github.ronganam.dana.ui.theme.circuitColors
import io.github.ronganam.dana.ui.theme.tabular
import kotlinx.coroutines.delay

/*
 * The live activities as rows (the Day's Now block, the tabletop frame): one
 * waiting for your OK with "Review", a running one with its steps or time.
 */

/** What the live rows can do. */
class LiveHandlers(
    /** A `server` button (Approve / Deny). */
    val act: (NowLiveRow, String) -> Unit,
    /** The row tapped: where its `open` leads. */
    val open: (NowLiveRow) -> Unit,
    /** A waiting run tapped: its page (what it wants, its buttons). Null: [open]. */
    val review: ((NowLiveRow) -> Unit)? = null
)

/** A run waiting for your OK: the warm lead, what it is, what it wants in words, and "Review" (its page has the buttons). */
@Composable
fun LiveWaitingRow(row: NowLiveRow, handlers: LiveHandlers) {
    val review = handlers.review ?: handlers.open
    NowRowLayout(
        title = row.title,
        supporting = liveLineShown(row.line),
        leading = { IconCircle(row.glyph.vector(), circuitColors.warm) },
        dense = true,
        onClickLabel = "Open",
        onClick = { review(row) },
        trailing = { TonalAction("Review") { review(row) } }
    )
}

/** A running activity: its glyph in a violet circle, what it is, what it does in words, its steps or time at the end. */
@Composable
fun LiveRow(row: NowLiveRow, handlers: LiveHandlers) {
    val nowMs = rememberMinuteClock()
    NowRowLayout(
        title = row.title,
        supporting = liveLineShown(row.line),
        leading = { IconCircle(row.glyph.vector(), circuitColors.accent) },
        trailing = { LiveTrailingView(row.trailing, nowMs) },
        dense = true,
        onClick = { handlers.open(row) }
    )
}

/**
 * A waiting run as a card on the warm surface (the tabletop frame): what it
 * wants to do and its buttons (the first filled, the second as text); Open
 * leads to its conversation.
 */
@Composable
fun LiveWaitingCard(row: NowLiveRow, shape: Shape, handlers: LiveHandlers, modifier: Modifier = Modifier) {
    val c = circuitColors
    Column(modifier.fillMaxWidth().padding(horizontal = NOW_GUTTER).clip(shape).background(c.warmSurface)) {
        CompositionLocalProvider(LocalNodeSurface provides c.warmSurface) {
            Row(
                Modifier.fillMaxWidth().clickable(onClickLabel = "Open") { handlers.open(row) }
                    .heightIn(min = 56.dp).padding(start = 16.dp, end = 16.dp, top = 10.dp, bottom = 4.dp),
                verticalAlignment = Alignment.CenterVertically
            ) {
                CircuitNode(NodeShape.RoundedSquare, NodeState.Waiting, size = NodeSize.Leading, icon = row.glyph.vector())
                Spacer(Modifier.width(12.dp))
                ContentTitle(
                    row.title,
                    Modifier.weight(1f),
                    supporting = NowLive.friendlyLine(row.line).takeIf { it.isNotBlank() },
                    titleStyle = MaterialTheme.typography.titleMedium.copy(fontWeight = FontWeight.SemiBold),
                    titleColor = c.ink,
                    supportingColor = c.inkSoft,
                    titleLines = 2,
                    supportingLines = 3,
                    titleModifier = Modifier.semantics { heading() }
                )
            }
            Row(
                Modifier.fillMaxWidth().padding(start = 16.dp + 32.dp + 12.dp - 4.dp, end = 12.dp, bottom = 8.dp),
                verticalAlignment = Alignment.CenterVertically
            ) {
                row.actions.forEachIndexed { i, a ->
                    if (i == 0) FilledAction(a.label) { handlers.act(row, a.id) } else TextAction(a.label, c.warm) { handlers.act(row, a.id) }
                }
                Spacer(Modifier.weight(1f))
                if (row.open.isNotBlank()) TextAction("Open", c.warm) { handlers.open(row) }
            }
        }
    }
}

/** "Going on" (the tabletop frame): the running activities as one group. */
@Composable
fun GoingOnSection(rows: List<NowLiveRow>, handlers: LiveHandlers, modifier: Modifier = Modifier) {
    GroupedSection(modifier, title = "Going on") {
        rows.forEach { r -> item(key = r.id) { LiveRow(r, handlers) } }
    }
}

@Composable
private fun LiveTrailingView(t: LiveTrailing, nowMs: Long) {
    val c = circuitColors
    val style = MaterialTheme.typography.bodyMedium.tabular()
    when (t) {
        is LiveTrailing.Steps -> Column(horizontalAlignment = Alignment.End) {
            Text("${t.done} of ${t.total}", style = style, color = c.inkSoft)
            StepLineMini(t.done, t.total, Modifier.padding(top = 4.dp), width = (14 * t.total).coerceIn(40, 72).dp)
        }
        is LiveTrailing.Since -> Text(NowLive.elapsed(t.sinceMs, nowMs), style = style, color = c.inkSoft)
        is LiveTrailing.At -> Text(NowLive.clock(t.toMs), style = MaterialTheme.typography.titleMedium.tabular(), color = c.ink)
        LiveTrailing.None -> Unit
    }
}

/** The wall clock in ms, ticking once a minute (for "14 min"). */
@Composable
private fun rememberMinuteClock(): Long {
    var now by remember { mutableLongStateOf(System.currentTimeMillis()) }
    LaunchedEffect(Unit) {
        while (true) {
            delay(60_000L - now % 60_000L)
            now = System.currentTimeMillis()
        }
    }
    return now
}

/** A glyph for a live activity's kind. */
internal fun LiveGlyph.vector(): ImageVector = when (this) {
    LiveGlyph.RUN -> Icons.Outlined.AutoMode
    LiveGlyph.CODE -> Icons.Outlined.Laptop
    LiveGlyph.TRAIN -> Icons.Outlined.Train
    LiveGlyph.BUS -> Icons.Outlined.DirectionsBus
    LiveGlyph.CAR -> Icons.Outlined.DirectionsCar
    LiveGlyph.TIMER -> Icons.Outlined.Timer
    LiveGlyph.OTHER -> Icons.Outlined.Sync
}

/** A live line as a row shows it: in words, each part isolated, read left to right (a Hebrew session name first doesn't flip it). */
internal fun liveLineShown(line: String): String? {
    val words = NowLive.friendlyLine(line).takeIf { it.isNotBlank() } ?: return null
    val iso = { s: String -> io.github.ronganam.dana.ui.components.isolate(s) }
    return "‎" + words.split(" · ").joinToString(" ‎·‎ ") { part ->
        val label = part.substringBefore(": ", "")
        if (label.isEmpty()) iso(part) else iso(label) + ":‎ " + iso(part.substringAfter(": "))
    }
}
