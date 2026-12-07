package io.github.ronganam.dana.ui.screens.addons

import androidx.activity.compose.BackHandler
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.BasicTextField
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.filled.KeyboardArrowRight
import androidx.compose.material.icons.filled.Check
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.SolidColor
import androidx.compose.ui.res.painterResource
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.text.style.TextDirection
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import io.github.ronganam.dana.data.models.AddonScreen
import io.github.ronganam.dana.data.models.ScreenAction
import io.github.ronganam.dana.data.models.ScreenInput
import io.github.ronganam.dana.data.models.ScreenRef
import io.github.ronganam.dana.data.models.ScreenRow
import io.github.ronganam.dana.data.models.ScreenSection
import io.github.ronganam.dana.data.screens.ScreenForms
import io.github.ronganam.dana.push.LiveActivities
import io.github.ronganam.dana.ui.components.HueInitials
import io.github.ronganam.dana.ui.components.MenuEntry
import io.github.ronganam.dana.ui.components.OverflowMenu
import io.github.ronganam.dana.ui.components.arrive
import io.github.ronganam.dana.ui.components.circuit.GroupedSection
import io.github.ronganam.dana.ui.components.circuit.PageHeader
import io.github.ronganam.dana.ui.components.circuit.SectionHeader
import io.github.ronganam.dana.ui.components.content
import io.github.ronganam.dana.ui.screens.common.QuietEmptyState
import io.github.ronganam.dana.ui.screens.now.NowRowLayout
import io.github.ronganam.dana.ui.theme.circuitColors
import io.github.ronganam.dana.ui.theme.hues
import io.github.ronganam.dana.ui.viewmodels.AddonScreensController
import kotlinx.coroutines.delay
import kotlinx.coroutines.isActive

/**
 * An add-on's screen, drawn from its description (server `docs/screens.md`):
 * the page header (the back arrow when there is somewhere to go back to) with
 * the title and its one line, the one filled button, then each section — its
 * title, a paragraph, one tonal group of rows (leading icon or initials,
 * title, one line, ONE trailing thing: a value, a state word, or a tonal
 * button; ⋯ for the rest), or a small form. No add-on code runs here; what
 * the add-on sends is all that is drawn. [onBack]: leaving the first screen
 * (null unfolded, where it sits beside More's list).
 */
@Composable
fun AddonScreenView(controller: AddonScreensController, onBack: (() -> Unit)?) {
    val stack by controller.stack.collectAsState()
    // No early return in a composable: nothing open draws nothing.
    stack.lastOrNull()?.let { AddonScreenPage(controller, it, stack.size > 1, onBack) }
}

@Composable
private fun AddonScreenPage(controller: AddonScreensController, state: io.github.ronganam.dana.ui.viewmodels.AddonScreenState, canPop: Boolean, onBack: (() -> Unit)?) {
    val confirm by controller.confirm.collectAsState()
    val busy by controller.busy.collectAsState()
    val done by controller.done.collectAsState()
    val back: (() -> Unit)? = if (canPop) ({ controller.back() }) else onBack
    if (canPop) BackHandler { controller.back() }
    val screen = state.screen
    // Its own refresh while it is on screen (a train's delay, a timer).
    val refresh = screen?.refresh ?: 0
    LaunchedEffect(state.ref, refresh) {
        if (refresh <= 0) return@LaunchedEffect
        while (isActive) {
            delay(refresh * 1000L)
            controller.reload()
        }
    }
    Column(Modifier.fillMaxSize()) {
        PageHeader(screen?.title ?: "", onBack = back, supporting = screen?.subtitle?.takeIf { it.isNotBlank() })
        when {
            screen != null -> ScreenBody(screen, state.ref, busy, done, onPress = { action, inputs, values ->
                controller.press(screen.addon, action, inputs, values)
            }, onOpen = { controller.push(it) })
            state.error != null -> QuietEmptyState(state.error, "", actionLabel = "Try again", onAction = { controller.reload() })
            else -> Text(
                "Opening…", style = MaterialTheme.typography.bodyMedium, color = circuitColors.inkSoft,
                modifier = Modifier.padding(horizontal = 16.dp, vertical = 12.dp)
            )
        }
    }
    confirm?.let { q ->
        AlertDialog(
            onDismissRequest = { controller.answer(false) },
            text = { Text(q.question, style = MaterialTheme.typography.bodyLarge.content()) },
            confirmButton = {
                Button(
                    onClick = { controller.answer(true) },
                    colors = if (q.destructive) ButtonDefaults.buttonColors(containerColor = MaterialTheme.colorScheme.error,
                        contentColor = MaterialTheme.colorScheme.onError) else ButtonDefaults.buttonColors()
                ) { Text(q.action.label, style = MaterialTheme.typography.labelLarge.content()) }
            },
            dismissButton = { TextButton(onClick = { controller.answer(false) }) { Text("Cancel") } },
            containerColor = MaterialTheme.colorScheme.surface
        )
    }
}

