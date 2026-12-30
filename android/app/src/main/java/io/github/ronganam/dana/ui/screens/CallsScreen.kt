package io.github.ronganam.dana.ui.screens

import android.net.Uri
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.Add
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.unit.dp
import io.github.ronganam.dana.data.models.PhoneCall
import io.github.ronganam.dana.ui.components.circuit.HeaderAction
import io.github.ronganam.dana.ui.components.circuit.LocalPageBack
import io.github.ronganam.dana.ui.components.circuit.PageHeader
import io.github.ronganam.dana.ui.screens.calls.*
import io.github.ronganam.dana.ui.shell.Destination
import io.github.ronganam.dana.ui.shell.LocalShellLayout
import io.github.ronganam.dana.ui.shell.ShellLayout
import io.github.ronganam.dana.ui.viewmodels.MainViewModel
import io.github.ronganam.dana.ui.viewmodels.Place

/**
 * What the Calls panes share: the search, the label filter, the open call,
 * the dialogs and sheets, and the player. Saveable, so folding / unfolding
 * keeps your place.
 */
class CallsUi internal constructor(
    query: MutableState<String>,
    selected: MutableState<String?>,
    detailOpen: MutableState<Boolean>,
    reanalyze: MutableState<String?>,
    delete: MutableState<String?>,
    upload: MutableState<Boolean>,
    labelFilter: MutableState<String?>,
    showQuick: MutableState<Boolean>,
    labelEdit: MutableState<String?>,
    val player: CallAudioPlayer
) {
    var query by query
    var selectedId by selected
    var detailOpen by detailOpen
    var reanalyzeId by reanalyze
    var deleteId by delete
    var showUpload by upload
    var labelFilter by labelFilter
    var showQuick by showQuick
    var labelEditId by labelEdit
}

@Composable
private fun rememberCallsUi(viewModel: MainViewModel): CallsUi {
    val context = LocalContext.current
    val server = viewModel.serverConfig
    val player = remember(server) { CallAudioPlayer(context, server.url, server.token) }
    DisposableEffect(player) { onDispose { player.stop() } }
    val query = rememberSaveable { mutableStateOf("") }
    val selected = rememberSaveable { mutableStateOf<String?>(null) }
    val open = rememberSaveable { mutableStateOf(false) }
    val reanalyze = rememberSaveable { mutableStateOf<String?>(null) }
    val delete = rememberSaveable { mutableStateOf<String?>(null) }
    val upload = rememberSaveable { mutableStateOf(false) }
    val labelFilter = rememberSaveable { mutableStateOf<String?>(null) }
    val showQuick = rememberSaveable { mutableStateOf(false) }
    val labelEdit = rememberSaveable { mutableStateOf<String?>(null) }
    return remember(player) { CallsUi(query, selected, open, reanalyze, delete, upload, labelFilter, showQuick, labelEdit, player) }
}

/** The calls on screen after the search, the label filter and "quick calls". */
private fun visibleCalls(calls: List<PhoneCall>, ui: CallsUi): List<PhoneCall> {
    val base = calls
        .filter { ui.showQuick || it.importance != "low" || it.pendingSuggestions > 0 }
        .filter { c -> ui.labelFilter == null || c.labels.any { it.id == ui.labelFilter } }
    val q = ui.query
    return if (q.isBlank()) base
    else base.filter { c ->
        c.caller.contains(q, true) || c.receiver.contains(q, true) ||
            (c.title ?: "").contains(q, true) ||
            (c.summary ?: "").contains(q, true)
    }
}

/**
 * Calls (Library → Calls) on the shell's panes: unfolded, the day-grouped list
 * in the list pane and the open call in the stage (the newest when nothing
 * is open); on the cover the list, and a call over it with a back arrow.
 * The header's one action adds a recording.
 */
