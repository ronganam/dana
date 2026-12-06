package io.github.ronganam.dana.ui.screens.calls

import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.*
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.outlined.AutoAwesome
import androidx.compose.material.icons.outlined.Event
import androidx.compose.material.icons.outlined.Lock
import androidx.compose.material.icons.outlined.NotificationsNone
import androidx.compose.material3.FilledTonalButton
import androidx.compose.material3.LinearProgressIndicator
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.text.style.TextDirection
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import io.github.ronganam.dana.data.models.CallSuggestion
import io.github.ronganam.dana.ui.components.ContentTitle
import io.github.ronganam.dana.ui.components.MenuEntry
import io.github.ronganam.dana.ui.components.OverflowMenu
import io.github.ronganam.dana.ui.components.acceptLabel
import io.github.ronganam.dana.ui.components.circuit.SectionHeader
import io.github.ronganam.dana.ui.components.circuit.groupItemShape
import io.github.ronganam.dana.ui.components.kindLabel
import io.github.ronganam.dana.ui.components.metaLine
import io.github.ronganam.dana.ui.theme.Group

/*
 * The shared pieces of Calls (the list, the call page, the Debrief): section
 * headings, joined rows on a tonal group, the suggestion row (one primary
 * action, ⋯ for the rest) and fact rows.
 */

/** A section heading of a call page, with room above it. */
@Composable
internal fun CallSection(title: String, meta: String? = null, modifier: Modifier = Modifier) {
    SectionHeader(title, modifier.padding(top = 24.dp), meta = meta)
}

/** Row [index] of [count] joined rows: the group's corners and 2dp between rows, on [color]. */
@Composable
internal fun Modifier.joined(index: Int, count: Int, color: Color = MaterialTheme.colorScheme.surfaceContainerLow): Modifier =
    padding(top = if (index == 0) 0.dp else Group.gap).clip(groupItemShape(index, count)).background(color)

/** [items] as joined rows of one tonal group. */
@Composable
internal fun <T> JoinedRows(items: List<T>, modifier: Modifier = Modifier, row: @Composable (T) -> Unit) {
    Column(modifier.fillMaxWidth()) {
        items.forEachIndexed { i, item -> Box(Modifier.fillMaxWidth().joined(i, items.size)) { row(item) } }
    }
}

/** A suggestion's supporting line in words: its kind, then when, where, due (no emoji glyphs). */
internal fun CallSuggestion.wordsLine(): String =
    (listOf(kindLabel()) + metaLine().map { it.removePrefix("📅 ").removePrefix("📍 ") }).joinToString(" · ")

/**
 * One suggestion as a joined row: its title in its own direction, what it is
 * in words, the call's words as evidence; one primary action (create / add to
 * calendar / got it) and ⋯ for edit, ask and dismiss. A resolved one says so.
 */
@Composable
internal fun CallSuggestionRow(
    s: CallSuggestion,
    busy: Boolean,
    onAccept: () -> Unit,
    onAsk: () -> Unit,
    onDismiss: () -> Unit,
    onEdit: (() -> Unit)? = null,
    onOpen: (() -> Unit)? = null
) {
    val alert = s.kind == "alert"
    val resolved = s.status != "pending"
    Column(
        Modifier.fillMaxWidth()
            .then(if (onOpen != null) Modifier.clickable(onClick = onOpen) else Modifier)
            .padding(start = 16.dp, end = 4.dp, top = 12.dp, bottom = 10.dp)
    ) {
        // One row: what it would do (title + its words) · the verb (tonal) and ⋯ at the end; the quote under it.
        Row(verticalAlignment = Alignment.CenterVertically) {
            io.github.ronganam.dana.ui.screens.now.IconCircle(
                when (s.kind) {
                    "event" -> Icons.Outlined.Event
                    "alert" -> Icons.Outlined.Lock
                    "task" -> Icons.Outlined.NotificationsNone
                    else -> Icons.Outlined.AutoAwesome
                },
                when {
                    resolved -> MaterialTheme.colorScheme.onSurfaceVariant
                    alert -> MaterialTheme.colorScheme.error
                    else -> io.github.ronganam.dana.ui.theme.circuitColors.warm
                }
            )
            Spacer(Modifier.width(12.dp))
            ContentTitle(
                s.title, Modifier.weight(1f).padding(end = 8.dp),
                supporting = s.wordsLine(), titleLines = 2, supportingLines = 1,
                titleColor = if (resolved) MaterialTheme.colorScheme.onSurfaceVariant else MaterialTheme.colorScheme.onSurface,
                supportingColor = if (alert) MaterialTheme.colorScheme.error else MaterialTheme.colorScheme.onSurfaceVariant
            )
            if (resolved) Text(
                if (s.status == "accepted") "Created" else "Dismissed",
                style = MaterialTheme.typography.bodyMedium, color = MaterialTheme.colorScheme.onSurfaceVariant,
                modifier = Modifier.padding(end = 12.dp)
            ) else if (!busy) {
                FilledTonalButton(onClick = if (alert) onDismiss else onAccept) {
                    Text(if (alert) "Got it" else s.acceptLabel("Create"), maxLines = 1)
                }
                OverflowMenu(buildList {
                    if (!alert && onEdit != null && !s.isAddonKind) add(MenuEntry("Edit", onEdit))
                    add(MenuEntry(if (alert) "What should I do?" else "Ask Dana", onAsk))
                    if (!alert) add(MenuEntry("Dismiss", onDismiss))
                }, label = "More for this suggestion")
            }
        }
        s.evidence?.takeIf { it.isNotBlank() }?.let { quote ->
            Text(
                "“$quote”",
                style = MaterialTheme.typography.bodyMedium.copy(textDirection = TextDirection.Content),
                color = MaterialTheme.colorScheme.onSurfaceVariant,
                maxLines = 3, overflow = TextOverflow.Ellipsis,
                modifier = Modifier.fillMaxWidth().padding(start = 52.dp, top = 6.dp, end = 12.dp)
            )
        }
        if (!resolved && busy) LinearProgressIndicator(Modifier.fillMaxWidth().padding(start = 52.dp, top = 12.dp, bottom = 6.dp, end = 12.dp))
    }
}

/** A fact: its label over its value, on a joined row. */
@Composable
internal fun FactRow(label: String, value: String) {
    Column(Modifier.fillMaxWidth().heightIn(min = 56.dp).padding(horizontal = 16.dp, vertical = 10.dp)) {
        Text(label, style = MaterialTheme.typography.bodyMedium, color = MaterialTheme.colorScheme.onSurfaceVariant)
        Text(value, style = MaterialTheme.typography.bodyLarge.copy(textDirection = TextDirection.Content), color = MaterialTheme.colorScheme.onSurface)
    }
}

/** A line of text (a key fact, a follow-up) on a joined row, in its own direction. */
@Composable
internal fun LineRow(text: String) {
    Text(
        text,
        style = MaterialTheme.typography.bodyLarge.copy(textDirection = TextDirection.Content),
        color = MaterialTheme.colorScheme.onSurface,
        modifier = Modifier.fillMaxWidth().heightIn(min = 48.dp).padding(horizontal = 16.dp, vertical = 12.dp)
    )
}
