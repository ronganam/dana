package io.github.ronganam.dana.ui.screens.addons

import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.BasicTextField
import androidx.compose.foundation.text.KeyboardActions
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.Check
import androidx.compose.material.icons.filled.Close
import androidx.compose.material.icons.filled.Search
import androidx.compose.material.icons.filled.SwapVert
import androidx.compose.material.icons.outlined.CalendarToday
import androidx.compose.material.icons.outlined.Schedule
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.focus.FocusRequester
import androidx.compose.ui.focus.focusRequester
import androidx.compose.ui.graphics.SolidColor
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.semantics.clearAndSetSemantics
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.role
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.ImeAction
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.text.style.TextDirection
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import io.github.ronganam.dana.data.models.ScreenFilters
import io.github.ronganam.dana.data.models.ScreenInput
import io.github.ronganam.dana.data.screens.ScreenForms
import io.github.ronganam.dana.ui.components.content
import io.github.ronganam.dana.ui.theme.circuitColors
import java.time.LocalDate
import java.time.format.DateTimeFormatter
import java.util.Locale

/** A choice of at most this many options is a segmented row; more is a field that opens a picker. */
private const val SEGMENTS = 4

/**
 * An add-on screen's filters (server `docs/screens.md`, "Filters"), under its
 * header: each change applies at once ([onApply] with every value), no submit.
 * A choice of many is a field (label over value) that opens a searchable
 * sheet; the [ScreenFilters.swap] pair sits in one card with ⇅ beside it. A
 * choice of up to four is a segmented row; dates and times are tonal buttons
 * ("Today", "17:45") in one wrapping row with the toggles.
 */