@Composable
fun rememberCallsDestination(viewModel: MainViewModel): Destination {
    val ui = rememberCallsUi(viewModel)
    val stacked = LocalShellLayout.current == ShellLayout.STACKED
    val calls by viewModel.callsController.calls.collectAsState()
    LaunchedEffect(Unit) { viewModel.callsController.fetchCalls() }

    // Opened from the Debrief / a task's call link: open that call.
    val focusCallId by viewModel.focusCallId.collectAsState()
    LaunchedEffect(focusCallId, calls) {
        val id = focusCallId ?: return@LaunchedEffect
        if (calls.any { it.id == id }) {
            ui.query = ""; ui.labelFilter = null; ui.showQuick = true
            ui.selectedId = id
            ui.detailOpen = true
            viewModel.consumeFocusCall()
        }
    }
    // Unfolded keeps a call open (newest first); the cover only drops one that vanished.
    val ordered = remember(calls, ui.query, ui.labelFilter, ui.showQuick) {
        groupCallsByDay(visibleCalls(calls, ui)).flatMap { d -> d.calls.map { it.id } }
    }
    LaunchedEffect(ordered, stacked) {
        if (ui.selectedId != null && ui.selectedId !in ordered) ui.selectedId = if (stacked) null else ordered.firstOrNull()
        else if (ui.selectedId == null && !stacked) ui.selectedId = ordered.firstOrNull()
    }
    val selected = calls.find { it.id == ui.selectedId }
    val picked = stacked && ui.detailOpen && selected != null
    // What Dana sees when asked from here: the call whose detail is on screen.
    val viewing = if (stacked && !picked) null else selected?.id
    LaunchedEffect(viewing) { viewModel.callsController.setViewing(viewing) }
    DisposableEffect(Unit) { onDispose { viewModel.callsController.setViewing(null) } }

    val close = { ui.player.stop(); ui.detailOpen = false }
    return Destination(
        place = Place.LIBRARY,
        picked = picked,
        onBack = close,
        list = { CallsListPane(viewModel, ui, onBack = LocalPageBack.current, stacked = stacked) },
        stage = { CallStage(viewModel, ui, onBack = if (stacked) close else null) }
    )
}

/** The list pane: the page header (back to Library, + adds a recording), the list, and the sheets and dialogs. */
@OptIn(ExperimentalMaterial3Api::class)
@Composable
private fun CallsListPane(viewModel: MainViewModel, ui: CallsUi, onBack: (() -> Unit)?, stacked: Boolean) {
    val context = LocalContext.current
    val calls by viewModel.callsController.calls.collectAsState()
    val listState by viewModel.callsController.listState.collectAsState()
    val days = remember(calls, ui.query, ui.labelFilter, ui.showQuick) { groupCallsByDay(visibleCalls(calls, ui)) }
    val todayCount = remember(calls) { countCallsToday(calls) }
    val usedLabels = remember(calls) {
        calls.flatMap { it.labels }.groupingBy { it.id }.eachCount().entries
            .sortedByDescending { it.value }
            .mapNotNull { e -> calls.firstNotNullOfOrNull { c -> c.labels.firstOrNull { it.id == e.key } } }
    }
    val hiddenQuick = remember(calls) { calls.count { it.importance == "low" } }

    Column(Modifier.fillMaxSize()) {
        PageHeader(
            "Calls",
            onBack = onBack,
            supporting = if (calls.isEmpty()) null else "${calls.size} recorded" + if (todayCount > 0) " · $todayCount today" else "",
            actions = { HeaderAction(Icons.Filled.Add, "Add a recording", onClick = { ui.showUpload = true }) }
        )
        CallListPane(
            days = days,
            selectedId = if (stacked) null else ui.selectedId,
            playingId = ui.player.currentPlayingCallId.value,
            query = ui.query,
            onQueryChange = { ui.query = it },
            state = listState,
            onRetry = viewModel.callsController::fetchCalls,
            onSelect = { call ->
                if (call.id != ui.selectedId) ui.player.stop()
                ui.selectedId = call.id
                ui.detailOpen = true
            },
            onUpload = { ui.showUpload = true },
            labels = usedLabels,
            labelFilter = ui.labelFilter,
            onLabelFilter = { ui.labelFilter = it },
            hiddenQuick = hiddenQuick,
            showQuick = ui.showQuick,
            onToggleQuick = { ui.showQuick = !ui.showQuick }
        )
    }

    // ---- Sheets ----
    val audioPicker = rememberLauncherForActivityResult(ActivityResultContracts.GetContent()) { uri: Uri? ->
        uri?.let { viewModel.callsController.showUploadForm(it, getDisplayName(context, it), context) }
    }
    val uploadFormState by viewModel.callsController.uploadFormState.collectAsState()
    val recordingSelectionList by viewModel.callsController.recordingSelectionList.collectAsState()
    val isScanning by viewModel.callsController.isScanningRecordings.collectAsState()
    if (ui.showUpload) ModalBottomSheet(
        onDismissRequest = { ui.showUpload = false },
        containerColor = MaterialTheme.colorScheme.surfaceContainerLow,
        shape = RoundedCornerShape(topStart = 28.dp, topEnd = 28.dp)
    ) {
        UploadOptionsSheet(
            onPickFile = { ui.showUpload = false; audioPicker.launch("audio/*") },
            onSelectRecording = { ui.showUpload = false; viewModel.callsController.startRecordingSelection(context) }
        )
    }
    recordingSelectionList?.let { recordings ->
        ModalBottomSheet(
            onDismissRequest = { viewModel.callsController.clearRecordingSelection() },
            containerColor = MaterialTheme.colorScheme.surfaceContainerLow,
            shape = RoundedCornerShape(topStart = 28.dp, topEnd = 28.dp)
        ) {
            RecordingSelectionSheet(
                recordings = recordings,
                isScanning = isScanning,
                onSelect = { pending ->
                    viewModel.callsController.showUploadFormForRecording(pending)
                    viewModel.callsController.clearRecordingSelection()
                }
            )
        }
    }
    uploadFormState?.let { formState ->
        ModalBottomSheet(
            onDismissRequest = { viewModel.callsController.dismissUploadForm() },
            containerColor = MaterialTheme.colorScheme.surfaceContainerLow,
            shape = RoundedCornerShape(topStart = 28.dp, topEnd = 28.dp)
        ) {
            UploadFormSheet(
                formState = formState,
                onCallerChange = { viewModel.callsController.updateUploadField(caller = it) },
                onReceiverChange = { viewModel.callsController.updateUploadField(receiver = it) },
                onTimestampChange = { viewModel.callsController.updateUploadField(timestamp = it) },
                onInstructionsChange = { viewModel.callsController.updateUploadField(instructions = it) },
                onSubmit = { viewModel.callsController.submitUploadForm(context) },
                onDismiss = { viewModel.callsController.dismissUploadForm() }
            )
        }
    }
}

