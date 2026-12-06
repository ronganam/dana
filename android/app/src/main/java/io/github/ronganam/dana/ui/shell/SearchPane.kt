package io.github.ronganam.dana.ui.shell

import androidx.compose.foundation.lazy.itemsIndexed
import androidx.compose.foundation.background
import androidx.compose.ui.draw.clip
import io.github.ronganam.dana.ui.components.circuit.GroupRow
import io.github.ronganam.dana.ui.components.circuit.SectionHeader
import io.github.ronganam.dana.ui.components.circuit.groupItemShape
import io.github.ronganam.dana.ui.components.quoted
import io.github.ronganam.dana.ui.screens.common.isolatedParts
import io.github.ronganam.dana.ui.theme.circuitColors
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextDirection
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import io.github.ronganam.dana.data.models.SearchResult
import io.github.ronganam.dana.ui.components.MetaLabel
import io.github.ronganam.dana.ui.components.Rule
import io.github.ronganam.dana.ui.viewmodels.SearchController

/**
 * What the ask bar's text finds (`GET /api/search`), grouped by kind, and a
 * last row that asks Dana instead. Unfolded it fills the stage; on the cover
 * screen it covers the content while the text is there.
 */
@Composable
fun SearchPane(
    query: String,
    state: SearchController.State,
    wide: Boolean,
    onResult: (SearchResult) -> Unit,
    onAsk: () -> Unit
) {
    val gutter = if (wide) 26.dp else 16.dp
    val groups = SearchController.grouped(state.results)
    val count = state.results.size
    val current = state.query == query.trim()
    val today = java.time.LocalDate.now()
    LazyColumn(Modifier.fillMaxSize(), contentPadding = PaddingValues(top = 12.dp, bottom = 24.dp)) {
        item(key = "head") {
            Column(Modifier.padding(horizontal = gutter).widthIn(max = 720.dp)) {
                Text(
                    when {
                        state.failed && current -> "Search didn't answer."
                        state.searching || !current -> "Looking…"
                        else -> "$count in your things"
                    },
                    style = MaterialTheme.typography.bodyMedium,
                    color = circuitColors.inkSoft
                )
                if (!state.searching && current && !state.failed && count == 0) Text(
                    "Nothing of yours matches.",
                    style = MaterialTheme.typography.bodyMedium,
                    color = MaterialTheme.colorScheme.onSurfaceVariant,
                    modifier = Modifier.padding(top = 8.dp)
                )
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
            Column(Modifier.padding(horizontal = gutter).padding(top = 20.dp)) {
                SectionHeader("Or ask Dana")
                ResultTile(0, 1, 0.dp) {
                    GroupRow(
                        "Ask Dana: ${quoted(query.trim())}",
                        titleColor = MaterialTheme.colorScheme.primary,
                        titleLines = 2,
                        onClick = onAsk
                    )
                }
            }
        }
    }
}

/** One joined row of a section's tonal group inside the lazy list. */
@Composable
private fun ResultTile(index: Int, count: Int, gutter: androidx.compose.ui.unit.Dp, content: @Composable () -> Unit) {
    Box(
        Modifier.padding(horizontal = gutter).padding(bottom = if (index < count - 1) 2.dp else 0.dp).fillMaxWidth()
            .clip(groupItemShape(index, count)).background(MaterialTheme.colorScheme.surfaceContainerLow)
    ) { content() }
}