@Composable
private fun ScreenBody(
    screen: AddonScreen,
    ref: ScreenRef,
    busy: Boolean,
    done: Int,
    onPress: (ScreenAction, List<ScreenInput>, Map<String, String>) -> Unit,
    onOpen: (ScreenRef) -> Unit
) {
    val c = circuitColors
    LazyColumn(Modifier.fillMaxSize(), contentPadding = PaddingValues(start = 16.dp, end = 16.dp, top = 4.dp, bottom = 32.dp)) {
        screen.primary?.takeIf { it.usable }?.let { p ->
            item(key = "primary") {
                Button(onClick = { onPress(p, emptyList(), emptyMap()) }, enabled = !busy, modifier = Modifier.padding(bottom = 16.dp).heightIn(min = 48.dp)) {
                    Text(p.label, style = MaterialTheme.typography.labelLarge.content(), maxLines = 1, overflow = TextOverflow.Ellipsis)
                }
            }
        }
        screen.sections.forEachIndexed { si, section ->
            item(key = "s$si") {
                Column(Modifier.fillMaxWidth().padding(bottom = 24.dp)) {
                    if (section.title.isNotBlank()) SectionHeader(section.title)
                    if (section.text.isNotBlank()) Text(
                        section.text,
                        style = MaterialTheme.typography.bodyLarge.content(),
                        color = c.inkSoft,
                        modifier = Modifier.fillMaxWidth().padding(bottom = if (section.rows.isNotEmpty() || section.form != null) 12.dp else 0.dp)
                    )
                    SectionRows(section, si, screen.addon, busy, onPress, onOpen)
                    section.form?.let { form ->
                        FormGroup(form.inputs, form.submit, key = "${ref}#$si#$done", busy = busy, onSubmit = { values ->
                            form.submit?.let { onPress(it, form.inputs, values) }
                        })
                    }
                }
            }
        }
    }
}

@Composable
private fun SectionRows(
    section: ScreenSection,
    sectionIndex: Int,
    addon: String,
    busy: Boolean,
    onPress: (ScreenAction, List<ScreenInput>, Map<String, String>) -> Unit,
    onOpen: (ScreenRef) -> Unit
) {
    val c = circuitColors
    if (section.rows.isEmpty()) {
        if (section.empty.isNotBlank()) Text(
            section.empty, style = MaterialTheme.typography.bodyMedium, color = c.inkSoft,
            modifier = Modifier.fillMaxWidth().clip(RoundedCornerShape(24.dp)).background(MaterialTheme.colorScheme.surfaceContainerLow)
                .padding(horizontal = 16.dp, vertical = 18.dp)
        )
    } else GroupedSection {
        section.rows.forEachIndexed { i, row ->
            item(key = "$sectionIndex/$i/${row.title}", modifier = Modifier.arrive("addon-$addon", sectionIndex * 50 + i)) {
                ScreenRowView(row, busy, onPress = { onPress(it, emptyList(), emptyMap()) },
                    onOpen = row.open?.takeIf { it.screen.isNotBlank() }?.let { o -> { onOpen(ScreenRef(addon, o.screen, o.params)) } })
            }
        }
    }
}

