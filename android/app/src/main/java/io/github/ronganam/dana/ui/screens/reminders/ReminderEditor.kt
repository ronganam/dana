package io.github.ronganam.dana.ui.screens.reminders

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
import io.github.ronganam.dana.ui.components.InkChoice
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
 * sentence (changed in the moment sheet), the list, priority, where it came from, Mark as done and Delete. Every change saves as it is made (optimistically, through the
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
    onMoments: () -> Unit,
    modifier: Modifier = Modifier
) {
    val now by rememberNow()
    val current by rememberUpdatedState(task)
    val done = !isOpen(task)
    val whens = remember(task.triggers) { remindWhens(task) }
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
    Column(modifier.fillMaxSize()) {
    // One page header: the back arrow (folded), "Reminder", where it is filed under it.
    PageHeader(
        "Reminder",
        onBack = onBack,
        supporting = "${if (done) "Done" else momentGroupOf(task, now).title} · ${isolate(listName)}",
        modifier = Modifier.widthIn(max = 724.dp)
    )
    Column(
        Modifier
            .weight(1f)
            .fillMaxWidth()
            .verticalScroll(rememberScrollState())
            .padding(start = 22.dp, end = 22.dp, top = 4.dp, bottom = 18.dp)
            .widthIn(max = 680.dp)
    ) {

        // The same circle as in the List and on the Board: it completes the reminder (Undo in the message), or brings it back.
        Row(Modifier.padding(top = 6.dp), verticalAlignment = Alignment.Top) {
            CompleteCircle(
                done = done,
                hue = reminderHue(task),
                late = !done && momentGroupOf(task, now) == MomentGroup.LATE,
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
            modifier = Modifier.padding(top = 4.dp)
        )

        Field("Moments") {
            Text(sentence(task, now), style = MaterialTheme.typography.bodyLarge, color = MaterialTheme.colorScheme.onSurface)
            if (task.snoozeCount > 0) Text(
                "Snoozed ${task.snoozeCount}×", style = MaterialTheme.typography.bodyMedium, color = muted, modifier = Modifier.padding(top = 4.dp)
            )
            FlowRow(Modifier.padding(top = 10.dp), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                InkChoice(if (whens.isEmpty()) "Pick a moment" else "Change moments", solid = whens.isEmpty()) { onMoments() }
            }
        }

        if (groups.isNotEmpty()) Field("List") {
            FlowRow(horizontalArrangement = Arrangement.spacedBy(8.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
                groups.sortedBy { it.sortOrder }.forEach { g ->
                    InkChoice(g.name, g.id == task.groupId) {
                        tasks.edit(task.id, TaskChanges(groupId = g.id)) {
                            it.copy(groupId = g.id, groupName = g.name, groupEmoji = g.emoji, groupColor = g.color)
                        }
                    }
                }
            }
        }

        Field("Priority") {
            val p = task.priority.lowercase()
            FlowRow(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                listOf("low" to "Low", "medium" to "Normal", "high" to "Important").forEach { (value, label) ->
                    InkChoice(label, p == value || (value == "medium" && p !in setOf("low", "high"))) {
                        tasks.edit(task.id, TaskChanges(priority = value)) { it.copy(priority = value) }
                    }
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

        FlowRow(
            Modifier.padding(top = 28.dp),
            horizontalArrangement = Arrangement.spacedBy(8.dp),
            verticalArrangement = Arrangement.spacedBy(8.dp),
            itemVerticalAlignment = Alignment.CenterVertically
        ) {
            val c = circuitColors
            if (done) FilledTonalButton(onClick = { changeDone(false) }) {
                Icon(Icons.AutoMirrored.Outlined.Undo, contentDescription = null, modifier = Modifier.size(18.dp))
                Spacer(Modifier.width(8.dp))
                Text("Not done")
            } else Button(
                onClick = { scope.launch { completion.play(animate, fold = false) { changeDone(true) } } },
                colors = ButtonDefaults.buttonColors(containerColor = c.accentFilled, contentColor = c.onAccentFilled)
            ) {
                Icon(Icons.Outlined.Check, contentDescription = null, modifier = Modifier.size(18.dp))
                Spacer(Modifier.width(8.dp))
                Text("Mark as done")
            }
            // Destructive: text in the error colour; the filled button above is the one emphasised action.
            TextButton(onClick = onDeleted) { Text("Delete", color = MaterialTheme.colorScheme.error) }
            TextButton(onClick = onAsk) { Text("Ask Dana about this") }
        }
        Text("Saved as you change it.", style = MaterialTheme.typography.bodyMedium, color = muted, modifier = Modifier.padding(top = 12.dp, bottom = 24.dp))
    }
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
