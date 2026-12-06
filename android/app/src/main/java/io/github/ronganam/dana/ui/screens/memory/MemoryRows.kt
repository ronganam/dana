package io.github.ronganam.dana.ui.screens.memory

import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyRow
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.BasicTextField
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.Close
import androidx.compose.material.icons.filled.Search
import androidx.compose.material3.*
import androidx.compose.runtime.Composable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.SolidColor
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.ImeAction
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.dp
import io.github.ronganam.dana.data.models.Memory
import io.github.ronganam.dana.ui.components.circuit.GroupRow
import io.github.ronganam.dana.ui.components.circuit.groupItemShape
import io.github.ronganam.dana.ui.components.content
import io.github.ronganam.dana.ui.theme.circuitColors

/** A memory's line under its topic: its kind, then what it says ("Work · Standup at 9:30"). */
internal fun memoryLine(memory: Memory): String =
    listOf(categoryLabel(memory.category), memoryValueDisplay(memory.value).trim()).filter { it.isNotBlank() }.joinToString(" · ")

/**
 * One memory as a joined row of its letter's tonal group: the topic, then its
 * kind and two lines of what it says. Selected (unfolded, open beside) it is
 * lifted onto the higher surface.
 */
@Composable
internal fun MemoryRow(
    memory: Memory,
    index: Int,
    count: Int,
    gutter: Dp,
    selected: Boolean,
    onClick: () -> Unit
) {
    Box(
        Modifier.padding(horizontal = gutter).padding(bottom = if (index < count - 1) 2.dp else 0.dp).fillMaxWidth()
            .clip(groupItemShape(index, count))
            .background(if (selected) MaterialTheme.colorScheme.secondaryContainer else MaterialTheme.colorScheme.surfaceContainerLow)
    ) {
        GroupRow(
            memoryTitle(memory.key),
            subtitle = memoryLine(memory),
            subtitleLines = 1,
            leading = {
                // The kind's colour as a 40dp tonal circle with its initial (the rows' lead elsewhere), not a dot.
                val tint = memoryCategoryColor(memory.category)
                Box(Modifier.size(40.dp).clip(CircleShape).background(io.github.ronganam.dana.ui.theme.hues.tint(tint)), contentAlignment = Alignment.Center) {
                    Text(categoryLabel(memory.category).take(1), style = MaterialTheme.typography.titleMedium, color = tint)
                }
            },
            onClick = onClick
        )
    }
}

/** The search as a tonal pill (a search icon, the field, a clear button while it has words). */
@Composable
internal fun MemorySearchField(
    value: String,
    onChange: (String) -> Unit,
    modifier: Modifier = Modifier
) {
    val c = circuitColors
    BasicTextField(
        value = value,
        onValueChange = onChange,
        singleLine = true,
        textStyle = MaterialTheme.typography.bodyLarge.content().copy(color = c.ink),
        cursorBrush = SolidColor(c.accent),
        keyboardOptions = KeyboardOptions(imeAction = ImeAction.Search),
        modifier = modifier.fillMaxWidth(),
        decorationBox = { inner ->
            Row(
                Modifier.fillMaxWidth().heightIn(min = 52.dp).clip(RoundedCornerShape(26.dp))
                    .background(MaterialTheme.colorScheme.surfaceContainerHigh).padding(start = 16.dp, end = 4.dp),
                verticalAlignment = Alignment.CenterVertically
            ) {
                Icon(Icons.Filled.Search, contentDescription = null, tint = c.inkSoft)
                Spacer(Modifier.width(12.dp))
                Box(Modifier.weight(1f)) {
                    if (value.isEmpty()) Text("Search your memory", style = MaterialTheme.typography.bodyLarge, color = c.mute)
                    inner()
                }
                if (value.isNotEmpty()) IconButton(onClick = { onChange("") }, modifier = Modifier.size(48.dp)) {
                    Icon(Icons.Filled.Close, contentDescription = "Clear search", tint = c.inkSoft)
                }
            }
        }
    )
}

