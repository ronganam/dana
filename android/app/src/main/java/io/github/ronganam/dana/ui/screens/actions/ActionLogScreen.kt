package io.github.ronganam.dana.ui.screens.actions

import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.selection.selectable
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.BasicTextField
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.Close
import androidx.compose.material.icons.outlined.Block
import androidx.compose.material.icons.outlined.CheckCircle
import androidx.compose.material.icons.outlined.ErrorOutline
import androidx.compose.material.icons.outlined.HourglassEmpty
import androidx.compose.material.icons.outlined.RemoveCircleOutline
import androidx.compose.material.icons.outlined.Search
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.Button
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.FilledTonalButton
import androidx.compose.material3.FilterChip
import androidx.compose.material3.Icon
import androidx.compose.material3.InputChip
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.ModalBottomSheet
import androidx.compose.material3.RadioButton
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.*
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.SolidColor
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.text.input.ImeAction
import androidx.compose.ui.text.style.TextDirection
import androidx.compose.ui.unit.dp
import io.github.ronganam.dana.data.models.ActionLogEntry
import io.github.ronganam.dana.ui.components.circuit.GroupRow
import io.github.ronganam.dana.ui.components.circuit.PageHeader
import io.github.ronganam.dana.ui.components.circuit.SectionHeader
import io.github.ronganam.dana.ui.components.circuit.groupItemShape
import io.github.ronganam.dana.ui.screens.common.QuietEmptyState
import io.github.ronganam.dana.ui.screens.common.byScript
import io.github.ronganam.dana.ui.theme.circuitColors
import io.github.ronganam.dana.ui.theme.hues
import io.github.ronganam.dana.ui.viewmodels.ActionLogText
import io.github.ronganam.dana.ui.viewmodels.ActionView
import io.github.ronganam.dana.ui.viewmodels.MainViewModel
import java.time.LocalDate

/**
 * What Dana did (Settings → What Dana did, More's row; server
 * docs/agent-actions.md): what Dana did on its own and every approval,
 * newest first, each day a section of joined tonal rows. The views (filter
 * chips: All, On its own, Approvals, Didn't work), a search, and per row:
 * the title, one line (why · the time), and the outcome as an icon and a
 * word at the end ("Didn't work" in the error colour). A tap opens the
 * details in a sheet (Undo there while it still works, and only rows with
 * the same why). "Show older" pages back; the header's "Keep …" changes how
 * long it is kept, for those who may.
 */
