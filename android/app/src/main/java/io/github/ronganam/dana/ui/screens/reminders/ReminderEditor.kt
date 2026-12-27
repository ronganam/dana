package io.github.ronganam.dana.ui.screens.reminders

import androidx.compose.material.icons.outlined.MoreVert
import androidx.compose.material.icons.outlined.Schedule
import androidx.compose.material.icons.outlined.History
import androidx.compose.material.icons.outlined.Snooze
import androidx.compose.material.icons.automirrored.outlined.KeyboardArrowRight
import androidx.compose.material3.IconButton
import io.github.ronganam.dana.ui.components.circuit.PageHeader
import io.github.ronganam.dana.ui.components.circuit.SectionHeader
import io.github.ronganam.dana.data.network.TaskChanges
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.text.BasicTextField
import androidx.compose.foundation.text.KeyboardActions
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.outlined.Undo
import androidx.compose.material.icons.outlined.Check
import androidx.compose.material3.Button
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.FilledTonalButton
import androidx.compose.material3.Icon
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.hapticfeedback.HapticFeedbackType
import androidx.compose.ui.platform.LocalHapticFeedback
import androidx.compose.ui.text.style.TextDecoration
import io.github.ronganam.dana.ui.theme.circuitColors
import io.github.ronganam.dana.ui.theme.motionOff
import kotlinx.coroutines.launch
import androidx.compose.ui.graphics.SolidColor
import androidx.compose.ui.platform.LocalFocusManager
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.ImeAction
import androidx.compose.ui.text.input.KeyboardCapitalization
import androidx.compose.ui.text.style.TextDirection
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import io.github.ronganam.dana.data.models.Task
import io.github.ronganam.dana.ui.components.celebrate
import io.github.ronganam.dana.ui.components.celebrationHues
import io.github.ronganam.dana.data.models.TaskGroup
import androidx.compose.foundation.background
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.outlined.ArrowDropDown
import androidx.compose.material3.DropdownMenu
import androidx.compose.material3.DropdownMenuItem
import androidx.compose.material3.SegmentedButton
import androidx.compose.material3.SegmentedButtonDefaults
import androidx.compose.material3.SingleChoiceSegmentedButtonRow
import androidx.compose.ui.draw.clip
import io.github.ronganam.dana.ui.components.AddedByApp
import io.github.ronganam.dana.ui.components.MetaLabel
import io.github.ronganam.dana.ui.components.Rule
import io.github.ronganam.dana.ui.components.friendlyDateTime
import io.github.ronganam.dana.ui.components.isolate
import io.github.ronganam.dana.ui.shell.rememberNow
import io.github.ronganam.dana.ui.viewmodels.TasksController
import kotlinx.coroutines.delay
import java.time.LocalDateTime

/**
 * The reminder editor (the stage of Reminders): name and note edited in
 * place beside the circle that completes it (the List's and the Board's circle, with Undo), its moments in a
 * picker right in the page ([MomentPicker]), the list, priority, where it came from, Mark as done and Delete. Every change saves as it is made (optimistically, through the
 * offline queue); there is no Save button.
 */
