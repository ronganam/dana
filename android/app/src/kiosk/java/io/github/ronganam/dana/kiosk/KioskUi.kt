package io.github.ronganam.dana.kiosk

import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Switch
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import io.github.ronganam.dana.ui.components.accentFill
import io.github.ronganam.dana.ui.theme.circuitColors

/*
 * The wall tablet's native controls (`docs/design.md` §5, "Wall tablet"): the
 * phone's tokens at a larger scale, read from a step or two away and reached
 * at arm's length. Every target is at least [KioskSize.target] tall, buttons
 * are fully rounded, labels are sentence case in Roboto Flex.
 */

object KioskSize {
    /** The smallest touch target on the wall (≥ 64dp: Fitts at a wall reach). */
    val target = 64.dp
}

/** How loud a [KioskButton] is: the one filled per region, tonal, or text. */
enum class KioskEmphasis { FILLED, TONAL, TEXT }

/**
 * A 64dp, fully rounded button. FILLED is the static violet gradient with dark
 * text (one per region); TONAL the accent container; TEXT words only
 * ([color]: the error colour for a destructive action).
 */
@Composable
fun KioskButton(
    text: String,
    modifier: Modifier = Modifier,
    emphasis: KioskEmphasis = KioskEmphasis.TONAL,
    enabled: Boolean = true,
    color: Color = Color.Unspecified,
    onClick: () -> Unit,
) {
    val c = circuitColors
    val cs = MaterialTheme.colorScheme
    val shape = RoundedCornerShape(32.dp)
    val bg = when (emphasis) {
        KioskEmphasis.FILLED -> Modifier.background(accentFill(enabled), shape)
        KioskEmphasis.TONAL -> Modifier.background(if (enabled) cs.primaryContainer else cs.surfaceContainerHigh, shape)
        KioskEmphasis.TEXT -> Modifier
    }
    val ink = when {
        color != Color.Unspecified -> color
        emphasis == KioskEmphasis.FILLED -> c.onAccentFilled
        emphasis == KioskEmphasis.TONAL -> if (enabled) cs.onPrimaryContainer else c.mute
        else -> c.accent
    }
    Box(
        modifier.heightIn(min = KioskSize.target).clip(shape).then(bg)
            .clickable(enabled = enabled, role = Role.Button, onClick = onClick)
            .padding(horizontal = 28.dp),
        contentAlignment = Alignment.Center
    ) {
        Text(text, style = MaterialTheme.typography.titleMedium.copy(fontSize = 18.sp, fontWeight = FontWeight.SemiBold), color = ink, maxLines = 1)
    }
}

/** One row of a group: a title (and one supporting line) and a switch at the end; the whole row (64dp) flips it. */
@Composable
fun KioskSwitchRow(title: String, checked: Boolean, supporting: String? = null, onChange: (Boolean) -> Unit) {
    val c = circuitColors
    Row(
        Modifier.fillMaxWidth().heightIn(min = KioskSize.target)
            .clickable(role = Role.Switch) { onChange(!checked) }
            .padding(horizontal = 20.dp, vertical = 10.dp),
        verticalAlignment = Alignment.CenterVertically
    ) {
        Column(Modifier.weight(1f)) {
            Text(title, style = MaterialTheme.typography.titleMedium.copy(fontSize = 18.sp), color = c.ink)
            if (supporting != null) Text(supporting, style = MaterialTheme.typography.bodyMedium, color = c.inkSoft)
        }
        Spacer(Modifier.width(16.dp))
        Switch(checked = checked, onCheckedChange = null)
    }
}

/** One row of a group that only says something: a label and its value, or a sentence. */
@Composable
fun KioskInfoRow(title: String, supporting: String? = null, titleColor: Color = Color.Unspecified) {
    val c = circuitColors
    Column(
        Modifier.fillMaxWidth().heightIn(min = KioskSize.target).padding(horizontal = 20.dp, vertical = 12.dp),
        verticalArrangement = Arrangement.Center
    ) {
        Text(title, style = MaterialTheme.typography.titleMedium.copy(fontSize = 18.sp),
            color = if (titleColor != Color.Unspecified) titleColor else c.ink, maxLines = 2, overflow = TextOverflow.Ellipsis)
        if (supporting != null) Text(supporting, style = MaterialTheme.typography.bodyMedium, color = c.inkSoft)
    }
}
