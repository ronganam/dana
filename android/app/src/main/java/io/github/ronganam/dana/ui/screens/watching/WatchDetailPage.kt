package io.github.ronganam.dana.ui.screens.watching

import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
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
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.outlined.AutoAwesome
import androidx.compose.material.icons.outlined.Bolt
import androidx.compose.material.icons.outlined.CheckCircle
import androidx.compose.material.icons.outlined.ErrorOutline
import androidx.compose.material.icons.outlined.FilterAlt
import androidx.compose.material.icons.outlined.HourglassEmpty
import androidx.compose.material.icons.outlined.MoreVert
import androidx.compose.material.icons.outlined.PauseCircle
import androidx.compose.material.icons.outlined.RadioButtonUnchecked
import androidx.compose.material.icons.outlined.Schedule
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.DropdownMenu
import androidx.compose.material3.DropdownMenuItem
import androidx.compose.material3.FilledTonalButton
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.text.style.TextDirection
import androidx.compose.ui.unit.dp
import io.github.ronganam.dana.data.watches.CheckOutcome
import io.github.ronganam.dana.data.watches.StepKind
import io.github.ronganam.dana.data.watches.TraceRow
import io.github.ronganam.dana.data.watches.Watch
import io.github.ronganam.dana.data.watches.WatchFire
import io.github.ronganam.dana.data.watches.WatchRun
import io.github.ronganam.dana.data.watches.WatchStep
import io.github.ronganam.dana.data.watches.agoWords
import io.github.ronganam.dana.data.watches.checkWords
import io.github.ronganam.dana.data.watches.didRows
import io.github.ronganam.dana.data.watches.fireOf
import io.github.ronganam.dana.data.watches.limitWords
import io.github.ronganam.dana.data.watches.noiseWords
import io.github.ronganam.dana.data.watches.pausedWords
import io.github.ronganam.dana.data.watches.saidLabel
import io.github.ronganam.dana.data.watches.standingRows
import io.github.ronganam.dana.data.watches.takeOverWords
import io.github.ronganam.dana.data.watches.statusWords
import io.github.ronganam.dana.data.watches.watchSteps
import io.github.ronganam.dana.ui.screens.common.isolatedParts
import io.github.ronganam.dana.ui.components.circuit.GroupedSection
import io.github.ronganam.dana.ui.components.circuit.PageHeader
import io.github.ronganam.dana.ui.components.circuit.SectionHeader
import io.github.ronganam.dana.ui.components.circuit.Step
import io.github.ronganam.dana.ui.components.circuit.StepLine
import io.github.ronganam.dana.ui.components.circuit.StepState
import io.github.ronganam.dana.ui.components.content
import io.github.ronganam.dana.ui.theme.Space
import io.github.ronganam.dana.ui.theme.circuitColors
import io.github.ronganam.dana.ui.theme.tabular
import io.github.ronganam.dana.ui.viewmodels.WatchingController
import java.time.ZonedDateTime

/**
 * One watch (the web's watch page): its name with ⋯ (Rename, Delete), what
 * you said (or the connected app that asked), its status with the switch (a
 * watch whose app can no longer act: "Stays paused", why, and Delete; one Dana paused: why), a run waiting or
 * going on, **Without asking** (the calls it may do by itself, each with "Ask me again" or "Don't ask again"),
 * **What it does** as labelled rows (When, Rule, AI check, Then) with its limits under
 * them, **Change it in words**, and **What it did** (fires, failures and the
 * latest misses, each in words with its time).
 */