@Composable
private fun ScreenRowView(row: ScreenRow, busy: Boolean, onPress: (ScreenAction) -> Unit, onOpen: (() -> Unit)?) {
    val c = circuitColors
    val trailing = row.trailing
    val menu = row.menu.filter { it.usable }
    val hasTrailing = trailing != null || menu.isNotEmpty() || onOpen != null
    NowRowLayout(
        title = row.title,
        supporting = row.text.takeIf { it.isNotBlank() },
        leading = when {
            row.icon.isNotBlank() -> ({ ScreenIcon(row.icon) })
            row.initials.isNotBlank() -> ({ HueInitials(row.title, size = 40.dp, letters = row.initials) })
            else -> null
        },
        trailing = if (hasTrailing) ({
            Row(verticalAlignment = Alignment.CenterVertically) {
                when {
                    trailing?.action?.usable == true -> {
                        val a = trailing.action
                        FilledTonalButton(
                            onClick = { onPress(a) }, enabled = !busy,
                            colors = if (a.destructive) ButtonDefaults.filledTonalButtonColors(contentColor = MaterialTheme.colorScheme.error) else ButtonDefaults.filledTonalButtonColors()
                        ) { Text(a.label, style = MaterialTheme.typography.labelLarge.content(), maxLines = 1) }
                    }
                    trailing?.state != null -> Text(
                        trailing.state, style = MaterialTheme.typography.bodyMedium.copy(fontWeight = FontWeight.Medium),
                        color = toneColor(trailing.tone), maxLines = 1
                    )
                    trailing?.value != null -> Text(
                        trailing.value, style = MaterialTheme.typography.bodyMedium.content(), color = c.inkSoft, maxLines = 1
                    )
                    onOpen != null && menu.isEmpty() -> Icon(
                        Icons.AutoMirrored.Filled.KeyboardArrowRight, contentDescription = null, tint = c.mute, modifier = Modifier.size(20.dp)
                    )
                }
                if (menu.isNotEmpty()) OverflowMenu(menu.map { a -> MenuEntry(a.label) { onPress(a) } }, label = "More for ${row.title}")
            }
        }) else null,
        onClick = onOpen
    )
}

/** A row's lead: one of Dana's icons (the live set) on the accent's tint. */
@Composable
private fun ScreenIcon(name: String) {
    val accent = circuitColors.accent
    Box(Modifier.size(40.dp).clip(CircleShape).background(hues.tint(accent)), contentAlignment = Alignment.Center) {
        Icon(painterResource(LiveActivities.icon(name)), contentDescription = null, tint = accent, modifier = Modifier.size(22.dp))
    }
}

/** A tone's colour: good = done green, warn = warm (late), bad = the error colour, muted / neutral = the soft inks. */
@Composable
private fun toneColor(tone: String): Color {
    val c = circuitColors
    return when (tone) {
        "good" -> hues.sage
        "warn" -> c.warm
        "bad" -> MaterialTheme.colorScheme.error
        "muted" -> c.mute
        else -> c.inkSoft
    }
}

/** A form: its inputs as rows of one tonal group, the submit as a tonal button under it. */
@Composable
private fun FormGroup(inputs: List<ScreenInput>, submit: ScreenAction?, key: String, busy: Boolean, onSubmit: (Map<String, String>) -> Unit) {
    val initial = remember(key, inputs) { ScreenForms.initialValues(inputs) }
    val values = remember(key, inputs) { mutableStateMapOf<String, String>().apply { putAll(initial) } }
    GroupedSection {
        inputs.forEach { input ->
            item(key = input.name) { InputRow(input, values[input.name].orEmpty()) { values[input.name] = it } }
        }
    }
    if (submit != null && submit.usable) Row(Modifier.fillMaxWidth().padding(top = 12.dp), horizontalArrangement = Arrangement.End) {
        FilledTonalButton(onClick = { onSubmit(values.toMap()) }, enabled = !busy, modifier = Modifier.heightIn(min = 48.dp)) {
            Text(submit.label, style = MaterialTheme.typography.labelLarge.content(), maxLines = 1)
        }
    }
}

