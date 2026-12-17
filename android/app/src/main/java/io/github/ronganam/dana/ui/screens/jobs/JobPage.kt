package io.github.ronganam.dana.ui.screens.jobs

import android.app.DatePickerDialog
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ExperimentalLayoutApi
import androidx.compose.foundation.layout.FlowRow
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.imePadding
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.layout.widthIn
import androidx.compose.foundation.relocation.BringIntoViewRequester
import androidx.compose.foundation.relocation.bringIntoViewRequester
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.selection.toggleable
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.BasicTextField
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.outlined.Chat
import androidx.compose.material.icons.outlined.AutoAwesome
import androidx.compose.material.icons.outlined.Bolt
import androidx.compose.material.icons.outlined.CheckCircle
import androidx.compose.material.icons.outlined.Close
import androidx.compose.material.icons.outlined.ErrorOutline
import androidx.compose.material.icons.outlined.EditNote
import androidx.compose.material.icons.outlined.Flag
import androidx.compose.material.icons.outlined.HourglassEmpty
import androidx.compose.material.icons.outlined.NotificationsActive
import androidx.compose.material.icons.outlined.Person
import androidx.compose.material.icons.outlined.Schedule
import androidx.compose.material.icons.outlined.StopCircle
import androidx.compose.material.icons.outlined.VerifiedUser
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.Button
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.Checkbox
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.FilledTonalButton
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.focus.FocusRequester
import androidx.compose.ui.focus.focusRequester
import androidx.compose.ui.graphics.SolidColor
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.semantics.heading
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.text.style.TextDirection
import androidx.compose.ui.unit.dp
import io.github.ronganam.dana.data.jobs.Job
import io.github.ronganam.dana.data.jobs.JobNeed
import io.github.ronganam.dana.data.jobs.JobStep
import io.github.ronganam.dana.data.jobs.NextLine
import io.github.ronganam.dana.data.jobs.StepLook
import io.github.ronganam.dana.data.jobs.dueWords
import io.github.ronganam.dana.data.jobs.jobNeed
import io.github.ronganam.dana.data.jobs.nextLines
import io.github.ronganam.dana.data.jobs.stateLine
import io.github.ronganam.dana.data.jobs.stepView
import io.github.ronganam.dana.data.jobs.timelineTitle
import io.github.ronganam.dana.ui.components.circuit.GroupedSection
import io.github.ronganam.dana.ui.components.circuit.PageHeader
import io.github.ronganam.dana.ui.components.circuit.SectionHeader
import io.github.ronganam.dana.ui.components.content
import io.github.ronganam.dana.ui.screens.chat.ApprovalCardView
import io.github.ronganam.dana.ui.screens.common.EmptyNote
import io.github.ronganam.dana.ui.screens.common.LoadingLine
import io.github.ronganam.dana.ui.theme.circuitColors
import io.github.ronganam.dana.ui.theme.hues
import io.github.ronganam.dana.ui.theme.tabular

/** What a job's page draws. */
class JobPageUi(
    /** The job (null while it loads). */
    val job: Job?,
    /** It couldn't be loaded. */
    val failed: Boolean,
    /** Its run is being followed ("Dana is working on it…"). */
    val working: Boolean,
    /** A request from the page is on its way (its buttons wait). */
    val busy: Boolean,
    /** Bumped to put the cursor in the box (a Now card's "Answer"). */
    val askFocus: Int = 0,
)

/** What a job's page does. */
class JobHandlers(
    val answer: (callId: String, approve: Boolean) -> Unit,
    val select: (callId: String, options: List<String>) -> Unit,
    /** Tell Dana [text]; `done(true)` when it went (the box clears). */
    val tell: (text: String, done: (Boolean) -> Unit) -> Unit,
    val cancelWait: (waitId: String) -> Unit,
    val undo: (JobStep) -> Unit,
    val openConversation: () -> Unit,
    val checkNow: () -> Unit,
    val markDone: () -> Unit,
    val stop: () -> Unit,
    val reopen: () -> Unit,
    val delete: () -> Unit,
    /** Title, goal, due (`YYYY-MM-DD`, or null with `clearDue`). */
    val edit: (title: String, goal: String, due: String?, clearDue: Boolean) -> Unit,
    val retry: () -> Unit,
)

/** The widest the page reads at. */
private val PAGE_MAX = 720.dp