@Composable
fun WatchDetailPage(
    controller: WatchingController,
    watchId: String,
    showBack: Boolean,
    onBack: () -> Unit,
    onOpenRun: (WatchRun) -> Unit,
) {
    val watches by controller.watches.collectAsState()
    val detail by controller.detail.collectAsState()
    val trace by controller.trace.collectAsState()
    val runs by controller.runs.collectAsState()
    val steps by controller.steps.collectAsState()
    val drafts by controller.drafts.collectAsState()
    val acting by controller.acting.collectAsState()
    val changing by controller.changing.collectAsState()
    val c = circuitColors
    val watch = watches.firstOrNull { it.id == watchId } ?: detail?.watch?.takeIf { it.id == watchId }
    val now = ZonedDateTime.now()
    val run = runs[watchId]
    var renaming by remember { mutableStateOf(false) }

    Column(Modifier.fillMaxSize().imePadding()) {
        PageHeader(watch?.title?.ifBlank { null } ?: "Watch", onBack = if (showBack) onBack else null) {
            if (watch != null) DetailMenu(onRename = { renaming = true }, onDelete = { controller.delete(watch.id) })
        }
        if (watch == null) {
            Text("Loading…", style = MaterialTheme.typography.bodyMedium, color = c.inkSoft, modifier = Modifier.padding(Space.screen))
            return@Column
        }
        Column(
            Modifier.weight(1f).fillMaxWidth().verticalScroll(rememberScrollState()),
            horizontalAlignment = Alignment.CenterHorizontally
        ) {
            Column(Modifier.widthIn(max = 720.dp).fillMaxWidth().padding(horizontal = Space.screen)) {
                if (watch.request.isNotBlank()) {
                    // "You said", or the connected app that asked for it (its words, not the user's).
                    Text(saidLabel(watch), style = MaterialTheme.typography.bodyMedium, color = c.mute, modifier = Modifier.padding(start = 4.dp))
                    Text(
                        watch.request,
                        style = MaterialTheme.typography.bodyLarge.content(),
                        color = c.ink,
                        modifier = Modifier.fillMaxWidth().padding(start = 4.dp, end = 4.dp, top = 2.dp)
                    )
                }
                val stuck = takeOverWords(watch)?.takeIf { !watch.isActive }
                GroupedSection(Modifier.padding(top = 16.dp)) {
                    item {
                        PlaceRow(
                            title = when {
                                stuck != null -> "Stays paused"
                                watch.isPaused -> "Paused"
                                watch.isClosed -> if (watch.status == "done") "Done" else "Ended"
                                else -> "Watching"
                            },
                            // Active, the whole line ("Watching since 5 Dec · …"); else what follows the state word.
                            supporting = statusWords(watch, now).let { full -> if (watch.isActive) full else full.substringAfter(" · ", "").ifEmpty { null } },
                            // A watch whose connected app can no longer act cannot be turned on: Delete instead of the switch.
                            trailing = {
                                if (stuck != null) TextButton(onClick = { controller.delete(watch.id) }) { Text("Delete") }
                                else WatchSwitch(on = watch.isActive, title = watch.title) { on -> controller.setPaused(watch.id, !on) }
                            },
                        )
                    }
                }
                if (stuck != null) Text(stuck, style = MaterialTheme.typography.bodyMedium, color = c.inkSoft, modifier = Modifier.padding(top = 8.dp, start = 4.dp, end = 4.dp))
                else pausedWords(watch)?.let {
                    Text(it, style = MaterialTheme.typography.bodyMedium.content(), color = c.inkSoft, modifier = Modifier.fillMaxWidth().padding(top = 8.dp, start = 4.dp, end = 4.dp))
                }
                // A noisy watch: checked often, fired rarely; what it is narrowed to, and the choice (nothing is deleted).
                noiseWords(watch)?.let { nz ->
                    GroupedSection(Modifier.padding(top = 12.dp)) {
                        item {
                            PlaceRow(
                                title = nz.line,
                                supporting = nz.narrowed ?: if (nz.backedOff) "Checking less often today" else null,
                                trailing = {
                                    TextButton(onClick = { controller.setAutoNarrow(watch.id, !nz.auto) }) {
                                        Text(if (nz.auto) "Check everything" else "Let Dana narrow it")
                                    }
                                },
                            )
                        }
                    }
                    nz.suggestion?.let { Text(it, style = MaterialTheme.typography.bodyMedium, color = c.inkSoft, modifier = Modifier.padding(top = 8.dp, start = 4.dp, end = 4.dp)) }
                }
                if (run != null) GroupedSection(Modifier.padding(top = 12.dp)) {
                    item(color = if (run.waiting) c.warmSurface else null) {
                        Column(Modifier.padding(16.dp)) {
                            if (run.waiting) RequestBlock(run, drafts[watchId], run.activityId in acting, { controller.answer(run, true) }, { controller.answer(run, false) }, { onOpenRun(run) })
                            else {
                                Text("Running now", style = MaterialTheme.typography.titleMedium, color = c.accent)
                                val s = steps[watchId].orEmpty()
                                if (s.isNotEmpty()) StepLine(s.map { Step(it.label, it.state.toStepState()) }, Modifier.fillMaxWidth().padding(top = 12.dp))
                                else Text(run.text, style = MaterialTheme.typography.bodyMedium, color = c.inkSoft)
                            }
                        }
                    }
                }

                val standing = standingRows(watch)
                if (standing.isNotEmpty()) {
                    SectionHeader("Without asking", Modifier.padding(top = 28.dp))
                    GroupedSection {
                        standing.forEach { s ->
                            item(key = s.id) {
                                PlaceRow(
                                    title = s.title,
                                    supporting = isolatedParts(s.note),
                                    titleLines = Int.MAX_VALUE,  // what it may do by itself is read whole
                                    trailing = { TextButton(onClick = { controller.setStanding(watch.id, s.id, s.turnOn) }) { Text(s.button) } },
                                )
                            }
                        }
                    }
                }

                SectionHeader("What it does", Modifier.padding(top = 28.dp))
                val parts = remember(watch.spec, watch.standing) { watchSteps(watch.parsed, now, watch.standing) }
                val limits = limitWords(watch.parsed, now)
                GroupedSection {
                    parts.forEach { s -> item { StepRow(s) } }
                    watch.parsed.unsupported?.takeIf(String::isNotBlank)?.let { u ->
                        item { StepRow(WatchStep(StepKind.Deadline, "What it can't do", listOf(u))) }
                    }
                }
                if (limits != null) Text(limits, style = MaterialTheme.typography.bodyMedium, color = c.inkSoft, modifier = Modifier.padding(top = 8.dp, start = 4.dp, end = 4.dp))

                if (!watch.isClosed) {
                    SectionHeader("Change it in words", Modifier.padding(top = 28.dp))
                    ChangeField(changing) { words, done -> controller.change(watch.id, words, done) }
                }

                val rows = remember(trace) { didRows(trace) }
                SectionHeader("What it did", Modifier.padding(top = 28.dp), meta = if (rows.isEmpty()) null else rows.size.toString())
                if (rows.isEmpty()) Text("No checks yet.", style = MaterialTheme.typography.bodyLarge, color = c.inkSoft, modifier = Modifier.padding(start = 4.dp))
                else GroupedSection {
                    rows.take(20).forEach { r -> item(key = r.id) { DidRow(r, fireOf(r, detail?.fires.orEmpty()), now) } }
                }
                Spacer(Modifier.height(32.dp))
            }
        }
    }
    if (renaming && watch != null) RenameDialog(watch.title, onDismiss = { renaming = false }) { name ->
        renaming = false
        controller.rename(watch.id, name)
    }
}

