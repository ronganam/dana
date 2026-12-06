package io.github.ronganam.dana.ui.screens.calls

import androidx.compose.foundation.ExperimentalFoundationApi
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.Close
import androidx.compose.material.icons.filled.Search
import androidx.compose.material3.*
import androidx.compose.runtime.Composable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.draw.drawBehind
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.Size
import androidx.compose.ui.text.font.FontStyle
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.rememberScrollState
import io.github.ronganam.dana.data.models.CallLabel
import io.github.ronganam.dana.data.models.PhoneCall
import io.github.ronganam.dana.ui.components.ContentTitle
import io.github.ronganam.dana.ui.components.circuit.SectionHeader
import io.github.ronganam.dana.ui.theme.circuitColors
import io.github.ronganam.dana.ui.theme.hues
import io.github.ronganam.dana.ui.theme.tabular
import androidx.compose.foundation.lazy.itemsIndexed
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.selected
import androidx.compose.ui.semantics.semantics

/**
 * The list pane: search, the label filter, then day sections (sticky headings)
 * of joined rows on tonal groups.
 */
@OptIn(ExperimentalFoundationApi::class)
@Composable
internal fun CallListPane(
    days: List<CallDay>,
    selectedId: String?,
    playingId: String?,
    query: String,
    onQueryChange: (String) -> Unit,
    isLoading: Boolean,
    hasAnyCalls: Boolean,
    onSelect: (PhoneCall) -> Unit,
    onUpload: () -> Unit,
    modifier: Modifier = Modifier,
    labels: List<CallLabel> = emptyList(),
    labelFilter: String? = null,
    onLabelFilter: (String?) -> Unit = {},
    hiddenQuick: Int = 0,
    showQuick: Boolean = false,
    onToggleQuick: () -> Unit = {}
) {
    Column(modifier = modifier.fillMaxSize()) {
        CallSearchField(query, onQueryChange)
        if (labels.isNotEmpty() || hiddenQuick > 0 || showQuick) {
            Row(
                Modifier.fillMaxWidth().horizontalScroll(rememberScrollState()).padding(horizontal = 16.dp),
                horizontalArrangement = Arrangement.spacedBy(8.dp)
            ) {
                FilterChip(selected = labelFilter == null, onClick = { onLabelFilter(null) }, label = { Text("All") })
                labels.forEach { l ->
                    FilterChip(selected = labelFilter == l.id, onClick = { onLabelFilter(if (labelFilter == l.id) null else l.id) },
                        label = { Text("${l.emoji} ${l.name}") })
                }
                if (hiddenQuick > 0 || showQuick) {
                    FilterChip(selected = showQuick, onClick = onToggleQuick,
                        label = { Text(if (showQuick) "Quick calls shown" else "$hiddenQuick quick ${if (hiddenQuick == 1) "call" else "calls"}") })
                }
            }
        }

        when {
            isLoading && !hasAnyCalls -> Box(Modifier.fillMaxSize(), contentAlignment = Alignment.Center) {
                Text("Loading calls…", style = MaterialTheme.typography.bodyLarge, color = MaterialTheme.colorScheme.onSurfaceVariant)
            }
            days.isEmpty() -> CallsEmpty(searching = query.isNotBlank(), query = query, onUpload = onUpload)
            else -> LazyColumn(
                modifier = Modifier.fillMaxSize(),
                contentPadding = PaddingValues(bottom = 96.dp)
            ) {
                days.forEach { day ->
                    stickyHeader(key = "day_${day.label}") {
                        SectionHeader(
                            day.label,
                            Modifier.background(MaterialTheme.colorScheme.background).padding(start = 16.dp, end = 16.dp, top = 16.dp),
                            meta = "${day.calls.size}"
                        )
                    }
                    itemsIndexed(day.calls, key = { _, c -> c.id }) { i, call ->
                        val picked = call.id == selectedId
                        Box(
                            Modifier.padding(horizontal = 16.dp)
                                .joined(i, day.calls.size, if (picked) hues.tint(MaterialTheme.colorScheme.primary) else MaterialTheme.colorScheme.surfaceContainerLow)
                        ) {
                            CallRow(
                                call = call,
                                selected = picked,
                                playing = call.id == playingId,
                                onClick = { onSelect(call) }
                            )
                        }
                    }
                }
            }
        }
    }
}