@OptIn(ExperimentalLayoutApi::class)
@Composable
fun ReminderEditor(
    task: Task,
    tasks: TasksController,
    groups: List<TaskGroup>,
    onBack: (() -> Unit)?,
    onDoneChanged: (done: Boolean) -> Unit,
    onDeleted: () -> Unit,
    onOpenCall: (String) -> Unit,
    onAsk: () -> Unit,
    modifier: Modifier = Modifier
) {
    val now by rememberNow()
    val current by rememberUpdatedState(task)
    val done = !isOpen(task)
    val muted = MaterialTheme.colorScheme.onSurfaceVariant
    val focus = LocalFocusManager.current
    val completion = remember(task.id) { Completion() }
    val scope = rememberCoroutineScope()
    val haptics = LocalHapticFeedback.current
    val animate = !motionOff()
    val doneChanged by rememberUpdatedState(onDoneChanged)
    fun changeDone(d: Boolean) = doneChanged(d)

    // Name and note: saved 0.8 s after typing stops, and when the editor goes away.
    var title by remember(task.id) { mutableStateOf(task.title) }
    var note by remember(task.id) { mutableStateOf(task.description.orEmpty()) }
    val latestTitle by rememberUpdatedState(title)
    val latestNote by rememberUpdatedState(note)
    fun commitText() {
        val t = latestTitle.trim()
        val n = latestNote.trim()
        val fields = TaskChanges(
            title = t.takeIf { it.isNotEmpty() && it != current.title.trim() },
            description = n.takeIf { it != current.description.orEmpty().trim() }
        )
        if (fields.isEmpty) return
        tasks.edit(current.id, fields) { it.copy(title = if (t.isNotEmpty()) t else it.title, description = n.ifEmpty { null }) }
    }
    LaunchedEffect(task.id, title, note) {
        delay(800)
        commitText()
    }
    DisposableEffect(task.id) { onDispose { commitText() } }

    val listName = task.groupId?.let { id -> groups.firstOrNull { it.id == id }?.name } ?: task.groupName ?: "General"
    val group = momentGroupOf(task, now)
    val c = circuitColors
    Column(modifier.fillMaxSize()) {
    // One page header: the back arrow (folded), "Reminder", where it is filed; Ask Dana and Delete in ⋯.
    PageHeader(
        "Reminder",
        onBack = onBack,
        supporting = "${if (done) "Done" else group.title} · ${isolate(listName)}",
        modifier = Modifier.widthIn(max = 724.dp)
    ) {
        var menu by remember { mutableStateOf(false) }
        Box {
            IconButton(onClick = { menu = true }, modifier = Modifier.size(48.dp)) {
                Icon(Icons.Outlined.MoreVert, contentDescription = "More actions", tint = c.inkSoft)
            }
            DropdownMenu(expanded = menu, onDismissRequest = { menu = false }) {
                DropdownMenuItem(text = { Text("Ask Dana about this") }, onClick = { menu = false; onAsk() })
                DropdownMenuItem(text = { Text("Delete", color = MaterialTheme.colorScheme.error) }, onClick = { menu = false; onDeleted() })
            }
        }
    }
    Column(
        Modifier
            .weight(1f)
            .fillMaxWidth()
            .verticalScroll(rememberScrollState())
            .padding(start = 16.dp, end = 16.dp, top = 4.dp, bottom = 18.dp)
            .widthIn(max = 680.dp)
    ) {

        // The same circle as in the List and on the Board: it completes the reminder (Undo in the message), or brings it back.
        Row(Modifier.padding(top = 6.dp, start = 6.dp), verticalAlignment = Alignment.Top) {
            CompleteCircle(
                done = done,
                hue = reminderHue(task),
                late = false,
                onClick = {
                    if (!done) {
                        haptics.performHapticFeedback(HapticFeedbackType.LongPress)
                        scope.launch { completion.play(animate, fold = false) { changeDone(true) } }
                    } else changeDone(false)
                },
                progress = { completion.progress.value },
                size = 26.dp,
                modifier = Modifier.offset(x = (-10).dp, y = (-6).dp)
                    .then(if (completion.running) Modifier.celebrate(true, celebrationHues(), reach = 22.dp) else Modifier)
            )
            InlineField(
                value = title,
                onValueChange = { title = it },
                placeholder = "Name",
                style = MaterialTheme.typography.headlineSmall.copy(
                    fontFamily = MaterialTheme.typography.bodyLarge.fontFamily,
                    fontWeight = FontWeight.SemiBold,
                    fontSize = 22.sp,
                    lineHeight = 28.sp,
                    textDecoration = if (done) TextDecoration.LineThrough else null
                ),
                singleLine = false,
                imeAction = ImeAction.Done,
                onDone = { focus.clearFocus() },
                modifier = Modifier.offset(x = (-8).dp)
            )
        }
        InlineField(
            value = note,
            onValueChange = { note = it },
            placeholder = "Add a note",
            style = MaterialTheme.typography.bodyLarge.copy(color = muted),
            singleLine = false,
            imeAction = ImeAction.Default,
            modifier = Modifier.padding(top = 4.dp, start = 6.dp)
        )
        // A connected app wrote some of it: one quiet line (server docs/connector.md, "Whose words").
        AddedByApp(task.addedByApp, Modifier.padding(top = 6.dp, start = 6.dp))

        // The page's verbs: Done (the one filled button) and Snooze (tonal); Delete and Ask Dana are in ⋯.
        Row(Modifier.padding(top = 16.dp, start = 6.dp), horizontalArrangement = Arrangement.spacedBy(8.dp), verticalAlignment = Alignment.CenterVertically) {
            if (done) FilledTonalButton(onClick = { changeDone(false) }, modifier = Modifier.heightIn(min = 48.dp)) {
                Icon(Icons.AutoMirrored.Outlined.Undo, contentDescription = null, modifier = Modifier.size(18.dp))
                Spacer(Modifier.width(8.dp))
                Text("Not done")
            } else {
                Button(
                    onClick = { scope.launch { completion.play(animate, fold = false) { changeDone(true) } } },
                    colors = ButtonDefaults.buttonColors(containerColor = c.accentFilled, contentColor = c.onAccentFilled),
                    modifier = Modifier.heightIn(min = 48.dp)
                ) {
                    Icon(Icons.Outlined.Check, contentDescription = null, modifier = Modifier.size(18.dp))
                    Spacer(Modifier.width(8.dp))
                    Text("Done")
                }
                FilledTonalButton(onClick = { tasks.snooze(task.id, 60) }, modifier = Modifier.heightIn(min = 48.dp)) {
                    Icon(Icons.Outlined.Snooze, contentDescription = null, modifier = Modifier.size(18.dp))
                    Spacer(Modifier.width(8.dp))
                    Text("Snooze 1 h")
                }
            }
        }

        // When it reaches you: the moments, changed right here (every tap saves).
        val places by tasks.zoneItems.collectAsState()
        val zones by tasks.zones.collectAsState()
        val app = androidx.compose.ui.platform.LocalContext.current.applicationContext
        val train = remember { io.github.ronganam.dana.data.network.Me.cached(app)?.train == true }
        MomentPicker(task, places, zones, onTriggers = { tasks.setTriggers(task.id, it) }, modifier = Modifier.padding(top = 28.dp), train = train)

        // Which list, what happened to it: one group of rows.
        val sorted = groups.sortedBy { it.sortOrder }
        var listMenu by remember { mutableStateOf(false) }
        SectionHeader("Details", modifier = Modifier.padding(top = 24.dp))
        io.github.ronganam.dana.ui.components.circuit.GroupedSection {
            if (sorted.isNotEmpty()) item {
                Box {
                    DetailRow(
                        dot = reminderHue(task),
                        title = listName,
                        supporting = "List",
                        onClick = { listMenu = true },
                    )
                    DropdownMenu(expanded = listMenu, onDismissRequest = { listMenu = false }, containerColor = MaterialTheme.colorScheme.surfaceContainerHigh) {
                        sorted.forEach { g ->
                            DropdownMenuItem(
                                text = { Text(g.name, style = MaterialTheme.typography.bodyLarge.copy(textDirection = TextDirection.Content)) },
                                trailingIcon = if (g.id == task.groupId) ({ Icon(Icons.Outlined.Check, contentDescription = "Current list") }) else null,
                                onClick = {
                                    listMenu = false
                                    tasks.edit(task.id, TaskChanges(groupId = g.id)) {
                                        it.copy(groupId = g.id, groupName = g.name, groupEmoji = g.emoji, groupColor = g.color)
                                    }
                                }
                            )
                        }
                    }
                }
            }
            val history = listOfNotNull(snoozeWords(task), friendlyDateTime(task.createdAt)?.let { "Added $it" })
            if (history.isNotEmpty()) item {
                DetailRow(icon = Icons.Outlined.History, title = history.first(), supporting = history.drop(1).joinToString(" · ").ifEmpty { null })
            }
        }

        // Priority: three segments, one selected.
        Field("Priority") {
            val p = task.priority.lowercase()
            val options = listOf("low" to "Low", "medium" to "Normal", "high" to "Important")
            SingleChoiceSegmentedButtonRow(Modifier.fillMaxWidth()) {
                options.forEachIndexed { i, (value, label) ->
                    SegmentedButton(
                        selected = p == value || (value == "medium" && p !in setOf("low", "high")),
                        onClick = { tasks.edit(task.id, TaskChanges(priority = value)) { it.copy(priority = value) } },
                        shape = SegmentedButtonDefaults.itemShape(i, options.size),
                        colors = SegmentedButtonDefaults.colors(activeContainerColor = circuitColors.indicator, activeContentColor = circuitColors.onIndicator),
                        label = { Text(label, maxLines = 1) }
                    )
                }
            }
        }

        if (task.links.isNotEmpty()) Field("Came from") {
            task.links.forEach { link ->
                val text = when (link.refType) {
                    "call" -> listOfNotNull("Call", (link.contact ?: link.title)?.let(::isolate), friendlyDateTime(link.callTimestamp)).joinToString(" · ")
                    else -> listOfNotNull(link.refType.replaceFirstChar { it.uppercase() }, link.title?.let(::isolate)).joinToString(" · ")
                }
                Text(
                    text,
                    style = MaterialTheme.typography.bodyLarge.copy(textDirection = TextDirection.Content),
                    color = if (link.refType == "call") MaterialTheme.colorScheme.onSurface else muted,
                    modifier = Modifier.fillMaxWidth()
                        .then(if (link.refType == "call") Modifier.clickable { onOpenCall(link.refId) } else Modifier)
                        .padding(vertical = 9.dp)
                )
                Rule()
            }
        }

        Text("Saved as you change it.", style = MaterialTheme.typography.bodyMedium, color = muted, modifier = Modifier.padding(top = 12.dp, bottom = 24.dp))
    }
    }
}