private fun io.github.ronganam.dana.data.watches.RunStepState.toStepState() = when (this) {
    io.github.ronganam.dana.data.watches.RunStepState.Done -> StepState.Done
    io.github.ronganam.dana.data.watches.RunStepState.Failed -> StepState.Failed
    else -> StepState.Current
}

@Composable
private fun DetailMenu(onRename: () -> Unit, onDelete: () -> Unit) {
    var open by remember { mutableStateOf(false) }
    Box {
        IconButton(onClick = { open = true }, modifier = Modifier.size(48.dp)) { Icon(Icons.Outlined.MoreVert, contentDescription = "More actions", tint = circuitColors.inkSoft) }
        DropdownMenu(expanded = open, onDismissRequest = { open = false }) {
            DropdownMenuItem(text = { Text("Rename") }, onClick = { open = false; onRename() })
            DropdownMenuItem(text = { Text("Delete", color = MaterialTheme.colorScheme.error) }, onClick = { open = false; onDelete() })
        }
    }
}

@Composable
private fun RenameDialog(current: String, onDismiss: () -> Unit, onSave: (String) -> Unit) {
    var name by rememberSaveable { mutableStateOf(current) }
    AlertDialog(
        onDismissRequest = onDismiss,
        title = { Text("Rename") },
        text = {
            OutlinedTextField(
                value = name, onValueChange = { name = it }, singleLine = true,
                textStyle = MaterialTheme.typography.bodyLarge.copy(textDirection = TextDirection.Content),
            )
        },
        confirmButton = { TextButton(onClick = { onSave(name.trim()) }, enabled = name.isNotBlank() && name.trim() != current) { Text("Save") } },
        dismissButton = { TextButton(onClick = onDismiss) { Text("Cancel") } },
    )
}