@Composable
private fun CallSearchField(query: String, onQueryChange: (String) -> Unit) {
    TextField(
        value = query,
        onValueChange = onQueryChange,
        singleLine = true,
        placeholder = { Text("Search calls…", maxLines = 1, overflow = androidx.compose.ui.text.style.TextOverflow.Ellipsis) },
        leadingIcon = { Icon(Icons.Filled.Search, contentDescription = null) },
        trailingIcon = {
            if (query.isNotEmpty()) {
                IconButton(onClick = { onQueryChange("") }) {
                    Icon(Icons.Filled.Close, contentDescription = "Clear search")
                }
            }
        },
        shape = RoundedCornerShape(28.dp),
        // A tonal field (surface-high), no border or underline.
        colors = TextFieldDefaults.colors(
            focusedIndicatorColor = androidx.compose.ui.graphics.Color.Transparent,
            unfocusedIndicatorColor = androidx.compose.ui.graphics.Color.Transparent,
            focusedContainerColor = MaterialTheme.colorScheme.surfaceContainerHigh,
            unfocusedContainerColor = MaterialTheme.colorScheme.surfaceContainerHigh
        ),
        modifier = Modifier.fillMaxWidth().padding(horizontal = 16.dp, vertical = 8.dp)
    )
}

/** One call on its day's tonal group: the caller's initials, the name and the call's title, the time and length at the end. */
@Composable
private fun CallRow(call: PhoneCall, selected: Boolean, playing: Boolean, onClick: () -> Unit) {
    val accent = MaterialTheme.colorScheme.primary
    val muted = MaterialTheme.colorScheme.onSurfaceVariant
    Row(
        modifier = Modifier
            .fillMaxWidth()
            .heightIn(min = 64.dp)
            .clickable(onClick = onClick)
            .semantics { this.selected = selected }
            .padding(horizontal = 16.dp, vertical = 10.dp),
        verticalAlignment = Alignment.CenterVertically
    ) {
        Monogram(call.contactName)
        Spacer(Modifier.width(12.dp))
        ContentTitle(
            call.contactName, Modifier.weight(1f),
            supporting = when (call.status) {
                "processing" -> "Analysing…"
                "failed" -> "Couldn't analyse"
                else -> call.displayTitle()
            },
            supportingColor = if (call.status == "failed") MaterialTheme.colorScheme.error else muted
        )
        Spacer(Modifier.width(10.dp))
        Column(horizontalAlignment = Alignment.End) {
            Row(verticalAlignment = Alignment.CenterVertically) {
                // Suggestions waiting: a warm dot (needs you).
                if (call.pendingSuggestions > 0) {
                    Box(Modifier.size(8.dp).clip(CircleShape).background(circuitColors.warm).semantics { contentDescription = "Suggestions waiting" })
                    Spacer(Modifier.width(6.dp))
                }
                Text(call.timeLabel(), style = MaterialTheme.typography.bodyMedium.tabular(), color = if (playing) accent else muted)
            }
            if (call.durationSeconds > 0) Text(formatDuration(call.durationSeconds), style = MaterialTheme.typography.bodyMedium.tabular(), color = muted)
        }
    }
}

/** The caller's initials on their hue (the same name, the same hue everywhere: People, the caller card). */
@Composable
internal fun Monogram(name: String, size: androidx.compose.ui.unit.Dp = 40.dp) {
    io.github.ronganam.dana.ui.components.HueInitials(name, size = size)
}

/** Nothing to show: one line and a muted one. */
@Composable
internal fun CallsEmpty(searching: Boolean, query: String, onUpload: () -> Unit) {
    Column(
        modifier = Modifier.fillMaxSize().padding(horizontal = 24.dp, vertical = 40.dp),
        verticalArrangement = Arrangement.Center
    ) {
        Text(
            text = if (searching) "No call mentions “${query.trim()}”" else "Nothing recorded yet",
            style = MaterialTheme.typography.titleLarge,
            color = MaterialTheme.colorScheme.onSurface
        )
        Spacer(Modifier.height(8.dp))
        Text(
            text = if (searching) "Try a name, a topic, or a word from the transcript."
            else "Recorded calls are transcribed, summarised and filed here.",
            style = MaterialTheme.typography.bodyMedium,
            color = MaterialTheme.colorScheme.onSurfaceVariant
        )
        if (!searching) {
            Spacer(Modifier.height(12.dp))
            FilledTonalButton(onClick = onUpload) { Text("Add a recording") }
        }
    }
}

/** Shown in the detail pane when nothing is selected. */
@Composable
internal fun PickACall(modifier: Modifier = Modifier) {
    Box(modifier.fillMaxSize().padding(32.dp), contentAlignment = Alignment.Center) {
        Text(
            text = "Pick a call",
            style = MaterialTheme.typography.titleLarge,
            color = MaterialTheme.colorScheme.onSurfaceVariant,
            textAlign = TextAlign.Center
        )
    }
}