/**
 * One job (docs/jobs.md, "The Jobs page"): its title in the page header; the
 * chip and the due; the state line, large (where it stands); **Needs you**
 * (an approval as its card with the whole message, a choice's options, or
 * Dana's question answered in the box below); **Next** (the next step, when
 * Dana looks again, each open wait with ✕); **Tell Dana about this job**;
 * the timeline (**Done so far** / **What happened**), each line with its
 * time and an Undo while it can be undone; and the job's actions.
 */
@Composable
fun JobPage(ui: JobPageUi, handlers: JobHandlers, onBack: (() -> Unit)?) {
    val job = ui.job
    var editing by rememberSaveable { mutableStateOf(false) }
    var deleting by rememberSaveable { mutableStateOf(false) }
    Column(Modifier.fillMaxSize().imePadding()) {
        PageHeader(job?.card?.title?.ifBlank { null } ?: "Job", onBack = onBack)
        when {
            job == null && ui.failed -> EmptyNote(
                "Couldn't load this job. Check the connection, then try again.",
                Modifier.padding(horizontal = 8.dp), actionLabel = "Try again", error = true, onAction = handlers.retry
            )
            job == null -> LoadingLine()
            else -> Column(
                Modifier.weight(1f).fillMaxWidth().verticalScroll(rememberScrollState()),
                horizontalAlignment = Alignment.CenterHorizontally
            ) {
                Column(Modifier.widthIn(max = PAGE_MAX).fillMaxWidth().padding(horizontal = 16.dp)) {
                    JobBody(job, ui, handlers)
                    Footer(job, ui.busy, handlers, onEdit = { editing = true }, onDelete = { deleting = true })
                    Spacer(Modifier.height(32.dp))
                }
            }
        }
    }
    if (editing && job != null) EditDialog(job, onDismiss = { editing = false }) { t, g, due, clear ->
        editing = false
        handlers.edit(t, g, due, clear)
    }
    if (deleting && job != null) AlertDialog(
        onDismissRequest = { deleting = false },
        title = { Text("Delete “${io.github.ronganam.dana.ui.components.isolate(job.card.title)}”?") },
        text = { Text("Its conversation and what it was waiting for go with it. This can't be undone.") },
        confirmButton = {
            Button(
                onClick = { deleting = false; handlers.delete() },
                colors = ButtonDefaults.buttonColors(containerColor = MaterialTheme.colorScheme.error, contentColor = MaterialTheme.colorScheme.onError)
            ) { Text("Delete") }
        },
        dismissButton = { TextButton(onClick = { deleting = false }) { Text("Keep it") } },
    )
}

