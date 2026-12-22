package io.github.ronganam.dana.ui.shell

import androidx.compose.foundation.background
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.itemsIndexed
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.filled.KeyboardArrowRight
import androidx.compose.material.icons.outlined.AutoAwesome
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.dp
import io.github.ronganam.dana.data.models.SearchResult
import io.github.ronganam.dana.ui.components.circuit.GroupRow
import io.github.ronganam.dana.ui.components.circuit.SectionHeader
import io.github.ronganam.dana.ui.components.circuit.groupItemShape
import io.github.ronganam.dana.ui.components.quoted
import io.github.ronganam.dana.ui.screens.common.isolatedParts
import io.github.ronganam.dana.ui.theme.circuitColors
import io.github.ronganam.dana.ui.viewmodels.SearchController

/** What the search shows above its results, in words (one plain line; null: nothing to say). */
enum class SearchPhase { LOOKING, FAILED, NOTHING, FOUND }

/** The search's phase for [query] given its [state]. */
fun searchPhase(query: String, state: SearchController.State): SearchPhase {
    val current = state.query == query.trim()
    return when {
        !current || (state.searching && state.results.isEmpty()) -> SearchPhase.LOOKING
        state.failed -> SearchPhase.FAILED
        state.results.isEmpty() -> SearchPhase.NOTHING
        else -> SearchPhase.FOUND
    }
}

/**
 * What Library's search field finds (`GET /api/search`): sections of joined
 * tonal rows by kind (dates in words), and at the end one row that asks Dana
 * instead. While it looks: one muted line with a small spinner. Failed: one
 * plain sentence with Try again. Nothing found: one sentence, and the "Ask
 * Dana: ‘…’" row is the one action.
 */
@Composable
fun SearchPane(
    query: String,
    state: SearchController.State,
    wide: Boolean,
    onResult: (SearchResult) -> Unit,
    onAsk: () -> Unit,
    onRetry: () -> Unit = {}
) {
    val c = circuitColors
    val gutter = if (wide) 24.dp else 16.dp
    val phase = searchPhase(query, state)
    val groups = if (phase == SearchPhase.FOUND || state.query == query.trim()) SearchController.grouped(state.results) else emptyList()
    val today = java.time.LocalDate.now()
    LazyColumn(Modifier.fillMaxSize(), contentPadding = PaddingValues(top = 8.dp, bottom = 24.dp)) {
        item(key = "head") {
            Row(Modifier.padding(horizontal = gutter).padding(start = 4.dp).heightIn(min = 32.dp), verticalAlignment = Alignment.CenterVertically) {
                if (phase == SearchPhase.LOOKING) {
                    CircularProgressIndicator(Modifier.size(16.dp), strokeWidth = 2.dp, color = c.accent)
                    Spacer(Modifier.width(10.dp))
                }
                Text(
                    when (phase) {
                        SearchPhase.LOOKING -> "Looking through your things…"
                        SearchPhase.FAILED -> "Search didn't answer. Check the connection."
                        SearchPhase.NOTHING -> "Nothing of yours matches ${quoted(query.trim())}."
                        SearchPhase.FOUND -> state.results.size.let { n -> "$n ${if (n == 1) "match" else "matches"} in your things" }
                    },
                    style = MaterialTheme.typography.bodyMedium,
                    color = c.inkSoft,
                    modifier = Modifier.weight(1f, fill = false)
                )
                if (phase == SearchPhase.FAILED) TextButton(onClick = onRetry, modifier = Modifier.heightIn(min = 48.dp)) { Text("Try again", color = c.accent) }
            }
        }
        // Each kind a section of joined tonal rows (the row is the target; title and line share the title's edge).
        groups.forEach { (kind, results) ->
            item(key = "k_$kind") {
                SectionHeader(SearchController.kindLabel(kind), Modifier.padding(horizontal = gutter).padding(top = 20.dp), meta = results.size.toString())
            }
            itemsIndexed(results, key = { _, r -> "r_${r.kind}_${r.id}" }) { i, r ->
                ResultTile(i, results.size, gutter) {
                    GroupRow(
                        r.title,
                        subtitle = r.subtitle.takeIf { it.isNotBlank() }?.let { isolatedParts(SearchController.subtitleWords(it, today)) },
                        titleLines = 2,
                        onClick = { onResult(r) }
                    )
                }
            }
        }
        item(key = "ask") {
            Column(Modifier.padding(top = if (groups.isEmpty()) 12.dp else 24.dp)) {
                if (groups.isNotEmpty()) SectionHeader("Or ask Dana", Modifier.padding(horizontal = gutter))
                ResultTile(0, 1, gutter, color = if (phase == SearchPhase.FOUND) null else MaterialTheme.colorScheme.primaryContainer) {
                    GroupRow(
                        "Ask Dana: ${quoted(query.trim())}",
                        subtitle = "Dana answers it in the conversation",
                        titleColor = if (phase == SearchPhase.FOUND) c.accent else MaterialTheme.colorScheme.onPrimaryContainer,
                        titleLines = 2,
                        leading = { Icon(Icons.Outlined.AutoAwesome, contentDescription = null, tint = c.accent, modifier = Modifier.size(24.dp)) },
                        trailing = { Icon(Icons.AutoMirrored.Filled.KeyboardArrowRight, contentDescription = null, tint = c.mute) },
                        onClick = onAsk
                    )
                }
            }
        }
    }
}

/** One joined row of a section's tonal group inside the lazy list. */
@Composable
private fun ResultTile(index: Int, count: Int, gutter: Dp, color: androidx.compose.ui.graphics.Color? = null, content: @Composable () -> Unit) {
    Box(
        Modifier.padding(horizontal = gutter).padding(bottom = if (index < count - 1) 2.dp else 0.dp).fillMaxWidth()
            .clip(groupItemShape(index, count)).background(color ?: MaterialTheme.colorScheme.surfaceContainerLow)
    ) { content() }
}