private fun StepKind.glyph(source: io.github.ronganam.dana.data.watches.SourceKind): ImageVector = when (this) {
    StepKind.When -> source.icon()
    StepKind.Rule -> Icons.Outlined.FilterAlt
    StepKind.Ai -> Icons.Outlined.AutoAwesome
    StepKind.Then -> Icons.Outlined.Bolt
    StepKind.Deadline -> Icons.Outlined.HourglassEmpty
}

/** One step of what a watch does: a small glyph, its label, then its value in full. */
@Composable
internal fun StepRow(s: WatchStep) {
    val c = circuitColors
    Row(Modifier.fillMaxWidth().heightIn(min = 64.dp).padding(horizontal = 16.dp, vertical = 12.dp)) {
        Box(Modifier.padding(top = 2.dp)) {
            Icon(s.kind.glyph(s.source), contentDescription = null, tint = if (s.kind == StepKind.Ai) c.accent else c.inkSoft, modifier = Modifier.size(22.dp))
        }
        Spacer(Modifier.width(16.dp))
        Column(Modifier.weight(1f)) {
            Text(s.label, style = MaterialTheme.typography.bodyMedium, color = c.inkSoft)
            s.lines.forEach { line ->
                Text(line, style = MaterialTheme.typography.bodyLarge.content(), color = c.ink, modifier = Modifier.fillMaxWidth().padding(top = 2.dp))
            }
        }
    }
}

/** One check in "What it did": what came in, what it came to (failures in the error colour), when. */
@Composable
private fun DidRow(r: TraceRow, fire: WatchFire?, now: ZonedDateTime) {
    val c = circuitColors
    val w = checkWords(r, fire)
    val (icon, tint) = when (w.outcome) {
        CheckOutcome.Fired -> Icons.Outlined.CheckCircle to c.accent
        CheckOutcome.Waiting -> Icons.Outlined.Schedule to c.warm
        CheckOutcome.Failed -> Icons.Outlined.ErrorOutline to MaterialTheme.colorScheme.error
        CheckOutcome.Held -> Icons.Outlined.PauseCircle to c.mute
        CheckOutcome.Missed -> Icons.Outlined.RadioButtonUnchecked to c.mute
    }
    PlaceRow(
        title = r.summary.ifBlank { "An event" },
        supporting = w.line,
        titleColor = if (w.outcome == CheckOutcome.Missed) c.inkSoft else c.ink,
        supportingColor = when (w.outcome) {
            CheckOutcome.Failed -> MaterialTheme.colorScheme.error
            CheckOutcome.Waiting -> c.warm
            else -> c.inkSoft
        },
        leading = { Box(Modifier.size(40.dp), contentAlignment = Alignment.Center) { Icon(icon, contentDescription = null, tint = tint, modifier = Modifier.size(22.dp)) } },
        trailing = r.atMs?.let { at -> { Text(agoWords(at, now), style = MaterialTheme.typography.bodyMedium.tabular(), color = c.inkSoft) } },
    )
}

/** "Change it in words": compiled again by the server (`PATCH {change}`); a tonal Change. */
@Composable
private fun ChangeField(busy: Boolean, onSend: (String, (Boolean) -> Unit) -> Unit) {
    val c = circuitColors
    var text by rememberSaveable { mutableStateOf("") }
    val send = { if (text.isNotBlank() && !busy) onSend(text) { ok -> if (ok) text = "" } }
    Row(verticalAlignment = Alignment.CenterVertically) {
        Box(Modifier.weight(1f)) {
            WordsPill(
                text = text, onText = { text = it }, placeholder = "Also on weekends, only above 1,000…",
                busy = busy, onSend = send, leadingIcon = Icons.Outlined.AutoAwesome, showSend = false,
            )
        }
        Spacer(Modifier.width(8.dp))
        FilledTonalButton(onClick = send, enabled = text.isNotBlank() && !busy, modifier = Modifier.heightIn(min = 48.dp)) {
            Text("Change", style = MaterialTheme.typography.titleMedium)
        }
    }
}