@Composable
fun ActionLogScreen(viewModel: MainViewModel, onBack: (() -> Unit)?) {
    val c = viewModel.actionLogController
    val s by c.state.collectAsState()
    LaunchedEffect(Unit) { c.fetch() }
    val today = remember { LocalDate.now() }
    var keeping by remember { mutableStateOf(false) }
    var openId by rememberSaveable { mutableStateOf<String?>(null) }

    Column(Modifier.fillMaxSize()) {
        PageHeader(
            "What Dana did", onBack,
            supporting = "Kept ${ActionLogText.keepText(s.retentionDays)}",
            actions = if (s.canChangeRetention) ({
                TextButton(onClick = { keeping = true }, modifier = Modifier.heightIn(min = 48.dp)) { Text("How long") }
            }) else null
        )
        Row(
            Modifier.fillMaxWidth().padding(horizontal = 16.dp, vertical = 4.dp),
            horizontalArrangement = Arrangement.spacedBy(8.dp)
        ) {
            // The views as one connected group (the Inbox's), the selected one tonal.
            io.github.ronganam.dana.ui.components.circuit.SegmentedTabs(
                segments = ActionView.entries.map { io.github.ronganam.dana.ui.components.circuit.Segment(it.label) },
                selected = if (s.why == null) ActionView.entries.indexOf(s.view) else -1,
                onPick = { c.setView(ActionView.entries[it]) },
                modifier = Modifier.weight(1f, fill = false)
            )
            s.why?.let { w ->
                InputChip(
                    selected = true, onClick = { c.setWhy(null) },
                    label = { Text("Only ${(ActionLogText.WHY_WORDS[w] ?: w).lowercase()}") },
                    trailingIcon = { Icon(Icons.Filled.Close, contentDescription = "Show all", modifier = Modifier.size(18.dp)) }
                )
            }
        }
        SearchBox(s.query, onChange = c::setQuery, modifier = Modifier.padding(horizontal = 16.dp, vertical = 8.dp))

        val entries = s.entries
        when {
            entries == null -> io.github.ronganam.dana.ui.screens.common.LoadingLine()
            entries.isEmpty() && s.failed -> QuietEmptyState("Can't reach Dana.", "What Dana did shows here once the server answers.", actionLabel = "Try again", onAction = { c.fetch() })
            entries.isEmpty() -> QuietEmptyState(
                if (s.filtered) "Nothing here." else "Nothing yet.",
                if (s.filtered) "Try All, or other words."
                else "What Dana does on its own and your approvals show up here.",
                hue = hues.sky
            )
            else -> LazyColumn(Modifier.fillMaxSize(), contentPadding = PaddingValues(start = 16.dp, end = 16.dp, top = 8.dp, bottom = 32.dp)) {
                ActionLogText.days(entries, today).forEach { (day, rows) ->
                    item(key = "d_$day") { io.github.ronganam.dana.ui.components.circuit.SectionHeader(day, Modifier.padding(top = 12.dp), meta = rows.size.toString()) }
                    rows.forEachIndexed { i, e ->
                        item(key = e.id) {
                            EntryRow(e, i, rows.size) { openId = e.id }
                            if (i < rows.lastIndex) Spacer(Modifier.height(2.dp))
                        }
                    }
                }
                if (s.next != null) item(key = "older") {
                    Box(Modifier.fillMaxWidth().padding(top = 16.dp), contentAlignment = Alignment.Center) {
                        FilledTonalButton(onClick = { c.more() }, enabled = !s.loadingMore, modifier = Modifier.heightIn(min = 48.dp)) {
                            Text(if (s.loadingMore) "Loading…" else "Show older")
                        }
                    }
                }
            }
        }
    }

    val open = s.entries?.firstOrNull { it.id == openId }
    if (open != null) DetailSheet(
        open, undone = open.id in s.undone,
        onUndo = { c.undo(open) },
        onOnlyWhy = { c.setWhy(open.why.kind); openId = null },
        onDismiss = { openId = null },
        // A job's run: its page (More → Jobs).
        onOpenJob = open.why.ref?.takeIf { open.why.kind == "jobs" && it.isNotBlank() }?.let { ref -> { openId = null; viewModel.shellController.openJob(ref) } }
    )
    if (keeping) AlertDialog(
        onDismissRequest = { keeping = false },
        title = { Text("Keep what Dana did for") },
        text = {
            Column {
                ActionLogText.KEEP.forEach { d ->
                    Row(
                        Modifier.fillMaxWidth().heightIn(min = 48.dp)
                            .selectable(selected = d == s.retentionDays, role = Role.RadioButton) { c.setRetention(d); keeping = false },
                        verticalAlignment = Alignment.CenterVertically
                    ) {
                        RadioButton(selected = d == s.retentionDays, onClick = null)
                        Text(ActionLogText.keepText(d).replaceFirstChar { it.uppercase() }, style = MaterialTheme.typography.bodyLarge, modifier = Modifier.padding(start = 12.dp))
                    }
                }
            }
        },
        confirmButton = { TextButton(onClick = { keeping = false }) { Text("Close") } }
    )
}

/** The outcome's icon and colour: done/approved sage, failed in the error colour, denied and unanswered muted, waiting warm. */
@Composable
private fun outcomeLook(e: ActionLogEntry): Pair<ImageVector, Color> {
    val cc = circuitColors
    return when (e.outcome) {
        "done", "approved" -> Icons.Outlined.CheckCircle to hues.sage
        "failed" -> Icons.Outlined.ErrorOutline to MaterialTheme.colorScheme.error
        "denied" -> Icons.Outlined.Block to cc.inkSoft
        "asked" -> Icons.Outlined.HourglassEmpty to cc.warm
        else -> Icons.Outlined.RemoveCircleOutline to cc.mute
    }
}

@Composable
private fun EntryRow(e: ActionLogEntry, index: Int, count: Int, onOpen: () -> Unit) {
    val cc = circuitColors
    val (icon, tint) = outcomeLook(e)
    Box(Modifier.fillMaxWidth().clip(groupItemShape(index, count)).background(MaterialTheme.colorScheme.surfaceContainerLow)) {
        GroupRow(
            e.title,
            subtitle = ActionLogText.rowLine(e),
            titleLines = 1,
            leading = { io.github.ronganam.dana.ui.screens.now.IconCircle(icon, tint) },
            trailing = {
                Text(
                    ActionLogText.outcomeWord(e), style = MaterialTheme.typography.bodyMedium,
                    color = if (e.outcome == "failed") MaterialTheme.colorScheme.error else cc.inkSoft,
                    modifier = Modifier.padding(start = 8.dp)
                )
            },
            onClick = onOpen
        )
    }
}