@OptIn(ExperimentalLayoutApi::class)
@Composable
internal fun ScreenFilterBar(filters: ScreenFilters, enabled: Boolean, onApply: (Map<String, String>) -> Unit) {
    val inputs = filters.inputs.filter { it.name.isNotBlank() }
    // The values as the server drew them, changed here at once (the field shows the pick while the
    // screen loads; a second change before it comes back builds on the first, not on the old screen).
    var values by remember(inputs) { mutableStateOf(ScreenForms.initialValues(inputs)) }
    fun apply(next: Map<String, String>) {
        if (next == values) return
        values = next
        onApply(next)
    }
    fun set(name: String, value: String) = apply(values + (name to value))
    val fields = inputs.filter { it.type == "choice" && it.options.size > SEGMENTS }
    val segmented = inputs.filter { it.type == "choice" && it.options.size in 1..SEGMENTS }
    val pills = inputs.filter { it.type in setOf("date", "time", "toggle") }
    val texts = inputs.filter { it.type in setOf("text", "number") }
    val swap = filters.swap.takeIf { s -> s.size == 2 && s.all { n -> fields.any { it.name == n } } }

    Column(Modifier.fillMaxWidth().padding(horizontal = 16.dp).padding(bottom = 8.dp), verticalArrangement = Arrangement.spacedBy(10.dp)) {
        if (swap != null) {
            val (a, b) = swap.map { n -> fields.first { it.name == n } }
            Row(
                Modifier.fillMaxWidth().clip(RoundedCornerShape(24.dp)).background(MaterialTheme.colorScheme.surfaceContainer),
                verticalAlignment = Alignment.CenterVertically
            ) {
                Column(Modifier.weight(1f)) {
                    ChoiceField(a, values[a.name].orEmpty(), enabled) { set(a.name, it) }
                    HorizontalDivider(Modifier.padding(start = 16.dp), color = MaterialTheme.colorScheme.outlineVariant.copy(alpha = 0.5f))
                    ChoiceField(b, values[b.name].orEmpty(), enabled) { set(b.name, it) }
                }
                FilledTonalIconButton(
                    onClick = { apply(ScreenForms.swapped(values, swap)) }, enabled = enabled,
                    modifier = Modifier.padding(end = 8.dp).size(48.dp)
                ) { Icon(Icons.Filled.SwapVert, contentDescription = "Swap ${a.label} and ${b.label}") }
            }
        }
        fields.filter { swap == null || it.name !in swap }.forEach { f ->
            Box(Modifier.fillMaxWidth().clip(RoundedCornerShape(24.dp)).background(MaterialTheme.colorScheme.surfaceContainer)) {
                ChoiceField(f, values[f.name].orEmpty(), enabled) { set(f.name, it) }
            }
        }
        segmented.forEach { s ->
            val value = values[s.name].orEmpty()
            SingleChoiceSegmentedButtonRow(Modifier.fillMaxWidth()) {
                s.options.forEachIndexed { i, o ->
                    SegmentedButton(
                        selected = o.value == value,
                        onClick = { set(s.name, o.value) },
                        enabled = enabled,
                        shape = SegmentedButtonDefaults.itemShape(i, s.options.size),
                        label = { Text(o.label, maxLines = 1, overflow = TextOverflow.Ellipsis, style = MaterialTheme.typography.labelLarge.content()) }
                    )
                }
            }
        }
        if (pills.isNotEmpty()) FlowRow(horizontalArrangement = Arrangement.spacedBy(8.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
            pills.forEach { p -> FilterPill(p, values[p.name].orEmpty(), enabled) { set(p.name, it) } }
        }
        texts.forEach { t -> FilterText(t, values[t.name].orEmpty(), enabled) { set(t.name, it) } }
    }
}

/** A choice of many as a field: its label small, the picked option's label large; tap opens the picker sheet. */
@Composable
private fun ChoiceField(input: ScreenInput, value: String, enabled: Boolean, onPick: (String) -> Unit) {
    val c = circuitColors
    var picking by remember { mutableStateOf(false) }
    val shown = input.options.firstOrNull { it.value == value }?.label ?: value
    Column(
        Modifier.fillMaxWidth().heightIn(min = 56.dp).clickable(enabled = enabled, onClickLabel = "Change ${input.label}") { picking = true }
            .padding(horizontal = 16.dp, vertical = 8.dp),
        verticalArrangement = Arrangement.Center
    ) {
        Text(input.label, style = MaterialTheme.typography.labelMedium, color = c.inkSoft)
        Text(
            shown.ifBlank { input.placeholder.ifBlank { "Pick one" } },
            style = MaterialTheme.typography.titleMedium.copy(fontWeight = FontWeight.Medium, textDirection = TextDirection.Content, textAlign = TextAlign.Left),
            color = if (shown.isBlank()) c.mute else c.ink, maxLines = 1, overflow = TextOverflow.Ellipsis
        )
    }
    if (picking) ChoiceSheet(input, value, onPick = { picking = false; onPick(it) }, onDismiss = { picking = false })
}

/** A date ("Today", "Tomorrow", "Tue 9 Dec"), a time ("17:45") or a toggle as one tonal button. */
@Composable
private fun FilterPill(input: ScreenInput, value: String, enabled: Boolean, onChange: (String) -> Unit) {
    var picking by remember { mutableStateOf(false) }
    when (input.type) {
        "toggle" -> {
            val on = ScreenForms.isOn(value)
            FilterChip(
                selected = on, onClick = { onChange((!on).toString()) }, enabled = enabled,
                label = { Text(input.label, style = MaterialTheme.typography.labelLarge.content()) },
                leadingIcon = if (on) ({ Icon(Icons.Filled.Check, contentDescription = null, modifier = Modifier.size(18.dp)) }) else null,
                modifier = Modifier.heightIn(min = 40.dp)
            )
        }
        else -> {
            val (icon, text) = when (input.type) {
                "date" -> Icons.Outlined.CalendarToday to dayWords(value).ifBlank { input.label }
                else -> Icons.Outlined.Schedule to value.ifBlank { input.label }
            }
            PillButton(icon, text, "${input.label}: $text", enabled) { picking = true }
            if (picking) {
                if (input.type == "date") DateDialog(value, onPick = { picking = false; onChange(it) }, onDismiss = { picking = false })
                else TimeDialog(value, onPick = { picking = false; onChange(it) }, onDismiss = { picking = false })
            }
        }
    }
}

@Composable
private fun PillButton(icon: ImageVector, text: String, description: String, enabled: Boolean, onClick: () -> Unit) {
    FilledTonalButton(
        onClick = onClick, enabled = enabled, contentPadding = PaddingValues(start = 14.dp, end = 18.dp),
        modifier = Modifier.heightIn(min = 40.dp).semanticsLabel(description)
    ) {
        Icon(icon, contentDescription = null, modifier = Modifier.size(18.dp))
        Spacer(Modifier.width(8.dp))
        Text(text, style = MaterialTheme.typography.labelLarge.content(), maxLines = 1)
    }
}

private fun Modifier.semanticsLabel(text: String): Modifier =
    this.then(Modifier.clearAndSetSemantics { contentDescription = text; role = Role.Button })

/** "Today", "Tomorrow", "Yesterday", or "Tue 9 Dec" (blank for a date that can't be read). */
internal fun dayWords(value: String, today: LocalDate = LocalDate.now()): String {
    val d = runCatching { LocalDate.parse(value) }.getOrNull() ?: return ""
    return when (d) {
        today -> "Today"
        today.plusDays(1) -> "Tomorrow"
        today.minusDays(1) -> "Yesterday"
        else -> d.format(DateTimeFormatter.ofPattern(if (d.year == today.year) "EEE d MMM" else "EEE d MMM yyyy", Locale.ENGLISH))
    }
}

/** A text or number filter: applied when the keyboard's Done is pressed. */
@Composable
private fun FilterText(input: ScreenInput, value: String, enabled: Boolean, onDone: (String) -> Unit) {
    val c = circuitColors
    var text by remember(value) { mutableStateOf(value) }
    BasicTextField(
        value = text, onValueChange = { text = it }, singleLine = true, enabled = enabled,
        textStyle = MaterialTheme.typography.bodyLarge.copy(color = c.ink, textDirection = TextDirection.Content),
        cursorBrush = SolidColor(c.accent),
        keyboardOptions = KeyboardOptions(
            keyboardType = if (input.type == "number") KeyboardType.Decimal else KeyboardType.Text, imeAction = ImeAction.Search
        ),
        keyboardActions = KeyboardActions(onSearch = { onDone(text) }),
        decorationBox = { inner ->
            Row(
                Modifier.fillMaxWidth().heightIn(min = 48.dp).clip(RoundedCornerShape(24.dp))
                    .background(MaterialTheme.colorScheme.surfaceContainer).padding(horizontal = 16.dp),
                verticalAlignment = Alignment.CenterVertically
            ) {
                Box(Modifier.weight(1f)) {
                    if (text.isEmpty()) Text(input.placeholder.ifBlank { input.label }, style = MaterialTheme.typography.bodyLarge, color = c.mute, maxLines = 1)
                    inner()
                }
            }
        }
    )
}

/**
 * Picking one of many (stations, cities): a tall sheet with the search field
 * focused (the keyboard up), every word typed matched in the label, the hint
 * or the value; each option its label over its hint.
 */
@OptIn(ExperimentalMaterial3Api::class)
@Composable
internal fun ChoiceSheet(input: ScreenInput, value: String, onPick: (String) -> Unit, onDismiss: () -> Unit) {
    val c = circuitColors
    var query by remember { mutableStateOf("") }
    val shown = remember(query, input.options) { ScreenForms.matching(input.options, query) }
    val focus = remember { FocusRequester() }
    val many = input.options.size > 8
    ModalBottomSheet(
        onDismissRequest = onDismiss,
        sheetState = rememberModalBottomSheetState(skipPartiallyExpanded = true),
        containerColor = MaterialTheme.colorScheme.surface
    ) {
        // Tall when there are many: the sheet stays put while the list narrows as one types.
        Column(Modifier.fillMaxWidth().then(if (many) Modifier.fillMaxHeight(0.9f) else Modifier).padding(horizontal = 16.dp)) {
            Text(input.label, style = MaterialTheme.typography.titleLarge, color = c.ink, modifier = Modifier.padding(bottom = 12.dp))
            if (many) {
                BasicTextField(
                    value = query, onValueChange = { query = it }, singleLine = true,
                    textStyle = MaterialTheme.typography.bodyLarge.copy(color = c.ink, textDirection = TextDirection.Content),
                    cursorBrush = SolidColor(c.accent),
                    keyboardOptions = KeyboardOptions(imeAction = ImeAction.Done),
                    keyboardActions = KeyboardActions(onDone = { shown.singleOrNull()?.let { onPick(it.value) } }),
                    modifier = Modifier.fillMaxWidth().focusRequester(focus),
                    decorationBox = { inner ->
                        Row(
                            Modifier.fillMaxWidth().heightIn(min = 52.dp).clip(RoundedCornerShape(26.dp))
                                .background(MaterialTheme.colorScheme.surfaceContainerHigh).padding(start = 16.dp, end = 4.dp),
                            verticalAlignment = Alignment.CenterVertically
                        ) {
                            Icon(Icons.Filled.Search, contentDescription = null, tint = c.inkSoft, modifier = Modifier.size(20.dp))
                            Spacer(Modifier.width(12.dp))
                            Box(Modifier.weight(1f)) {
                                if (query.isEmpty()) Text("Search ${input.label.lowercase()}", style = MaterialTheme.typography.bodyLarge, color = c.mute)
                                inner()
                            }
                            if (query.isNotEmpty()) IconButton(onClick = { query = "" }) { Icon(Icons.Filled.Close, contentDescription = "Clear") }
                        }
                    }
                )
                LaunchedEffect(Unit) { focus.requestFocus() }
                Spacer(Modifier.height(8.dp))
            }
            LazyColumn(Modifier.fillMaxWidth().imePadding(), contentPadding = PaddingValues(bottom = 24.dp)) {
                if (shown.isEmpty()) item {
                    Text("Nothing matches “$query”.", style = MaterialTheme.typography.bodyLarge, color = c.inkSoft, modifier = Modifier.padding(vertical = 16.dp, horizontal = 4.dp))
                }
                items(shown, key = { it.value }) { o ->
                    Row(
                        Modifier.fillMaxWidth().heightIn(min = 56.dp).clip(RoundedCornerShape(16.dp)).clickable { onPick(o.value) }
                            .padding(horizontal = 12.dp, vertical = 6.dp),
                        verticalAlignment = Alignment.CenterVertically
                    ) {
                        Column(Modifier.weight(1f)) {
                            Text(
                                o.label, style = MaterialTheme.typography.bodyLarge.copy(textDirection = TextDirection.Content, textAlign = TextAlign.Left),
                                color = c.ink, maxLines = 1, overflow = TextOverflow.Ellipsis
                            )
                            if (o.hint.isNotBlank()) Text(
                                o.hint, style = MaterialTheme.typography.bodyMedium.copy(textDirection = TextDirection.Content, textAlign = TextAlign.Left),
                                color = c.inkSoft, maxLines = 1, overflow = TextOverflow.Ellipsis
                            )
                        }
                        if (o.value == value) Icon(Icons.Filled.Check, contentDescription = "Picked", tint = c.accent, modifier = Modifier.size(20.dp))
                    }
                }
            }
        }
    }
}