/** Compact/medium header: the search pill and the kinds as one connected group. */
@Composable
internal fun MemoryFilterHeader(
    searchQuery: String,
    onSearchChange: (String) -> Unit,
    categories: List<String>,
    categoryCounts: Map<String, Int>,
    total: Int,
    categoryFilter: String,
    onSelectCategory: (String) -> Unit,
    showChips: Boolean,
    gutter: Dp = 16.dp
) {
    Column(modifier = Modifier.fillMaxWidth().padding(top = 4.dp)) {
        MemorySearchField(searchQuery, onSearchChange, Modifier.padding(horizontal = gutter))
        if (showChips && categories.size > 1) {
            // The kinds as one connected group (the Inbox's views), counts as plain numbers.
            val all = listOf("") + categories
            io.github.ronganam.dana.ui.components.circuit.SegmentedTabs(
                segments = all.map { cat ->
                    if (cat.isEmpty()) io.github.ronganam.dana.ui.components.circuit.Segment("All", total)
                    else io.github.ronganam.dana.ui.components.circuit.Segment(categoryLabel(cat), categoryCounts[cat] ?: 0)
                },
                selected = all.indexOfFirst { it.equals(categoryFilter, ignoreCase = true) }.coerceAtLeast(0),
                onPick = { onSelectCategory(all[it]) },
                modifier = Modifier.padding(horizontal = gutter, vertical = 8.dp)
            )
        } else {
            Spacer(Modifier.height(8.dp))
        }
    }
}

/** Expanded layout's left pane: the kinds, as a single-choice list. */
@Composable
internal fun MemoryCategoryPane(
    categories: List<String>,
    categoryCounts: Map<String, Int>,
    total: Int,
    categoryFilter: String,
    onSelectCategory: (String) -> Unit
) {
    Column(
        modifier = Modifier
            .fillMaxSize()
            .verticalScroll(rememberScrollState())
            .padding(horizontal = 8.dp, vertical = 12.dp),
        verticalArrangement = Arrangement.spacedBy(2.dp)
    ) {
        Text(
            "Kinds", style = MaterialTheme.typography.titleMedium, color = circuitColors.ink,
            modifier = Modifier.padding(horizontal = 12.dp, vertical = 8.dp)
        )
        CategoryRow("All", total, null, categoryFilter.isEmpty()) { onSelectCategory("") }
        categories.forEach { cat ->
            CategoryRow(
                label = categoryLabel(cat),
                count = categoryCounts[cat] ?: 0,
                color = memoryCategoryColor(cat),
                selected = categoryFilter.equals(cat, ignoreCase = true)
            ) { onSelectCategory(if (categoryFilter.equals(cat, ignoreCase = true)) "" else cat) }
        }
    }
}

@Composable
private fun CategoryRow(label: String, count: Int, color: Color?, selected: Boolean, onClick: () -> Unit) {
    Row(
        modifier = Modifier
            .fillMaxWidth()
            .heightIn(min = 48.dp)
            .clip(RoundedCornerShape(24.dp))
            .background(if (selected) MaterialTheme.colorScheme.secondaryContainer else Color.Transparent)
            .clickable(onClick = onClick)
            .padding(horizontal = 16.dp),
        verticalAlignment = Alignment.CenterVertically
    ) {
        if (color != null) {
            Box(Modifier.size(8.dp).clip(CircleShape).background(color))
            Spacer(Modifier.width(12.dp))
        }
        Text(
            text = label,
            style = MaterialTheme.typography.bodyLarge,
            fontWeight = if (selected) FontWeight.SemiBold else FontWeight.Normal,
            color = if (selected) MaterialTheme.colorScheme.onSecondaryContainer else MaterialTheme.colorScheme.onSurfaceVariant,
            maxLines = 1,
            overflow = TextOverflow.Ellipsis,
            modifier = Modifier.weight(1f)
        )
        Text(count.toString(), style = MaterialTheme.typography.bodyMedium, color = circuitColors.inkSoft)
    }
}
