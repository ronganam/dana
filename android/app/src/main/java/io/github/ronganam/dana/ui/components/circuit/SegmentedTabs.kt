package io.github.ronganam.dana.ui.components.circuit

import androidx.compose.foundation.background
import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.selection.selectable
import androidx.compose.foundation.selection.selectableGroup
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import io.github.ronganam.dana.ui.theme.circuitColors
import io.github.ronganam.dana.ui.theme.tabular

/** One segment of [SegmentedTabs]: its label and an optional count (shown as a plain number after it). */
data class Segment(val label: String, val count: Int = 0)

/**
 * A connected button group for a place's views (the web's segmented
 * control): one tonal track, the picked segment filled in the accent
 * container, the others plain; a count as a plain number after the label.
 * It scrolls sideways when the pane is narrower than its segments.
 */
@Composable
fun SegmentedTabs(
    segments: List<Segment>,
    selected: Int,
    onPick: (Int) -> Unit,
    modifier: Modifier = Modifier
) {
    val c = circuitColors
    Box(modifier.horizontalScroll(rememberScrollState())) {
        Row(
            Modifier
                .clip(RoundedCornerShape(24.dp))
                .background(MaterialTheme.colorScheme.surfaceContainerHigh)
                .padding(4.dp)
                .selectableGroup(),
            horizontalArrangement = Arrangement.spacedBy(2.dp),
            verticalAlignment = Alignment.CenterVertically
        ) {
            segments.forEachIndexed { i, s ->
                val on = i == selected
                Row(
                    Modifier
                        .heightIn(min = 40.dp)
                        .clip(RoundedCornerShape(20.dp))
                        .background(if (on) c.accentTonal else Color.Transparent)
                        .selectable(selected = on, role = Role.Tab, onClick = { onPick(i) })
                        .padding(horizontal = 16.dp),
                    verticalAlignment = Alignment.CenterVertically
                ) {
                    Text(
                        s.label,
                        style = MaterialTheme.typography.labelLarge,
                        color = if (on) c.onAccentTonal else c.ink,
                        maxLines = 1
                    )
                    if (s.count > 0) Text(
                        s.count.toString(),
                        style = MaterialTheme.typography.labelLarge.copy(fontWeight = FontWeight.Normal).tabular(),
                        color = if (on) c.onAccentTonal else c.inkSoft,
                        maxLines = 1,
                        modifier = Modifier.padding(start = 6.dp)
                    )
                }
            }
        }
    }
}