/** The editor's When row from the sentence: "At 21:00 today", "Was due Mon 2 Nov" (not "Dana will not remind you. It was …"). */
internal fun whenTitle(sentence: String): String {
    val quiet = "Dana will not remind you."
    val s = if (!sentence.startsWith(quiet)) sentence.removePrefix("Dana reminds you ")
    else sentence.removePrefix(quiet).trim().let { r ->
        when {
            r.startsWith("It was ") -> r.removePrefix("It ")
            r.startsWith("It is ") -> r.removePrefix("It is ")
            else -> "No moment set"
        }
    }
    return s.removeSuffix(".").replaceFirstChar { it.uppercase() }
}

/** A row of the detail's group: a glyph (or the list's dot), the value, one supporting line; a tap changes it. */
@Composable
private fun DetailRow(
    title: String,
    supporting: String?,
    icon: androidx.compose.ui.graphics.vector.ImageVector? = null,
    dot: androidx.compose.ui.graphics.Color? = null,
    supportingColor: androidx.compose.ui.graphics.Color = circuitColors.inkSoft,
    onClick: (() -> Unit)? = null,
) {
    val c = circuitColors
    Row(
        Modifier.fillMaxWidth().then(if (onClick != null) Modifier.clickable(onClick = onClick) else Modifier)
            .heightIn(min = 64.dp).padding(horizontal = 16.dp, vertical = 10.dp),
        verticalAlignment = Alignment.CenterVertically
    ) {
        Box(Modifier.size(24.dp), contentAlignment = Alignment.Center) {
            if (dot != null) Box(Modifier.size(12.dp).clip(CircleShape).background(dot))
            else if (icon != null) Icon(icon, contentDescription = null, tint = c.inkSoft, modifier = Modifier.size(22.dp))
        }
        Spacer(Modifier.width(16.dp))
        Column(Modifier.weight(1f)) {
            Text(title, style = MaterialTheme.typography.bodyLarge.copy(textDirection = TextDirection.Content), color = c.ink)
            if (supporting != null) Text(supporting, style = MaterialTheme.typography.bodyMedium, color = supportingColor)
        }
        if (onClick != null) Icon(Icons.AutoMirrored.Outlined.KeyboardArrowRight, contentDescription = null, tint = c.mute)
    }
}