/** One entry's details: what, why, when, the outcome, what came of it, the tool (raw, in mono), Undo while it works. */
@OptIn(ExperimentalMaterial3Api::class)
@Composable
private fun DetailSheet(e: ActionLogEntry, undone: Boolean, onUndo: () -> Unit, onOnlyWhy: () -> Unit, onDismiss: () -> Unit, onOpenJob: (() -> Unit)? = null) {
    val cc = circuitColors
    val (icon, tint) = outcomeLook(e)
    ModalBottomSheet(onDismissRequest = onDismiss, containerColor = MaterialTheme.colorScheme.surfaceContainerLow) {
        Column(Modifier.fillMaxWidth().verticalScroll(rememberScrollState()).padding(start = 24.dp, end = 24.dp, bottom = 32.dp)) {
            Text(e.title, style = MaterialTheme.typography.headlineSmall.byScript(e.title), color = cc.ink, modifier = Modifier.fillMaxWidth())
            Row(Modifier.padding(top = 8.dp), verticalAlignment = Alignment.CenterVertically) {
                Icon(icon, contentDescription = null, tint = tint, modifier = Modifier.size(20.dp))
                Text(
                    ActionLogText.outcomeText(e), style = MaterialTheme.typography.bodyLarge,
                    color = if (e.outcome == "failed") MaterialTheme.colorScheme.error else cc.ink,
                    modifier = Modifier.padding(start = 8.dp)
                )
            }
            Fact("Why", ActionLogText.rowLine(e))
            e.detail?.takeIf { it.isNotBlank() }?.let { Fact("What", it) }
            ActionLogText.result(e)?.let { Fact("What came of it", it) }
            e.tool?.let { Fact("Tool", it, raw = true) }
            if (undone) Fact("Undo", "Undone")
            Row(Modifier.fillMaxWidth().padding(top = 24.dp), horizontalArrangement = Arrangement.spacedBy(8.dp, Alignment.End), verticalAlignment = Alignment.CenterVertically) {
                if (onOpenJob != null) TextButton(onClick = onOpenJob, modifier = Modifier.heightIn(min = 48.dp)) { Text("Open job") }
                TextButton(onClick = onOnlyWhy, modifier = Modifier.heightIn(min = 48.dp)) {
                    Text("Only ${ActionLogText.WHY_WORDS[e.why.kind]?.lowercase() ?: "rows like this"}")
                }
                val u = e.undo
                if (u != null && !undone) Button(onClick = onUndo, modifier = Modifier.heightIn(min = 48.dp)) { Text("Undo") }
            }
        }
    }
}

@Composable
private fun Fact(label: String, value: String, raw: Boolean = false) {
    Column(Modifier.padding(top = 16.dp)) {
        Text(label, style = MaterialTheme.typography.bodyMedium, color = circuitColors.inkSoft)
        Text(
            value,
            style = if (raw) MaterialTheme.typography.bodyMedium.copy(fontFamily = FontFamily.Monospace, textDirection = TextDirection.Ltr)
                else MaterialTheme.typography.bodyLarge.byScript(value),
            color = circuitColors.ink, modifier = Modifier.fillMaxWidth().padding(top = 2.dp)
        )
    }
}

@Composable
private fun SearchBox(value: String, onChange: (String) -> Unit, modifier: Modifier = Modifier) {
    val cc = circuitColors
    BasicTextField(
        value = value,
        onValueChange = onChange,
        singleLine = true,
        textStyle = MaterialTheme.typography.bodyLarge.copy(color = cc.ink, textDirection = TextDirection.Content),
        cursorBrush = SolidColor(cc.accent),
        keyboardOptions = KeyboardOptions(imeAction = ImeAction.Search),
        modifier = modifier.fillMaxWidth(),
        decorationBox = { inner ->
            Row(
                Modifier.fillMaxWidth().heightIn(min = 48.dp).clip(RoundedCornerShape(24.dp))
                    .background(MaterialTheme.colorScheme.surfaceContainerHigh).padding(horizontal = 14.dp),
                verticalAlignment = Alignment.CenterVertically
            ) {
                Icon(Icons.Outlined.Search, contentDescription = null, tint = cc.inkSoft, modifier = Modifier.size(20.dp))
                Box(Modifier.weight(1f).padding(start = 12.dp)) {
                    if (value.isEmpty()) Text("Search what Dana did", style = MaterialTheme.typography.bodyLarge, color = cc.mute)
                    // The field fills its box, so typed Hebrew starts at the right.
                    androidx.compose.foundation.layout.Box(Modifier.fillMaxWidth(), propagateMinConstraints = true) { inner() }
                }
            }
        }
    )
}

