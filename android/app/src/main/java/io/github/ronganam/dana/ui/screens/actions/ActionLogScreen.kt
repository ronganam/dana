package io.github.ronganam.dana.ui.screens.actions

import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.BasicTextField
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.filled.ArrowBack
import androidx.compose.material.icons.outlined.Search
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.*
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.SolidColor
import androidx.compose.ui.text.input.ImeAction
import androidx.compose.ui.text.style.TextDirection
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import io.github.ronganam.dana.data.models.ActionLogEntry
import io.github.ronganam.dana.ui.components.ActionPill
import io.github.ronganam.dana.ui.components.InkButton
import io.github.ronganam.dana.ui.components.InkChoice
import io.github.ronganam.dana.ui.components.MenuEntry
import io.github.ronganam.dana.ui.components.MetaLabel
import io.github.ronganam.dana.ui.components.OverflowMenu
import io.github.ronganam.dana.ui.components.circuit.PageHeader
import io.github.ronganam.dana.ui.components.circuit.CircuitNode
import io.github.ronganam.dana.ui.components.circuit.LocalNodeSurface
import io.github.ronganam.dana.ui.components.circuit.NodeShape
import io.github.ronganam.dana.ui.components.circuit.NodeSize
import io.github.ronganam.dana.ui.components.circuit.NodeState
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
 * newest first, by day. The views (All, On its own, Approvals, Didn't
 * work), a search, and per row: a node in the outcome's colour, the title,
 * one line (why · what came of it · the time), Undo while it still works,
 * and ⋯ with the details or only rows with the same why. "Show older" pages
 * back; the header's ⋯ changes how long it is kept, for those who may.
 */
@Composable
fun ActionLogScreen(viewModel: MainViewModel, onBack: (() -> Unit)?) {
    val c = viewModel.actionLogController
    val s by c.state.collectAsState()
    LaunchedEffect(Unit) { c.fetch() }
    val today = remember { LocalDate.now() }

    Column(Modifier.fillMaxSize()) {
        PageHeader(
            "What Dana did", onBack,
            supporting = "Kept ${ActionLogText.keepText(s.retentionDays)}",
            actions = if (s.canChangeRetention) ({
                OverflowMenu(
                    ActionLogText.KEEP.map { d -> MenuEntry((if (d == s.retentionDays) "✓ " else "") + "Keep ${ActionLogText.keepText(d)}") { c.setRetention(d) } },
                    label = "How long it is kept"
                )
            }) else null
        )
        Row(
            Modifier.fillMaxWidth().horizontalScroll(rememberScrollState()).padding(horizontal = 16.dp, vertical = 4.dp),
            horizontalArrangement = Arrangement.spacedBy(8.dp)
        ) {
            ActionView.entries.forEach { v -> InkChoice(v.label, selected = v == s.view && s.why == null) { c.setView(v) } }
            s.why?.let { w -> InkChoice("Only ${ActionLogText.WHY_WORDS[w] ?: w}  ×", selected = true) { c.setWhy(null) } }
        }
        SearchBox(s.query, onChange = c::setQuery, modifier = Modifier.padding(horizontal = 16.dp, vertical = 8.dp))

        val entries = s.entries
        when {
            entries == null -> Text("Looking…", style = MaterialTheme.typography.bodyMedium, color = MaterialTheme.colorScheme.onSurfaceVariant,
                modifier = Modifier.padding(16.dp))
            entries.isEmpty() && s.failed -> QuietEmptyState("Can't reach Dana.", "What Dana did shows here once the server answers.", actionLabel = "Try again", onAction = { c.fetch() })
            entries.isEmpty() -> QuietEmptyState(
                if (s.filtered) "Nothing here." else "Nothing yet.",
                if (s.filtered) "Nothing matches this view. Try All, or other words."
                else "What Dana does on its own — a watch's action, a reminder's trigger, a learned phrase — and every approval you give show up here.",
                hue = hues.sky
            )
            else -> LazyColumn(Modifier.fillMaxSize(), contentPadding = PaddingValues(start = 16.dp, end = 16.dp, top = 8.dp, bottom = 32.dp)) {
                ActionLogText.days(entries, today).forEach { (day, rows) ->
                    item(key = "d_$day") { SectionHeader(day, Modifier.padding(top = 16.dp)) }
                    rows.forEachIndexed { i, e ->
                        item(key = e.id) {
                            EntryRow(
                                e, i, rows.size, undone = e.id in s.undone,
                                onUndo = { c.undo(e) },
                                onOnlyWhy = { c.setWhy(e.why.kind) }
                            )
                            if (i < rows.lastIndex) Spacer(Modifier.height(2.dp))
                        }
                    }
                }
                if (s.next != null) item(key = "older") {
                    Box(Modifier.fillMaxWidth().padding(top = 16.dp), contentAlignment = Alignment.Center) {
                        InkButton(if (s.loadingMore) "Loading…" else "Show older", enabled = !s.loadingMore) { c.more() }
                    }
                }
            }
        }
    }
}

