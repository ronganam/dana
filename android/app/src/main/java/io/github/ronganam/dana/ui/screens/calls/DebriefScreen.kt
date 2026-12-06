package io.github.ronganam.dana.ui.screens.calls

import androidx.compose.foundation.background
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.filled.KeyboardArrowRight
import androidx.compose.material.icons.automirrored.outlined.Chat
import androidx.compose.material.icons.outlined.CheckCircle
import androidx.compose.material.icons.outlined.ErrorOutline
import androidx.compose.material.icons.outlined.Event
import androidx.compose.material.icons.outlined.GraphicEq
import androidx.compose.material.icons.outlined.Info
import androidx.compose.material.icons.outlined.Lock
import androidx.compose.material.icons.outlined.NotificationsNone
import androidx.compose.material.icons.outlined.Payments
import androidx.compose.material.icons.outlined.Person
import androidx.compose.material.icons.outlined.Phone
import androidx.compose.material.icons.outlined.Place
import androidx.compose.material.icons.outlined.Sell
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import io.github.ronganam.dana.DebriefViewModel
import io.github.ronganam.dana.LabelEditorDialog
import io.github.ronganam.dana.data.models.CallSuggestion
import io.github.ronganam.dana.ui.components.MenuEntry
import io.github.ronganam.dana.ui.components.OverflowMenu
import io.github.ronganam.dana.ui.components.SuggestionEditSheet
import io.github.ronganam.dana.ui.components.content
import io.github.ronganam.dana.ui.components.friendlyDate
import io.github.ronganam.dana.ui.components.initialsOf
import io.github.ronganam.dana.ui.components.circuit.GroupRow
import io.github.ronganam.dana.ui.components.circuit.GroupedSection
import io.github.ronganam.dana.ui.components.circuit.PageHeader
import io.github.ronganam.dana.ui.screens.now.IconCircle
import io.github.ronganam.dana.ui.screens.people.PersonAvatar
import io.github.ronganam.dana.ui.theme.circuitColors

/**
 * The post-call summary (the Debrief, `CallDebriefActivity`), on the shared
 * parts: a [PageHeader] (back closes it; the call's title, who · when · how
 * long under it; ⋯ for labels and the transcript), then named sections of
 * joined rows: Needs you (the waiting suggestions on the warm surface, one
 * tonal verb and ⋯ each), Summary (the paragraph and its labels in words),
 * Key facts, Reminders from this call, People, Handled (resolved
 * suggestions stay listed) and Recording. One filled action at the bottom:
 * Done; Ask Dana beside it is tonal.
 */