@Composable
private fun JobBody(job: Job, ui: JobPageUi, handlers: JobHandlers) {
    val c = circuitColors
    val card = job.card
    // The chip and the due on one line, then the state line large (the answer to "where is this?").
    Row(Modifier.fillMaxWidth().padding(top = 4.dp), verticalAlignment = Alignment.CenterVertically) {
        JobChipView(card.chip)
        dueWords(card)?.let {
            Text(it, style = MaterialTheme.typography.bodyMedium.tabular(), color = c.inkSoft, modifier = Modifier.padding(start = 12.dp))
        }
        if (card.isClosed && card.closedLabel.isNotBlank()) {
            Text(card.closedLabel, style = MaterialTheme.typography.bodyMedium.tabular(), color = c.inkSoft, modifier = Modifier.padding(start = 12.dp))
        }
    }
    val state = stateLine(card)
    if (state.isNotBlank()) Text(
        state,
        style = MaterialTheme.typography.headlineSmall.content(),
        color = c.ink,
        textAlign = TextAlign.Left,
        modifier = Modifier.fillMaxWidth().padding(top = 12.dp).semantics { heading() }
    )
    if (ui.working || card.running) Row(Modifier.padding(top = 12.dp), verticalAlignment = Alignment.CenterVertically) {
        CircularProgressIndicator(Modifier.size(16.dp), strokeWidth = 2.dp, color = c.accent)
        Text("Dana is working on it…", style = MaterialTheme.typography.bodyLarge, color = c.accent, modifier = Modifier.padding(start = 10.dp))
    }

    val need = remember(job) { jobNeed(job) }
    if (need != null) {
        SectionHeader("Needs you", Modifier.padding(top = 28.dp), titleColor = c.warm)
        when (need) {
            is JobNeed.Approval -> ApprovalCardView(
                need.view, onApprove = { handlers.answer(need.callId, true) }, onDeny = { handlers.answer(need.callId, false) },
                open = true, enabled = !ui.busy, maxWidth = PAGE_MAX
            )
            is JobNeed.Choice -> ChoiceGroup(need, ui.busy, handlers)
            is JobNeed.Ask -> GroupedSection {
                item(color = c.warmSurface) {
                    Text(
                        need.question,
                        style = MaterialTheme.typography.titleMedium.content(),
                        color = c.ink, textAlign = TextAlign.Left,
                        modifier = Modifier.fillMaxWidth().padding(horizontal = 16.dp, vertical = 16.dp)
                    )
                }
            }
        }
    }

    val next = remember(job) { nextLines(job) }
    if (next.isNotEmpty()) {
        SectionHeader("Next", Modifier.padding(top = 28.dp))
        GroupedSection { next.forEach { n -> item(key = n.waitId ?: n.text) { NextRow(n, ui.busy, handlers) } } }
    }

    if (card.isActive) {
        SectionHeader("Tell Dana about this job", Modifier.padding(top = 28.dp))
        TellBox(
            placeholder = if (need is JobNeed.Ask) "Your answer" else "Something Dana should know",
            busy = ui.busy, focus = ui.askFocus, onSend = handlers.tell
        )
    }

    if (job.timeline.isNotEmpty()) {
        SectionHeader(timelineTitle(card), Modifier.padding(top = 28.dp), meta = job.timeline.size.toString())
        GroupedSection { job.timeline.forEach { s -> item(key = s.id) { StepItem(s, onUndo = { handlers.undo(s) }) } } }
    }
}

/** A choice: one option is picked with a tap; several are checked, then sent with the one filled button. */
@Composable
private fun ChoiceGroup(need: JobNeed.Choice, busy: Boolean, handlers: JobHandlers) {
    val c = circuitColors
    var picked by rememberSaveable(need.callId) { mutableStateOf(listOf<String>()) }
    Text(need.question, style = MaterialTheme.typography.titleMedium.content(), color = c.ink, textAlign = TextAlign.Left, modifier = Modifier.fillMaxWidth().padding(bottom = 8.dp))
    GroupedSection {
        need.options.forEach { o ->
            item(key = o, color = c.warmSurface) {
                if (need.multiple) Row(
                    Modifier.fillMaxWidth().heightIn(min = 56.dp)
                        .toggleable(o in picked, enabled = !busy, role = Role.Checkbox) { on -> picked = if (on) picked + o else picked - o }
                        .padding(horizontal = 12.dp),
                    verticalAlignment = Alignment.CenterVertically
                ) {
                    Checkbox(checked = o in picked, onCheckedChange = null)
                    Text(o, style = MaterialTheme.typography.bodyLarge.content(), color = c.ink, textAlign = TextAlign.Left, modifier = Modifier.weight(1f).padding(start = 12.dp))
                } else Row(
                    Modifier.fillMaxWidth().heightIn(min = 56.dp)
                        .clickable(enabled = !busy, role = Role.Button, onClickLabel = "Choose") { handlers.select(need.callId, listOf(o)) }
                        .padding(horizontal = 16.dp),
                    verticalAlignment = Alignment.CenterVertically
                ) {
                    Text(o, style = MaterialTheme.typography.bodyLarge.content(), color = c.ink, textAlign = TextAlign.Left, modifier = Modifier.weight(1f))
                    Text("Choose", style = MaterialTheme.typography.labelLarge, color = c.accent, modifier = Modifier.padding(start = 12.dp))
                }
            }
        }
    }
    if (need.multiple) Button(
        onClick = { handlers.select(need.callId, picked) }, enabled = picked.isNotEmpty() && !busy,
        colors = ButtonDefaults.buttonColors(containerColor = c.accentFilled, contentColor = c.onAccentFilled),
        modifier = Modifier.padding(top = 12.dp).heightIn(min = 48.dp)
    ) { Text("Send") }
}