@OptIn(ExperimentalMaterial3Api::class)
@Composable
private fun InputRow(input: ScreenInput, value: String, onChange: (String) -> Unit) {
    val c = circuitColors
    var picking by remember { mutableStateOf(false) }
    when (input.type) {
        "toggle" -> NowRowLayout(
            title = input.label,
            trailing = { Switch(checked = ScreenForms.isOn(value), onCheckedChange = { onChange(it.toString()) }) },
            onClick = { onChange((!ScreenForms.isOn(value)).toString()) }
        )
        "choice", "date", "time" -> {
            val shown = when (input.type) {
                "choice" -> input.options.firstOrNull { it.value == value }?.label ?: value
                else -> value
            }
            NowRowLayout(
                title = input.label,
                supporting = shown.ifBlank { input.placeholder.ifBlank { "Pick one" } },
                supportingColor = if (shown.isBlank()) c.mute else Color.Unspecified,
                trailing = { Icon(Icons.AutoMirrored.Filled.KeyboardArrowRight, contentDescription = null, tint = c.mute, modifier = Modifier.size(20.dp)) },
                onClickLabel = "Change ${input.label}",
                onClick = { picking = true }
            )
            if (picking) when (input.type) {
                "choice" -> ChoiceDialog(input, value, onPick = { onChange(it); picking = false }, onDismiss = { picking = false })
                "date" -> DateDialog(value, onPick = { onChange(it); picking = false }, onDismiss = { picking = false })
                else -> TimeDialog(value, onPick = { onChange(it); picking = false }, onDismiss = { picking = false })
            }
        }
        else -> Column(Modifier.fillMaxWidth().padding(horizontal = 16.dp, vertical = 12.dp)) {
            Text(input.label, style = MaterialTheme.typography.bodyMedium, color = c.inkSoft)
            Spacer(Modifier.height(6.dp))
            BasicTextField(
                value = value,
                onValueChange = onChange,
                singleLine = true,
                textStyle = MaterialTheme.typography.bodyLarge.copy(color = c.ink, textDirection = TextDirection.Content),
                cursorBrush = SolidColor(c.accent),
                keyboardOptions = KeyboardOptions(keyboardType = if (input.type == "number") KeyboardType.Decimal else KeyboardType.Text),
                modifier = Modifier.fillMaxWidth(),
                decorationBox = { inner ->
                    Box(
                        Modifier.fillMaxWidth().heightIn(min = 48.dp).clip(RoundedCornerShape(16.dp))
                            .background(MaterialTheme.colorScheme.surfaceContainerHigh).padding(horizontal = 14.dp),
                        contentAlignment = Alignment.CenterStart
                    ) {
                        if (value.isEmpty() && input.placeholder.isNotBlank()) Text(input.placeholder, style = MaterialTheme.typography.bodyLarge, color = c.mute, maxLines = 1)
                        Box(Modifier.fillMaxWidth(), propagateMinConstraints = true) { inner() }
                    }
                }
            )
        }
    }
}