@Composable
private fun Field(label: String, content: @Composable ColumnScope.() -> Unit) {
    Column(Modifier.fillMaxWidth().padding(top = 24.dp)) {
        SectionHeader(label)
        content()
    }
}

/** A borderless text field that looks like the text it edits. */
@Composable
private fun InlineField(
    value: String,
    onValueChange: (String) -> Unit,
    placeholder: String,
    style: TextStyle,
    singleLine: Boolean,
    imeAction: ImeAction,
    modifier: Modifier = Modifier,
    onDone: () -> Unit = {}
) {
    val s = style.copy(textDirection = TextDirection.Content, color = if (style.color.alpha > 0f) style.color else MaterialTheme.colorScheme.onSurface)
    BasicTextField(
        value = value,
        onValueChange = onValueChange,
        textStyle = s,
        singleLine = singleLine,
        cursorBrush = SolidColor(MaterialTheme.colorScheme.primary),
        keyboardOptions = KeyboardOptions(capitalization = KeyboardCapitalization.Sentences, imeAction = imeAction),
        keyboardActions = KeyboardActions(onDone = { onDone() }),
        modifier = modifier.fillMaxWidth(),
        decorationBox = { inner ->
            Box {
                if (value.isEmpty()) Text(placeholder, style = s.copy(color = MaterialTheme.colorScheme.onSurfaceVariant.copy(alpha = 0.6f)))
                // The field fills its box, so typed Hebrew starts at the right.
                androidx.compose.foundation.layout.Box(Modifier.fillMaxWidth(), propagateMinConstraints = true) { inner() }
            }
        }
    )
}
