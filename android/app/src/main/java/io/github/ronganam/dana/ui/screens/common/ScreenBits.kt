package io.github.ronganam.dana.ui.screens.common

import androidx.compose.foundation.background
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.remember
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.style.TextDirection
import androidx.compose.ui.unit.dp
import io.github.ronganam.dana.ui.components.HueMark
import io.github.ronganam.dana.ui.components.MetaLabel
import io.github.ronganam.dana.ui.components.riseIn
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale

/**
 * An empty or error state (docs/design.md §3, "Empty state"): one plain
 * sentence ([title], 16/500) with at most one short line under it
 * ([message], ink soft) and one tonal action. No icon in a circle, no
 * illustration, no cute copy. [hue] is kept for old callers and ignored.
 */
@Composable
fun QuietEmptyState(
    title: String,
    message: String,
    modifier: Modifier = Modifier,
    actionLabel: String? = null,
    @Suppress("UNUSED_PARAMETER") hue: Color = MaterialTheme.colorScheme.primary,
    onAction: (() -> Unit)? = null
) {
    EmptyNote(title, modifier, supporting = message.ifBlank { null }, actionLabel = actionLabel, onAction = onAction)
}

/** The one empty / error state: a sentence, an optional line under it, an optional tonal action. */
@Composable
fun EmptyNote(
    text: String,
    modifier: Modifier = Modifier,
    supporting: String? = null,
    actionLabel: String? = null,
    error: Boolean = false,
    onAction: (() -> Unit)? = null
) {
    Column(
        modifier = modifier.fillMaxWidth().padding(horizontal = 16.dp, vertical = 24.dp),
        verticalArrangement = Arrangement.spacedBy(4.dp)
    ) {
        Text(
            text = text,
            style = MaterialTheme.typography.titleMedium.copy(fontWeight = androidx.compose.ui.text.font.FontWeight.Medium),
            color = if (error) MaterialTheme.colorScheme.error else MaterialTheme.colorScheme.onSurface
        )
        if (supporting != null) Text(
            text = supporting,
            style = MaterialTheme.typography.bodyMedium,
            color = MaterialTheme.colorScheme.onSurfaceVariant
        )
        if (actionLabel != null && onAction != null) {
            androidx.compose.material3.FilledTonalButton(onClick = onAction, modifier = Modifier.padding(top = 12.dp)) {
                Text(actionLabel)
            }
        }
    }
}

/** Loading: a thin indeterminate line under the header, never a shimmer wall or a big spinner. */
@Composable
fun LoadingLine(modifier: Modifier = Modifier) {
    androidx.compose.material3.LinearProgressIndicator(
        modifier = modifier.fillMaxWidth().padding(horizontal = 16.dp, vertical = 12.dp).clip(CircleShape),
        trackColor = MaterialTheme.colorScheme.surfaceContainerHigh
    )
}

/** Follow the content's script for alignment/direction (Hebrew items right-align, Latin left-align). */
fun TextStyle.auto(): TextStyle = copy(textDirection = TextDirection.Content)

/** Small coloured dot followed by a mono label. */
@Composable
fun DotLabel(text: String, color: Color, modifier: Modifier = Modifier) {
    Row(modifier = modifier, verticalAlignment = Alignment.CenterVertically) {
        Box(Modifier.size(6.dp).clip(CircleShape).background(color))
        Spacer(Modifier.width(6.dp))
        MetaLabel(text, color = MaterialTheme.colorScheme.onSurfaceVariant)
    }
}

/**
 * True when most letters of [s] are Hebrew / Arabic — not just the first:
 * "אלייה needs a different date" is an English line, so it stays left to right.
 */
fun mostlyRtl(s: String): Boolean {
    var rtl = 0
    var ltr = 0
    for (ch in s) {
        when (Character.getDirectionality(ch)) {
            Character.DIRECTIONALITY_RIGHT_TO_LEFT, Character.DIRECTIONALITY_RIGHT_TO_LEFT_ARABIC -> rtl++
            Character.DIRECTIONALITY_LEFT_TO_RIGHT -> ltr++
        }
    }
    return rtl > ltr
}

/**
 * A title or label laid out by the line's majority script (see [mostlyRtl]),
 * on the interface's left edge like every row (docs/design.md §4).
 */
fun TextStyle.byScript(s: String): TextStyle = copy(
    textDirection = if (mostlyRtl(s)) TextDirection.Rtl else TextDirection.Ltr,
    textAlign = androidx.compose.ui.text.style.TextAlign.Left
)

/**
 * A "WhatsApp · גל · 7 min ago" kicker kept in its order: each part is
 * isolated and the separators are strong left-to-right, so a Hebrew name
 * doesn't pull the number next to it across. The dot is isolated too: Android
 * passes over the run two after a reordered one (`AndroidBidi.directions`), and
 * would leave a number that ends a Hebrew part ("רחוב הנמל 12") on its wrong side.
 */
fun isolatedParts(s: String): String =
    s.split(" \u00B7 ").joinToString(" \u200E\u2068\u00B7\u2069\u200E ") { io.github.ronganam.dana.ui.components.isolate(it) }
