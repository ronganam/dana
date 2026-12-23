package io.github.ronganam.dana.ui.screens.day

import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ColumnScope
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.outlined.ExpandLess
import androidx.compose.material.icons.outlined.ExpandMore
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.draw.drawBehind
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.drawscope.Stroke
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.semantics.heading
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.semantics.stateDescription
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.LayoutDirection
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import io.github.ronganam.dana.ui.components.ContentTitle
import io.github.ronganam.dana.ui.screens.common.isolatedParts
import io.github.ronganam.dana.ui.theme.circuitColors
import io.github.ronganam.dana.ui.theme.tabular

/*
 * The line (docs/design.md, "The line"): a time column, a node, the content.
 * The past is ink soft, Now is the one raised block, a moment has a hollow
 * node and its label instead of a time.
 */

/** A row's node: behind us, now, a timed point ahead, or a moment (hollow). */
enum class LineNodeKind { PAST, NOW, POINT, MOMENT }

/** Space above a row's first text line; with the 24sp line it makes a one-line row a 48dp target. */
internal val ROW_PAD = 12.dp
private val NODE_COLUMN = 16.dp
private val COLUMN_GAP = 8.dp

/** The time column grows with the text, so "18:00" always fits it. */
@Composable
private fun timeColumn(): Dp = with(LocalDensity.current) { MaterialTheme.typography.bodyMedium.fontSize.toDp() * 3 }.coerceIn(42.dp, 96.dp)

/**
 * One row of the line: [time] (tabular; "" leaves the column empty), the
 * [node] on the wire, then [content]. The wire runs from row to row; it
 * starts at the node of the [first] and ends at that of the [last].
 */
@Composable
fun LineRow(
    time: String,
    node: LineNodeKind,
    modifier: Modifier = Modifier,
    first: Boolean = false,
    last: Boolean = false,
    content: @Composable ColumnScope.() -> Unit
) {
    val c = circuitColors
    val column = timeColumn()
    val lineCentre = ROW_PAD + with(LocalDensity.current) { 12.sp.toDp() }
    val wire = c.wire
    val dot = when (node) {
        LineNodeKind.PAST -> c.mute
        LineNodeKind.NOW -> c.accent
        LineNodeKind.POINT, LineNodeKind.MOMENT -> c.inkSoft
    }
    Row(
        modifier.fillMaxWidth().drawBehind {
            val fromStart = (column + COLUMN_GAP + NODE_COLUMN / 2).toPx()
            val x = if (layoutDirection == LayoutDirection.Rtl) size.width - fromStart else fromStart
            val y = lineCentre.toPx()
            val r = (if (node == LineNodeKind.NOW) 7.dp else 5.dp).toPx()
            // The wire keeps clear of the node, so a hollow one stays hollow on any surface.
            val clear = r + 4.dp.toPx()
            if (!first && y - clear > 0f) drawLine(wire, Offset(x, 0f), Offset(x, y - clear), 1.5.dp.toPx())
            if (!last && size.height > y + clear) drawLine(wire, Offset(x, y + clear), Offset(x, size.height), 1.5.dp.toPx())
            if (node == LineNodeKind.MOMENT) drawCircle(dot, r - 0.75.dp.toPx(), Offset(x, y), style = Stroke(1.5.dp.toPx()))
            else drawCircle(dot, r, Offset(x, y))
        }
    ) {
        Text(
            time,
            style = MaterialTheme.typography.titleMedium.copy(fontSize = 15.sp, lineHeight = 24.sp, fontWeight = FontWeight.Medium).tabular(),
            color = when (node) { LineNodeKind.NOW -> c.accent; LineNodeKind.PAST -> c.inkSoft; else -> c.ink },
            textAlign = TextAlign.End,
            maxLines = 1,
            softWrap = false,
            modifier = Modifier.width(column).padding(top = ROW_PAD)
        )
        Spacer(Modifier.width(COLUMN_GAP * 2 + NODE_COLUMN))
        Column(Modifier.weight(1f), content = content)
    }
}

/** What a [LineRow] says: a title (its own direction) and one supporting line; a tap when it leads somewhere. */
@Composable
fun LineContent(
    title: String,
    modifier: Modifier = Modifier,
    supporting: String? = null,
    past: Boolean = false,
    titleColor: Color = Color.Unspecified,
    supportingLines: Int = 2,
    titleLines: Int = 2,
    onClickLabel: String = "Open",
    onClick: (() -> Unit)? = null,
    /** A 20dp glyph on the title's line. */
    leading: (@Composable () -> Unit)? = null,
    trailing: (@Composable () -> Unit)? = null
) {
    val c = circuitColors
    Row(
        modifier.fillMaxWidth().clip(RoundedCornerShape(12.dp))
            .then(if (onClick != null) Modifier.clickable(onClickLabel = onClickLabel, onClick = onClick) else Modifier)
            .heightIn(min = 48.dp),
        verticalAlignment = Alignment.CenterVertically
    ) {
        if (leading != null) Box(Modifier.align(Alignment.Top).padding(top = ROW_PAD + 2.dp, end = 8.dp)) { leading() }
        ContentTitle(
            title,
            Modifier.weight(1f).padding(vertical = ROW_PAD),
            // One part alone keeps its own direction: a Hebrew sentence with an hour in it reads in order.
            supporting = supporting?.let { if (" · " in it) isolatedParts(it) else it },
            titleStyle = MaterialTheme.typography.titleMedium.copy(fontWeight = FontWeight.Medium),
            supportingStyle = MaterialTheme.typography.bodyMedium,
            titleColor = if (titleColor != Color.Unspecified) titleColor else if (past) c.inkSoft else c.ink,
            supportingColor = c.inkSoft,
            titleLines = titleLines,
            supportingLines = supportingLines
        )
        if (trailing != null) Box(Modifier.padding(start = 8.dp)) { trailing() }
    }
}

/**
 * A folding part of the line ("Earlier", "Tomorrow"): its name (18 / 600), its
 * [summary] while there is one, and the arrow; the whole row opens and closes it.
 */
@Composable
fun LineFold(title: String, summary: String?, open: Boolean, onToggle: () -> Unit, modifier: Modifier = Modifier) {
    val c = circuitColors
    Row(
        modifier.fillMaxWidth().clip(RoundedCornerShape(12.dp))
            .clickable(onClickLabel = if (open) "Close" else "Open", onClick = onToggle)
            .semantics { stateDescription = if (open) "Open" else "Closed" }
            .heightIn(min = 48.dp),
        verticalAlignment = Alignment.CenterVertically
    ) {
        ContentTitle(
            title,
            Modifier.weight(1f).padding(vertical = ROW_PAD),
            supporting = summary?.takeIf { it.isNotBlank() },
            titleStyle = lineHeading(),
            titleColor = c.ink,
            supportingColor = c.inkSoft,
            supportingLines = 2,
            titleModifier = Modifier.semantics { heading() }
        )
        Icon(
            if (open) Icons.Outlined.ExpandLess else Icons.Outlined.ExpandMore,
            contentDescription = null, tint = c.inkSoft, modifier = Modifier.padding(horizontal = 8.dp).size(24.dp)
        )
    }
}

/** The parts' names on the line (Earlier, Now, Tomorrow, Someday): a section title. */
@Composable
internal fun lineHeading() = MaterialTheme.typography.titleMedium.copy(fontSize = 18.sp, lineHeight = 24.sp, fontWeight = FontWeight.SemiBold)
