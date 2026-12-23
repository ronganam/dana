package io.github.ronganam.dana.ui.components.circuit

import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.RowScope
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.filled.ArrowBack
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.semantics.heading
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextDirection
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import io.github.ronganam.dana.ui.theme.circuitColors

/**
 * The header of every drill-down and settings page (docs/design.md §3, "Page
 * header"): a 48dp back arrow ("Back"), the page title (22sp / 500) on the
 * same row, and at most two trailing [actions] (48dp icon buttons with a
 * label, or one text button). One back affordance per page: [onBack] null
 * (unfolded, where the page is a pane beside its list) drops the arrow and
 * the title sits on the 16dp margin. [supporting] is one optional line under
 * the title in words ("3 recorded · 1 today"), never a kicker above it. A
 * Hebrew title keeps the chrome English: only the title's own words take
 * their direction. [titleLines]: more than one where the title is a whole
 * sentence that would be cut (a screen about one thing Dana noticed).
 */
@Composable
fun PageHeader(
    title: String,
    onBack: (() -> Unit)?,
    modifier: Modifier = Modifier,
    supporting: String? = null,
    titleLines: Int = 1,
    actions: (@Composable RowScope.() -> Unit)? = null
) {
    val c = circuitColors
    Column(modifier.fillMaxWidth().padding(top = 4.dp, bottom = 4.dp)) {
        Row(
            Modifier.fillMaxWidth().heightIn(min = 56.dp).padding(start = if (onBack != null) 4.dp else 16.dp, end = 4.dp),
            verticalAlignment = Alignment.CenterVertically
        ) {
            if (onBack != null) {
                IconButton(onClick = onBack, modifier = Modifier.size(48.dp)) {
                    Icon(Icons.AutoMirrored.Filled.ArrowBack, contentDescription = "Back", tint = c.ink)
                }
                Spacer(Modifier.width(4.dp))
            }
            Text(
                title,
                style = MaterialTheme.typography.titleLarge.copy(
                    fontSize = 22.sp, lineHeight = 28.sp, fontWeight = FontWeight.Medium,
                    textDirection = TextDirection.ContentOrLtr,
                    textAlign = androidx.compose.ui.text.style.TextAlign.Left
                ),
                color = c.ink,
                maxLines = titleLines,
                overflow = TextOverflow.Ellipsis,
                modifier = Modifier.weight(1f).padding(end = 8.dp).semantics { heading() }
            )
            if (actions != null) Row(verticalAlignment = Alignment.CenterVertically) { actions() }
        }
        if (!supporting.isNullOrBlank()) Text(
            supporting,
            style = MaterialTheme.typography.bodyMedium.copy(textDirection = TextDirection.Content, textAlign = androidx.compose.ui.text.style.TextAlign.Left),
            color = c.inkSoft,
            maxLines = 2,
            overflow = TextOverflow.Ellipsis,
            modifier = Modifier.padding(start = if (onBack != null) 56.dp else 16.dp, end = 16.dp)
        )
    }
}

/**
 * Back from an item of Library that takes over the place (Shopping, Money,
 * Projects) to Library's list: set by the shell around the item's list, read by
 * the item's top level as its [PageHeader]'s `onBack` (null elsewhere).
 */
val LocalPageBack = androidx.compose.runtime.compositionLocalOf<(() -> Unit)?> { null }

/** A labelled 48dp icon action for a [PageHeader] (or any header). */
@Composable
fun HeaderAction(
    icon: androidx.compose.ui.graphics.vector.ImageVector,
    label: String,
    onClick: () -> Unit,
    modifier: Modifier = Modifier,
    enabled: Boolean = true
) {
    IconButton(onClick = onClick, enabled = enabled, modifier = modifier.size(48.dp)) {
        Icon(icon, contentDescription = label, tint = circuitColors.inkSoft)
    }
}
