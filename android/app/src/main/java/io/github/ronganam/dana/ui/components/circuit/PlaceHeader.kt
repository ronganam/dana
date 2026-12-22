package io.github.ronganam.dana.ui.components.circuit

import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.semantics.heading
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.style.TextDirection
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import io.github.ronganam.dana.ui.theme.circuitColors

/** A place's header row: [top] from the top of the place, [row] tall, on the [margin] every place's content keeps. */
object HeaderSlot {
    val top = 8.dp
    val row = 48.dp
    val margin = 16.dp
    /** Between the title and the buttons. */
    val gap = 8.dp
}

/**
 * A place's header: the title (34sp), an optional supporting line under it
 * and the place's own actions at the end. It scrolls with the content.
 */
@Composable
fun PlaceHeader(title: String, modifier: Modifier = Modifier, supporting: String? = null, trailing: (@Composable () -> Unit)? = null) {
    val c = circuitColors
    Column(modifier.fillMaxWidth().padding(start = HeaderSlot.margin, end = HeaderSlot.margin, top = HeaderSlot.top)) {
        Row(Modifier.fillMaxWidth().heightIn(min = HeaderSlot.row), verticalAlignment = Alignment.CenterVertically) {
            Text(
                title,
                style = io.github.ronganam.dana.ui.theme.PlaceTitle.copy(textDirection = TextDirection.Content, textAlign = androidx.compose.ui.text.style.TextAlign.Left),
                color = c.ink,
                maxLines = 2,
                overflow = TextOverflow.Ellipsis,
                modifier = Modifier.weight(1f).semantics { heading() }
            )
            if (trailing != null) Row(Modifier.padding(start = HeaderSlot.gap), horizontalArrangement = androidx.compose.foundation.layout.Arrangement.spacedBy(HeaderSlot.gap), verticalAlignment = Alignment.CenterVertically) { trailing() }
        }
        if (supporting != null) Text(
            supporting,
            style = MaterialTheme.typography.bodyMedium.copy(textDirection = TextDirection.Content, textAlign = androidx.compose.ui.text.style.TextAlign.Left),
            color = c.inkSoft
        )
    }
}