/** One line of "Next": its words, its time at the end; an open wait has ✕ to stop waiting for it. */
@Composable
private fun NextRow(n: NextLine, busy: Boolean, handlers: JobHandlers) {
    val c = circuitColors
    Row(
        Modifier.fillMaxWidth().heightIn(min = 56.dp).padding(start = 16.dp, end = if (n.waitId != null) 4.dp else 16.dp, top = 8.dp, bottom = 8.dp),
        verticalAlignment = Alignment.CenterVertically
    ) {
        Icon(if (n.waitId != null) Icons.Outlined.HourglassEmpty else Icons.Outlined.Schedule, contentDescription = null, tint = c.inkSoft, modifier = Modifier.size(20.dp))
        Text(
            n.text, style = MaterialTheme.typography.bodyLarge.content(), color = c.ink, textAlign = TextAlign.Left,
            modifier = Modifier.weight(1f).padding(start = 16.dp)
        )
        n.time?.let { Text(it, style = MaterialTheme.typography.bodyMedium.tabular(), color = c.inkSoft, modifier = Modifier.padding(start = 12.dp)) }
        n.waitId?.let { w ->
            IconButton(onClick = { handlers.cancelWait(w) }, enabled = !busy, modifier = Modifier.size(48.dp)) {
                Icon(Icons.Outlined.Close, contentDescription = "Stop waiting", tint = c.inkSoft, modifier = Modifier.size(20.dp))
            }
        }
    }
}

/** "Tell Dana about this job": a multi-line box and Send (tonal); the cursor goes in when [focus] rises. */
@Composable
private fun TellBox(placeholder: String, busy: Boolean, focus: Int, onSend: (String, (Boolean) -> Unit) -> Unit) {
    val c = circuitColors
    var text by rememberSaveable { mutableStateOf("") }
    val focuser = remember { FocusRequester() }
    val into = remember { BringIntoViewRequester() }
    LaunchedEffect(focus) {
        if (focus > 0) {
            runCatching { focuser.requestFocus() }
            into.bringIntoView()
        }
    }
    val send = { if (text.isNotBlank() && !busy) onSend(text) { ok -> if (ok) text = "" } }
    Column(Modifier.fillMaxWidth().bringIntoViewRequester(into)) {
        BasicTextField(
            value = text,
            onValueChange = { text = it },
            enabled = !busy,
            minLines = 2,
            maxLines = 8,
            textStyle = MaterialTheme.typography.bodyLarge.copy(color = c.ink, textDirection = TextDirection.Content),
            cursorBrush = SolidColor(c.accent),
            modifier = Modifier.fillMaxWidth().focusRequester(focuser),
            decorationBox = { inner ->
                Box(
                    Modifier.fillMaxWidth().clip(RoundedCornerShape(20.dp)).background(MaterialTheme.colorScheme.surfaceContainerHigh)
                        .padding(horizontal = 16.dp, vertical = 14.dp)
                ) {
                    if (text.isEmpty()) Text(placeholder, style = MaterialTheme.typography.bodyLarge, color = c.mute)
                    Box(Modifier.fillMaxWidth(), propagateMinConstraints = true) { inner() }
                }
            }
        )
        Row(Modifier.fillMaxWidth().padding(top = 8.dp), horizontalArrangement = Arrangement.End) {
            FilledTonalButton(onClick = send, enabled = text.isNotBlank() && !busy, modifier = Modifier.heightIn(min = 48.dp)) { Text("Send") }
        }
    }
}

private fun StepLook.glyph(): ImageVector = when (this) {
    StepLook.DANA_SAID -> Icons.Outlined.AutoAwesome
    StepLook.YOU -> Icons.Outlined.Person
    StepLook.NOTE -> Icons.Outlined.EditNote
    StepLook.EVENT -> Icons.Outlined.NotificationsActive
    StepLook.MILESTONE -> Icons.Outlined.Flag
    StepLook.STUCK -> Icons.Outlined.ErrorOutline
    StepLook.ACTION -> Icons.Outlined.Bolt
    StepLook.APPROVAL -> Icons.Outlined.VerifiedUser
}

/**
 * One timeline line: its glyph, who · when, the words (Dana's reply and
 * yours in full; the rest up to four lines), the detail, the outcome, and
 * Undo while it can be undone.
 */