/** A choice's options; a search field on top when there are many (stations, cities). */
@Composable
private fun ChoiceDialog(input: ScreenInput, value: String, onPick: (String) -> Unit, onDismiss: () -> Unit) {
    val c = circuitColors
    var query by remember { mutableStateOf("") }
    val shown = remember(query, input.options) {
        val q = query.trim().lowercase()
        if (q.isEmpty()) input.options else input.options.filter { it.label.lowercase().contains(q) || it.value.lowercase().contains(q) }
    }
    AlertDialog(
        onDismissRequest = onDismiss,
        title = { Text(input.label) },
        text = {
            Column {
                if (input.options.size > 8) {
                    BasicTextField(
                        value = query, onValueChange = { query = it }, singleLine = true,
                        textStyle = MaterialTheme.typography.bodyLarge.copy(color = c.ink, textDirection = TextDirection.Content),
                        cursorBrush = SolidColor(c.accent),
                        decorationBox = { inner ->
                            Box(Modifier.fillMaxWidth().heightIn(min = 48.dp).clip(RoundedCornerShape(24.dp))
                                .background(MaterialTheme.colorScheme.surfaceContainerHigh).padding(horizontal = 16.dp), contentAlignment = Alignment.CenterStart) {
                                if (query.isEmpty()) Text("Search", style = MaterialTheme.typography.bodyLarge, color = c.mute)
                                Box(Modifier.fillMaxWidth(), propagateMinConstraints = true) { inner() }
                            }
                        }
                    )
                    Spacer(Modifier.height(8.dp))
                }
                LazyColumn(Modifier.heightIn(max = 420.dp)) {
                    items(shown, key = { it.value }) { o ->
                        Row(
                            Modifier.fillMaxWidth().heightIn(min = 48.dp).clip(RoundedCornerShape(12.dp)).clickable { onPick(o.value) }.padding(horizontal = 8.dp),
                            verticalAlignment = Alignment.CenterVertically
                        ) {
                            Text(
                                o.label, style = MaterialTheme.typography.bodyLarge.copy(textDirection = TextDirection.Content, textAlign = TextAlign.Left),
                                color = c.ink, modifier = Modifier.weight(1f), maxLines = 1, overflow = TextOverflow.Ellipsis
                            )
                            if (o.value == value) Icon(Icons.Filled.Check, contentDescription = "Picked", tint = c.accent, modifier = Modifier.size(20.dp))
                        }
                    }
                }
            }
        },
        confirmButton = { TextButton(onClick = onDismiss) { Text("Cancel") } },
        containerColor = MaterialTheme.colorScheme.surface
    )
}

@OptIn(ExperimentalMaterial3Api::class)
@Composable
private fun DateDialog(value: String, onPick: (String) -> Unit, onDismiss: () -> Unit) {
    val start = remember(value) {
        runCatching { java.time.LocalDate.parse(value) }.getOrNull()?.atStartOfDay(java.time.ZoneOffset.UTC)?.toInstant()?.toEpochMilli()
    }
    val picker = rememberDatePickerState(initialSelectedDateMillis = start ?: System.currentTimeMillis())
    DatePickerDialog(
        onDismissRequest = onDismiss,
        confirmButton = {
            TextButton(onClick = {
                picker.selectedDateMillis?.let { ms ->
                    onPick(java.time.Instant.ofEpochMilli(ms).atZone(java.time.ZoneOffset.UTC).toLocalDate().toString())
                } ?: onDismiss()
            }) { Text("OK") }
        },
        dismissButton = { TextButton(onClick = onDismiss) { Text("Cancel") } }
    ) { DatePicker(picker) }
}

@OptIn(ExperimentalMaterial3Api::class)
@Composable
private fun TimeDialog(value: String, onPick: (String) -> Unit, onDismiss: () -> Unit) {
    val now = java.time.LocalTime.now()
    val (h, m) = remember(value) {
        runCatching { java.time.LocalTime.parse(value).let { it.hour to it.minute } }.getOrNull() ?: (now.hour to now.minute)
    }
    val picker = rememberTimePickerState(initialHour = h, initialMinute = m, is24Hour = true)
    AlertDialog(
        onDismissRequest = onDismiss,
        text = { TimePicker(picker) },
        confirmButton = { TextButton(onClick = { onPick("%02d:%02d".format(picker.hour, picker.minute)) }) { Text("OK") } },
        dismissButton = { TextButton(onClick = onDismiss) { Text("Cancel") } },
        containerColor = MaterialTheme.colorScheme.surface
    )
}