@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun DebriefScreen(
    vm: DebriefViewModel,
    onClose: () -> Unit,
    onAsk: (kind: String, id: String) -> Unit,
    onOpenCall: (String) -> Unit
) {
    val c = circuitColors
    val detail by vm.detail.collectAsState()
    val error by vm.error.collectAsState()
    val busy by vm.busy.collectAsState()
    val catalog by vm.labelCatalog.collectAsState()
    val groups by vm.groups.collectAsState()
    val toast by vm.toast.collectAsState()
    val snackbar = remember { SnackbarHostState() }
    var editing by remember { mutableStateOf<CallSuggestion?>(null) }
    var editingLabels by rememberSaveable { mutableStateOf(false) }

    LaunchedEffect(toast) {
        toast?.let { snackbar.showSnackbar(it); vm.consumeToast() }
    }

    val call = detail?.call
    val who = call?.let { if (it.caller == "Me") it.receiver else it.caller }
    Scaffold(
        containerColor = MaterialTheme.colorScheme.background,
        snackbarHost = { SnackbarHost(snackbar) },
        topBar = {
            PageHeader(
                call?.title?.takeIf { it.isNotBlank() } ?: who ?: "Call",
                onBack = onClose,
                modifier = Modifier.statusBarsPadding(),
                supporting = call?.let {
                    buildString {
                        if (!it.title.isNullOrBlank() && !who.isNullOrBlank()) append(io.github.ronganam.dana.ui.components.isolate(who)).append(" · ")
                        append(it.fullDateLabel())
                        if (it.durationSeconds > 0) append(" · ").append(formatDuration(it.durationSeconds))
                    }
                },
                actions = if (call == null) null else {
                    {
                        OverflowMenu(listOf(
                            MenuEntry("Edit labels") { editingLabels = true },
                            MenuEntry("Transcript and recording") { onOpenCall(call.id) }
                        ), label = "More for this call")
                    }
                }
            )
        },
        bottomBar = {
            if (call != null) Column(
                Modifier.fillMaxWidth().background(MaterialTheme.colorScheme.background).navigationBarsPadding(),
                horizontalAlignment = Alignment.CenterHorizontally
            ) {
                Row(Modifier.widthIn(max = 720.dp).fillMaxWidth().padding(horizontal = 16.dp, vertical = 12.dp), horizontalArrangement = Arrangement.spacedBy(12.dp)) {
                    FilledTonalButton(onClick = { onAsk("call", call.id) }, modifier = Modifier.weight(1f).heightIn(min = 48.dp)) {
                        Icon(Icons.AutoMirrored.Outlined.Chat, contentDescription = null, modifier = Modifier.size(18.dp))
                        Spacer(Modifier.width(8.dp))
                        Text("Ask Dana")
                    }
                    Button(onClick = onClose, modifier = Modifier.weight(1f).heightIn(min = 48.dp)) { Text("Done") }
                }
            }
        }
    ) { padding ->
        when {
            call == null && error != null -> Column(Modifier.padding(padding).padding(16.dp)) {
                GroupedSection {
                    item { GroupRow("Couldn't load this call", subtitle = error, subtitleLines = 3, leading = { IconCircle(Icons.Outlined.ErrorOutline, MaterialTheme.colorScheme.error) }) }
                }
            }
            call == null -> Box(Modifier.padding(padding).fillMaxSize(), contentAlignment = Alignment.Center) {
                CircularProgressIndicator()
            }
            else -> Box(Modifier.padding(padding).fillMaxSize(), contentAlignment = Alignment.TopCenter) {
                val all = detail?.suggestions.orEmpty()
                val pending = all.filter { it.status == "pending" }
                val handled = all.filter { it.status != "pending" }
                val tasks = detail?.tasks.orEmpty()
                LazyColumn(
                    // A readable measure on the unfolded screen; full width on the cover.
                    Modifier.widthIn(max = 720.dp).fillMaxSize(),
                    contentPadding = PaddingValues(start = 16.dp, end = 16.dp, top = 8.dp, bottom = 24.dp),
                    verticalArrangement = Arrangement.spacedBy(24.dp)
                ) {
                    if (call.status == "processing" || call.status == "failed" || call.securityAlert != null) item(key = "state") {
                        GroupedSection {
                            if (call.status == "processing") item {
                                Column {
                                    GroupRow(
                                        "Analysing",
                                        subtitle = "Transcribing and pulling out what matters. This page updates by itself.",
                                        subtitleLines = 2,
                                        leading = { IconCircle(Icons.Outlined.GraphicEq, c.accent) }
                                    )
                                    LinearProgressIndicator(Modifier.fillMaxWidth().padding(start = 16.dp, end = 16.dp, bottom = 12.dp))
                                }
                            }
                            if (call.status == "failed") item {
                                GroupRow(
                                    "Couldn't analyse it",
                                    subtitle = call.error ?: "This recording couldn't be analysed.",
                                    subtitleLines = 3,
                                    leading = { IconCircle(Icons.Outlined.ErrorOutline, MaterialTheme.colorScheme.error) }
                                )
                            }
                            call.securityAlert?.let { alert ->
                                item(color = c.warmSurface) {
                                    GroupRow("Be careful", subtitle = alert, subtitleLines = 4, leading = { IconCircle(Icons.Outlined.Lock, c.warm) })
                                }
                            }
                        }
                    }
                    if (pending.isNotEmpty()) item(key = "needs") {
                        GroupedSection(title = "Needs you", meta = pending.size.toString(), metaColor = c.warm) {
                            pending.forEach { s ->
                                item(key = s.id, color = c.warmSurface) {
                                    CallSuggestionRow(
                                        s = s,
                                        busy = s.id in busy,
                                        onAccept = { vm.accept(s) },
                                        onAsk = { onAsk("suggestion", s.id) },
                                        onDismiss = { vm.dismiss(s) },
                                        onEdit = { editing = s }
                                    )
                                }
                            }
                        }
                    }
                    if (!call.summary.isNullOrBlank() && call.status != "processing") item(key = "summary") {
                        GroupedSection(title = "Summary") {
                            item {
                                Text(
                                    parseMarkdownToAnnotatedString(call.summary),
                                    style = MaterialTheme.typography.bodyLarge.copy(lineHeight = 24.sp).content(),
                                    color = c.ink,
                                    modifier = Modifier.fillMaxWidth().padding(horizontal = 16.dp, vertical = 16.dp)
                                )
                            }
                            item {
                                GroupRow(
                                    call.labels.joinToString(" · ") { it.name }.ifBlank { "No labels" },
                                    subtitle = "Labels",
                                    leading = { IconCircle(Icons.Outlined.Sell, c.accent) },
                                    trailing = { TextButton(onClick = { editingLabels = true }) { Text("Edit") } }
                                )
                            }
                        }
                    }
                    if (call.keyFacts.isNotEmpty()) item(key = "facts") {
                        GroupedSection(title = "Key facts") {
                            call.keyFacts.forEach { f ->
                                item { GroupRow(f.text, titleLines = 2, leading = { IconCircle(factIcon(f.kind), c.accent) }) }
                            }
                        }
                    }
                    if (tasks.isNotEmpty()) item(key = "tasks") {
                        GroupedSection(title = "Reminders from this call") {
                            tasks.forEach { t ->
                                val done = t.status == "completed"
                                item(key = t.id.ifBlank { null }) {
                                    GroupRow(
                                        t.title,
                                        subtitle = listOfNotNull(if (done) "Done" else "Open", t.dueDate?.let { friendlyDate(it) ?: it }).joinToString(" · "),
                                        titleColor = if (done) c.inkSoft else c.ink,
                                        leading = { IconCircle(if (done) Icons.Outlined.CheckCircle else Icons.Outlined.NotificationsNone, c.accent) }
                                    )
                                }
                            }
                        }
                    }
                    if (call.participants.isNotEmpty()) item(key = "people") {
                        GroupedSection(title = "People") {
                            call.participants.forEach { p ->
                                item { GroupRow(p.name, subtitle = p.role.ifBlank { null }, leading = { PersonAvatar(p.name, initialsOf(p.name), size = 40.dp) }) }
                            }
                        }
                    }
                    if (handled.isNotEmpty()) item(key = "handled") {
                        GroupedSection(title = "Handled", meta = handled.size.toString()) {
                            handled.forEach { s ->
                                item(key = s.id) {
                                    CallSuggestionRow(s = s, busy = false, onAccept = {}, onAsk = { onAsk("suggestion", s.id) }, onDismiss = {})
                                }
                            }
                        }
                    }
                    item(key = "recording") {
                        GroupedSection(title = "Recording") {
                            item {
                                GroupRow(
                                    "Transcript and recording",
                                    subtitle = if (call.durationSeconds > 0) "${formatDuration(call.durationSeconds)} · the whole conversation" else "The whole conversation",
                                    leading = { IconCircle(Icons.Outlined.GraphicEq, c.accent) },
                                    trailing = { Icon(Icons.AutoMirrored.Filled.KeyboardArrowRight, contentDescription = null, tint = c.inkSoft) },
                                    onClick = { onOpenCall(call.id) }
                                )
                            }
                        }
                    }
                }
            }
        }
    }

    editing?.let { s ->
        ModalBottomSheet(onDismissRequest = { editing = null }, containerColor = MaterialTheme.colorScheme.surface) {
            SuggestionEditSheet(
                suggestion = s,
                groups = groups,
                onCreate = { overrides -> vm.accept(s, overrides); editing = null },
                onAsk = { editing = null; onAsk("suggestion", s.id) },
                onCancel = { editing = null }
            )
        }
    }
    if (editingLabels && call != null) {
        LabelEditorDialog(
            catalog = catalog,
            selected = call.labels.map { it.id },
            onDismiss = { editingLabels = false },
            onSave = { vm.setLabels(it); editingLabels = false }
        )
    }
}

/** A key fact's kind as its row's icon. */
private fun factIcon(kind: String): ImageVector = when (kind) {
    "money" -> Icons.Outlined.Payments
    "date" -> Icons.Outlined.Event
    "address" -> Icons.Outlined.Place
    "phone" -> Icons.Outlined.Phone
    "person" -> Icons.Outlined.Person
    else -> Icons.Outlined.Info
}