@Composable
private fun StepItem(s: JobStep, onUndo: () -> Unit) {
    val c = circuitColors
    val v = remember(s) { stepView(s) }
    val err = MaterialTheme.colorScheme.error
    val (glyph, tint) = when {
        v.failed -> Icons.Outlined.ErrorOutline to err
        s.kind == "done" -> Icons.Outlined.CheckCircle to hues.sage
        s.kind == "stopped" -> Icons.Outlined.StopCircle to c.mute
        s.outcome == "asked" -> Icons.Outlined.HourglassEmpty to c.warm
        v.kind == StepLook.DANA_SAID -> v.kind.glyph() to c.accent
        else -> v.kind.glyph() to c.inkSoft
    }
    val who = when (v.kind) {
        StepLook.DANA_SAID -> "Dana"
        StepLook.YOU -> "You"
        else -> null
    }
    val full = v.kind == StepLook.DANA_SAID || v.kind == StepLook.YOU
    Row(Modifier.fillMaxWidth().padding(start = 16.dp, end = 12.dp, top = 14.dp, bottom = 12.dp)) {
        Box(Modifier.size(24.dp).padding(top = 2.dp), contentAlignment = Alignment.Center) {
            Icon(glyph, contentDescription = null, tint = tint, modifier = Modifier.size(20.dp))
        }
        Column(Modifier.weight(1f).padding(start = 16.dp)) {
            Text(
                listOfNotNull(who, s.atLabel.ifBlank { null }).joinToString(" · "),
                style = MaterialTheme.typography.bodyMedium.tabular(), color = c.inkSoft
            )
            Text(
                v.title,
                style = MaterialTheme.typography.bodyLarge.content().copy(fontWeight = if (full) FontWeight.Normal else FontWeight.Medium),
                color = if (v.failed) err else c.ink,
                textAlign = if (full) TextAlign.Unspecified else TextAlign.Left,
                maxLines = if (full) Int.MAX_VALUE else 4,
                overflow = androidx.compose.ui.text.style.TextOverflow.Ellipsis,
                modifier = Modifier.fillMaxWidth().padding(top = 2.dp)
            )
            v.detail?.let { d ->
                Text(
                    d, style = MaterialTheme.typography.bodyMedium.content(), color = c.inkSoft, textAlign = TextAlign.Left,
                    maxLines = 4, overflow = androidx.compose.ui.text.style.TextOverflow.Ellipsis,
                    modifier = Modifier.fillMaxWidth().padding(top = 2.dp)
                )
            }
            if (v.outcome != null || s.undoId != null) Row(Modifier.padding(top = 2.dp), verticalAlignment = Alignment.CenterVertically) {
                v.outcome?.let { o ->
                    Text(
                        o, style = MaterialTheme.typography.bodyMedium,
                        color = when (s.outcome) { "failed" -> err; "asked" -> c.warm; else -> c.inkSoft },
                        modifier = Modifier.weight(1f, fill = false)
                    )
                }
                // Alone on its line, Undo starts at the text's edge.
                if (s.undoId != null) TextButton(
                    onClick = onUndo, modifier = Modifier.heightIn(min = 48.dp),
                    contentPadding = if (v.outcome == null) androidx.compose.foundation.layout.PaddingValues(end = 12.dp) else ButtonDefaults.TextButtonContentPadding
                ) {
                    Text("Undo", style = MaterialTheme.typography.labelLarge, color = c.accent)
                }
            }
        }
    }
}

/**
 * The job's actions at its end: "Open the conversation" (tonal), then as
 * text: Check now, Mark done, Stop job (closed: Reopen, Delete in the error
 * colour) and Edit.
 */
@OptIn(ExperimentalLayoutApi::class)
@Composable
private fun Footer(job: Job, busy: Boolean, handlers: JobHandlers, onEdit: () -> Unit, onDelete: () -> Unit) {
    FlowRow(
        Modifier.fillMaxWidth().padding(top = 28.dp),
        horizontalArrangement = Arrangement.spacedBy(4.dp),
        verticalArrangement = Arrangement.spacedBy(4.dp)
    ) {
        FilledTonalButton(onClick = handlers.openConversation, modifier = Modifier.heightIn(min = 48.dp)) {
            Icon(Icons.AutoMirrored.Outlined.Chat, contentDescription = null, modifier = Modifier.size(18.dp))
            Spacer(Modifier.width(8.dp))
            Text("Open the conversation")
        }
        if (job.card.isActive) {
            TextButton(onClick = handlers.checkNow, enabled = !busy && !job.card.running, modifier = Modifier.heightIn(min = 48.dp)) { Text("Check now") }
            TextButton(onClick = handlers.markDone, enabled = !busy, modifier = Modifier.heightIn(min = 48.dp)) { Text("Mark done") }
            TextButton(onClick = handlers.stop, enabled = !busy, modifier = Modifier.heightIn(min = 48.dp)) { Text("Stop job") }
        } else {
            TextButton(onClick = handlers.reopen, enabled = !busy, modifier = Modifier.heightIn(min = 48.dp)) { Text("Reopen") }
            TextButton(onClick = onDelete, enabled = !busy, modifier = Modifier.heightIn(min = 48.dp)) { Text("Delete", color = MaterialTheme.colorScheme.error) }
        }
        TextButton(onClick = onEdit, enabled = !busy, modifier = Modifier.heightIn(min = 48.dp)) { Text("Edit") }
    }
}