/** The open call (the stage): its header on the cover, then the call; nothing open says so in a line. */
@Composable
private fun CallStage(viewModel: MainViewModel, ui: CallsUi, onBack: (() -> Unit)?) {
    val context = LocalContext.current
    val calls by viewModel.callsController.calls.collectAsState()
    val suggestions by viewModel.callsController.suggestions.collectAsState()
    val busySuggestions by viewModel.callsController.busySuggestionIds.collectAsState()
    val transcript by viewModel.callsController.transcript.collectAsState()
    val call = calls.find { it.id == ui.selectedId }
    // Asked again when its analysis finishes.
    LaunchedEffect(call?.id, call?.status) { call?.let { viewModel.callsController.loadTranscript(it.id) } }
    // The dialogs open from the call's ⋯, so they live with the call.
    CallDialogs(viewModel, ui, calls, stacked = onBack != null)
    Column(Modifier.fillMaxSize()) {
        if (onBack != null) PageHeader(call?.contactName ?: "Call", onBack = onBack)
        if (call == null) PickACall()
        else CallDetailPane(
            call = call,
            transcript = transcript?.takeIf { it.callId == call.id },
            onRetryTranscript = { viewModel.callsController.loadTranscript(call.id) },
            player = ui.player,
            showPlayer = true,
            showKeyPoints = true,
            onReanalyze = { ui.reanalyzeId = call.id },
            onDelete = { ui.deleteId = call.id },
            suggestions = suggestions.filter { it.callId == call.id },
            busySuggestions = busySuggestions,
            onAccept = { viewModel.acceptSuggestion(it) },
            onDismiss = { viewModel.callsController.dismissSuggestion(it) },
            onAskSuggestion = { viewModel.openContextChat("suggestion", it.id) },
            onEditLabels = { ui.labelEditId = call.id },
            onOpenDebrief = { io.github.ronganam.dana.CallDebriefActivity.open(context, call.id) },
            onAsk = { viewModel.openContextChat("call", call.id) },
            onNameVoices = { viewModel.callsController.reanalyzeCall(call.id, null) }
        )
    }
}

@Composable
private fun CallDialogs(viewModel: MainViewModel, ui: CallsUi, calls: List<PhoneCall>, stacked: Boolean) {
    val labelCatalog by viewModel.callsController.labelCatalog.collectAsState()
    ui.reanalyzeId?.let { id ->
        calls.find { it.id == id }?.let { call ->
            ReanalyzeDialog(
                call = call,
                onDismiss = { ui.reanalyzeId = null },
                onReanalyze = { instructions ->
                    viewModel.callsController.reanalyzeCall(call.id, instructions)
                    ui.reanalyzeId = null
                }
            )
        } ?: run { ui.reanalyzeId = null }
    }
    ui.labelEditId?.let { id ->
        calls.find { it.id == id }?.let { call ->
            LaunchedEffect(Unit) { if (labelCatalog.isEmpty()) viewModel.callsController.fetchLabelCatalog() }
            io.github.ronganam.dana.LabelEditorDialog(
                catalog = labelCatalog,
                selected = call.labels.map { it.id },
                onDismiss = { ui.labelEditId = null },
                onSave = { viewModel.callsController.updateCallLabels(call.id, it); ui.labelEditId = null }
            )
        } ?: run { ui.labelEditId = null }
    }
    ui.deleteId?.let { id ->
        DeleteCallConfirmDialog(
            onConfirm = {
                if (ui.selectedId == id) ui.player.stop()
                viewModel.callsController.deleteCall(id)
                ui.deleteId = null
                if (stacked) ui.detailOpen = false
            },
            onDismiss = { ui.deleteId = null }
        )
    }
}