@Composable
private fun EntryRow(e: ActionLogEntry, index: Int, count: Int, undone: Boolean, onUndo: () -> Unit, onOnlyWhy: () -> Unit) {
    val cc = circuitColors
    var open by rememberSaveable(e.id) { mutableStateOf(false) }
    val surface = MaterialTheme.colorScheme.surfaceContainerLow
    Box(Modifier.fillMaxWidth().clip(groupItemShape(index, count)).background(surface).clickable { open = !open }) {
        CompositionLocalProvider(LocalNodeSurface provides surface) {
            Column(Modifier.fillMaxWidth().padding(start = 16.dp, end = 4.dp, top = 12.dp, bottom = 12.dp)) {
                Row(verticalAlignment = Alignment.Top) {
                    Box(Modifier.width(32.dp).padding(top = 2.dp), contentAlignment = Alignment.Center) { OutcomeNode(e) }
                    Spacer(Modifier.width(12.dp))
                    Column(Modifier.weight(1f)) {
                        Text(e.title, style = MaterialTheme.typography.titleMedium.byScript(e.title), color = cc.ink, maxLines = if (open) 6 else 2,
                            overflow = TextOverflow.Ellipsis, modifier = Modifier.fillMaxWidth())
                        Text(ActionLogText.meta(e), style = MaterialTheme.typography.bodyMedium, color = cc.inkSoft, maxLines = 2, overflow = TextOverflow.Ellipsis)
                    }
                    Spacer(Modifier.width(8.dp))
                    val u = e.undo
                    if (u != null && !undone) ActionPill("Undo", Modifier.padding(top = 2.dp), onClick = onUndo)
                    OverflowMenu(
                        listOf(
                            MenuEntry(if (open) "Hide the details" else "Details") { open = !open },
                            MenuEntry("Only ${ActionLogText.WHY_WORDS[e.why.kind]?.lowercase() ?: "rows like this"}", onOnlyWhy)
                        ),
                        label = "Row actions"
                    )
                }
                if (open) Column(Modifier.padding(start = 44.dp, end = 12.dp, top = 8.dp), verticalArrangement = Arrangement.spacedBy(6.dp)) {
                    e.detail?.takeIf { it.isNotBlank() }?.let { Fact("What", it) }
                    ActionLogText.result(e)?.let { Fact("Result", it) }
                    e.tool?.let { Fact("Tool", it) }
                    if (undone) Fact("Undo", "Undone")
                }
            }
        }
    }
}

/** RoundedSquare = an action (done tonal, failed rose); a Circle = an approval (approved tonal, denied rose, asked warm, unanswered dashed). */
@Composable
private fun OutcomeNode(e: ActionLogEntry) {
    val cc = circuitColors
    val shape = if (e.kind == "approval") NodeShape.Circle else NodeShape.RoundedSquare
    when (e.outcome) {
        "done", "approved" -> CircuitNode(shape, NodeState.Done, size = NodeSize.Leading)
        "failed", "denied" -> CircuitNode(shape, NodeState.Idle, size = NodeSize.Leading, strokeColor = hues.rose)
        "asked" -> CircuitNode(shape, NodeState.Idle, size = NodeSize.Leading, strokeColor = cc.warm)
        else -> CircuitNode(shape, NodeState.Paused, size = NodeSize.Leading)
    }
}

@Composable
private fun Fact(label: String, value: String) {
    Column {
        MetaLabel(label)
        Text(value, style = MaterialTheme.typography.bodyMedium.byScript(value), color = circuitColors.ink, modifier = Modifier.fillMaxWidth())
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