/** Edit the title, the goal and "By when" (a date, or none). */
@Composable
private fun EditDialog(job: Job, onDismiss: () -> Unit, onSave: (String, String, String?, Boolean) -> Unit) {
    val context = LocalContext.current
    var title by rememberSaveable { mutableStateOf(job.card.title) }
    var goal by rememberSaveable { mutableStateOf(job.goal) }
    val dueAtStart = job.card.due?.take(10)
    var due by rememberSaveable { mutableStateOf(dueAtStart) }
    AlertDialog(
        onDismissRequest = onDismiss,
        title = { Text("Edit the job") },
        text = {
            Column(Modifier.verticalScroll(rememberScrollState())) {
                OutlinedTextField(
                    value = title, onValueChange = { title = it.take(60) }, singleLine = true, label = { Text("Title") },
                    textStyle = MaterialTheme.typography.bodyLarge.copy(textDirection = TextDirection.Content),
                    modifier = Modifier.fillMaxWidth()
                )
                OutlinedTextField(
                    value = goal, onValueChange = { goal = it.take(4000) }, minLines = 3, maxLines = 8, label = { Text("What done means") },
                    textStyle = MaterialTheme.typography.bodyLarge.copy(textDirection = TextDirection.Content),
                    modifier = Modifier.fillMaxWidth().padding(top = 12.dp)
                )
                Row(Modifier.fillMaxWidth().padding(top = 12.dp), verticalAlignment = Alignment.CenterVertically) {
                    Text("By when", style = MaterialTheme.typography.bodyLarge, modifier = Modifier.weight(1f))
                    TextButton(onClick = { pickDate(context, due) { due = it } }, modifier = Modifier.heightIn(min = 48.dp)) {
                        Text(due?.let { dayWords(it) } ?: "Pick a date")
                    }
                    if (due != null) IconButton(onClick = { due = null }, modifier = Modifier.size(48.dp)) {
                        Icon(Icons.Outlined.Close, contentDescription = "No date")
                    }
                }
            }
        },
        confirmButton = {
            TextButton(onClick = {
                onSave(
                    title.trim().takeIf { it != job.card.title }.orEmpty(),
                    goal.trim().takeIf { it != job.goal.trim() }.orEmpty(),
                    due.takeIf { it != dueAtStart },
                    due == null && dueAtStart != null
                )
            }, enabled = title.isNotBlank()) { Text("Save") }
        },
        dismissButton = { TextButton(onClick = onDismiss) { Text("Cancel") } },
    )
}

/** The system date picker from today on; [onPick] gets `YYYY-MM-DD`. */
internal fun pickDate(context: android.content.Context, current: String?, onPick: (String) -> Unit) {
    val start = current?.let { runCatching { java.time.LocalDate.parse(it) }.getOrNull() } ?: java.time.LocalDate.now().plusDays(1)
    DatePickerDialog(context, { _, y, m, d -> onPick("%04d-%02d-%02d".format(y, m + 1, d)) }, start.year, start.monthValue - 1, start.dayOfMonth)
        .apply { datePicker.minDate = System.currentTimeMillis() - 1000 }
        .show()
}

/** "Fri 18 Dec" for a picked `YYYY-MM-DD`. */
internal fun dayWords(iso: String): String = runCatching {
    java.time.LocalDate.parse(iso).format(java.time.format.DateTimeFormatter.ofPattern("EEE d MMM", java.util.Locale.ENGLISH))
}.getOrDefault(iso)
