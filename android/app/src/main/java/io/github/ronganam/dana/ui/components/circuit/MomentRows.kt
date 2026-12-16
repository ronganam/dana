package io.github.ronganam.dana.ui.components.circuit

import androidx.compose.animation.core.animateFloatAsState
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.outlined.KeyboardArrowRight
import androidx.compose.material.icons.outlined.KeyboardArrowDown
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.rotate
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.semantics.heading
import androidx.compose.ui.semantics.role
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.semantics.stateDescription
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.text.style.TextDirection
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import io.github.ronganam.dana.ui.theme.DanaSans
import io.github.ronganam.dana.ui.theme.circuitColors

/** A moment's headline (Dana's sentence about the day or the week): 30sp, in its own direction, on the left edge. */
val MomentHeadline = TextStyle(
    fontFamily = DanaSans, fontWeight = FontWeight.SemiBold, fontSize = 30.sp, lineHeight = 38.sp, letterSpacing = (-0.5).sp,
    textDirection = TextDirection.Content, textAlign = TextAlign.Left
)

/** The top of a moment: what it is and for when as one quiet line, then Dana's headline as the page's title. */
@Composable
fun MomentHeader(kicker: String, headline: String, modifier: Modifier = Modifier) {
    val c = circuitColors
    Column(modifier.fillMaxWidth()) {
        Text(kicker, style = MaterialTheme.typography.titleMedium, color = c.inkSoft)
        Text(headline, style = MomentHeadline, color = c.ink, modifier = Modifier.fillMaxWidth().padding(top = 8.dp).semantics { heading() })
    }
}

/**
 * A row of a moment: a plain 24dp icon ([lead] replaces it), words that wrap
 * instead of being cut ([titleLines]), and one trailing thing. A row that
 * opens something without a [trailing] shows a chevron. [dim]: dealt with.
 */
@Composable
fun MomentRow(
    title: String,
    modifier: Modifier = Modifier,
    supporting: String? = null,
    icon: ImageVector? = null,
    iconTint: Color = Color.Unspecified,
    supportingColor: Color = Color.Unspecified,
    titleLines: Int = 6,
    supportingLines: Int = 2,
    dim: Boolean = false,
    selected: Boolean = false,
    lead: (@Composable () -> Unit)? = null,
    trailing: (@Composable () -> Unit)? = null,
    onClick: (() -> Unit)? = null
) {
    val c = circuitColors
    Row(
        modifier
            .fillMaxWidth()
            .then(if (selected) Modifier.momentSelected() else Modifier)
            .then(if (onClick != null) Modifier.clickable(onClick = onClick) else Modifier)
            .heightIn(min = 64.dp)
            .padding(start = 16.dp, end = if (trailing != null) 8.dp else 16.dp, top = 12.dp, bottom = 12.dp),
        verticalAlignment = Alignment.CenterVertically
    ) {
        if (lead != null || icon != null) {
            Box(Modifier.width(28.dp), contentAlignment = Alignment.Center) {
                if (lead != null) lead()
                else if (icon != null) Icon(icon, contentDescription = null, tint = if (iconTint == Color.Unspecified) c.inkSoft else iconTint, modifier = Modifier.size(24.dp))
            }
            Spacer(Modifier.width(14.dp))
        }
        Column(Modifier.weight(1f)) {
            Text(
                title,
                style = MaterialTheme.typography.bodyLarge.copy(fontWeight = FontWeight.Medium, textDirection = TextDirection.Content, textAlign = TextAlign.Left),
                color = if (dim) c.inkSoft else c.ink, maxLines = titleLines, overflow = TextOverflow.Ellipsis,
                modifier = Modifier.fillMaxWidth()
            )
            // Lines of different people's words keep their own direction, on one edge.
            supporting?.lines()?.filter { it.isNotBlank() }?.forEach { line ->
                Text(
                    line,
                    style = MaterialTheme.typography.bodyMedium.copy(textDirection = TextDirection.Content, textAlign = TextAlign.Left),
                    color = if (supportingColor == Color.Unspecified || dim) c.inkSoft else supportingColor,
                    maxLines = supportingLines, overflow = TextOverflow.Ellipsis,
                    modifier = Modifier.fillMaxWidth().padding(top = 2.dp)
                )
            }
        }
        if (trailing != null) {
            Spacer(Modifier.width(8.dp))
            trailing()
        } else if (onClick != null) {
            Spacer(Modifier.width(8.dp))
            Icon(Icons.AutoMirrored.Outlined.KeyboardArrowRight, contentDescription = null, tint = c.mute, modifier = Modifier.size(20.dp))
        }
    }
}

@Composable
private fun Modifier.momentSelected(): Modifier {
    val accent = circuitColors.accent
    val wash = io.github.ronganam.dana.ui.theme.hues.tint(accent)
    return this.then(Modifier.background(wash))
}

/** A row that unfolds the rows after it: the title, what is inside as one line, and a chevron that turns. */
@Composable
fun FoldRow(
    title: String, supporting: String?, icon: ImageVector?, open: Boolean, modifier: Modifier = Modifier,
    iconTint: Color = Color.Unspecified, lead: (@Composable () -> Unit)? = null, onToggle: () -> Unit
) {
    val turn by animateFloatAsState(if (open) 180f else 0f, label = "fold")
    MomentRow(
        title, modifier.semantics { stateDescription = if (open) "Expanded" else "Collapsed"; role = Role.Button },
        supporting = if (open) null else supporting, icon = icon, iconTint = iconTint, lead = lead, supportingLines = 1,
        trailing = {
            Icon(Icons.Outlined.KeyboardArrowDown, contentDescription = null, tint = circuitColors.inkSoft, modifier = Modifier.padding(end = 8.dp).size(24.dp).rotate(turn))
        },
        onClick = onToggle
    )
}
