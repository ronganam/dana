package io.github.ronganam.dana.ui.shell

import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.selection.selectable
import androidx.compose.foundation.selection.selectableGroup
import androidx.compose.material3.LocalContentColor
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.ui.semantics.Role
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.fillMaxHeight
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.ui.Alignment
import androidx.compose.ui.draw.clip
import androidx.compose.foundation.layout.height
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.CalendarToday
import androidx.compose.material.icons.filled.Forum
import androidx.compose.material.icons.filled.GridView
import androidx.compose.material.icons.outlined.CalendarToday
import androidx.compose.material.icons.outlined.Forum
import androidx.compose.material.icons.outlined.GridView
import androidx.compose.foundation.layout.Column
import androidx.compose.material3.Badge
import androidx.compose.material3.BadgedBox
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.remember
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.semantics.clearAndSetSemantics
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import io.github.ronganam.dana.ui.components.RollingText
import io.github.ronganam.dana.ui.components.popOnRise
import io.github.ronganam.dana.ui.theme.circuitColors
import io.github.ronganam.dana.ui.viewmodels.Place

/** A place's icon in the nav: outlined, filled when it is the current place. */
private fun Place.icon(selected: Boolean): ImageVector = when (this) {
    Place.DAY -> if (selected) Icons.Filled.CalendarToday else Icons.Outlined.CalendarToday
    Place.MESSAGES -> if (selected) Icons.Filled.Forum else Icons.Outlined.Forum
    Place.LIBRARY -> if (selected) Icons.Filled.GridView else Icons.Outlined.GridView
}

/** What a screen reader hears for a place: its name, and how many people wait for an answer in Messages. */
private fun Place.spoken(count: Int): String = when (count) {
    0 -> label
    1 -> "$label, 1 person is waiting"
    else -> "$label, $count people are waiting"
}

@Composable
private fun PlaceIcon(place: Place, selected: Boolean, count: Int) {
    val c = circuitColors
    // Picking a place gives its icon a small springy pop.
    val icon = @Composable { Icon(place.icon(selected), contentDescription = null, modifier = Modifier.popOnRise(if (selected) 1 else 0)) }
    // A badge that shows up while the nav is on screen pops in; one already there when it opened just sits.
    val hadNone = remember { booleanArrayOf(count == 0) }
    if (count == 0) hadNone[0] = true
    if (count > 0) {
        BadgedBox(badge = {
            // Warm: the count is what waits on the owner. It pops when it rises and rolls when it changes.
            Badge(containerColor = c.warm, contentColor = c.onWarm, modifier = Modifier.popOnRise(count, popOnAttach = hadNone[0])) {
                RollingText(if (count > 99) "99+" else count.toString())
            }
        }) { icon() }
    } else icon()
}

@Composable
private fun PlaceLabel(place: Place, selected: Boolean) {
    Text(
        place.label,
        style = MaterialTheme.typography.labelMedium.copy(fontWeight = if (selected) FontWeight.Bold else FontWeight.Medium),
        maxLines = 1,
        softWrap = false,
        // The item says its name itself ([spoken]).
        modifier = Modifier.clearAndSetSemantics {}
    )
}

/**
 * The places, in one row at the bottom of the first pane (folded: of the screen), always at the same spot: a pill under
 * the current one's icon; the picked icon pops. Messages carries how many people wait for an
 * answer (a warm badge that pops when it rises). Tapping the current place again goes back to its list.
 */
@Composable
fun ShellNav(
    current: Place,
    places: List<Place>,
    waiting: Int,
    onPlace: (Place) -> Unit,
    modifier: Modifier = Modifier
) {
    val scheme = MaterialTheme.colorScheme
    Row(modifier.height(72.dp).selectableGroup()) {
        places.forEach { place ->
            val selected = place == current
            val count = if (place == Place.MESSAGES) waiting else 0
            Column(
                Modifier.weight(1f).fillMaxHeight().selectable(selected, role = Role.Tab, interactionSource = null, indication = null) { onPlace(place) }
                    .semantics { contentDescription = place.spoken(count) },
                horizontalAlignment = Alignment.CenterHorizontally, verticalArrangement = Arrangement.Center
            ) {
                CompositionLocalProvider(LocalContentColor provides if (selected) circuitColors.accent else scheme.onSurfaceVariant) {
                    Box(Modifier.size(56.dp, 32.dp).clip(RoundedCornerShape(16.dp)).background(if (selected) scheme.surfaceContainerHighest else Color.Transparent), contentAlignment = Alignment.Center) {
                        PlaceIcon(place, selected, count)
                    }
                }
                CompositionLocalProvider(LocalContentColor provides if (selected) scheme.onSurface else scheme.onSurfaceVariant) { PlaceLabel(place, selected) }
            }
        }
    }
}
