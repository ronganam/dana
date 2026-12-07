package io.github.ronganam.dana.ui.shell.destinations

import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.outlined.ViewAgenda
import androidx.compose.material.icons.outlined.ViewKanban
import androidx.compose.ui.graphics.vector.ImageVector
import io.github.ronganam.dana.ui.shell.DayView
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.*
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.platform.LocalContext
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.automirrored.outlined.KeyboardArrowRight
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.unit.dp
import io.github.ronganam.dana.data.models.Task
import io.github.ronganam.dana.ui.screens.reminders.ReminderBoard
import io.github.ronganam.dana.ui.screens.reminders.ReminderEditor
import io.github.ronganam.dana.ui.screens.reminders.ReminderListPane
import io.github.ronganam.dana.ui.screens.reminders.isOpen
import io.github.ronganam.dana.ui.screens.reminders.momentSections
import io.github.ronganam.dana.ui.shell.Destination
import io.github.ronganam.dana.ui.shell.HeaderAsk
import io.github.ronganam.dana.ui.shell.LocalShellLayout
import io.github.ronganam.dana.ui.shell.ShellLayout
import io.github.ronganam.dana.ui.theme.circuitColors
import io.github.ronganam.dana.ui.viewmodels.MainViewModel
import io.github.ronganam.dana.ui.viewmodels.Place
import io.github.ronganam.dana.ui.viewmodels.ThreadContext
import java.time.LocalDateTime

/**
 * Reminders. Folded: the compact day view, then the list by moment; an item
 * drills into its detail (the editor, with its moments, and a back arrow).
 * Unfolded (the day view above the panes): the list beside the detail (the
 * open row lifted in the list), or — Board in the header — the List's groups
 * as columns (~280dp each, sideways scroll when the pane is narrower; drag
 * onto the day or a column to set a moment). Opening an item always shows
 * list | detail. No sheet or dialog: everything is edited on the stage.
 */
@Composable
fun rememberRemindersDestination(viewModel: MainViewModel): Destination {
    val shell = viewModel.shellController
    val tc = viewModel.tasksController
    val pick by shell.reminder.collectAsState()
    val tasks by tc.tasks.collectAsState()
    val loading by tc.isLoadingTasks.collectAsState()
    val layout = LocalShellLayout.current
    val wide = layout != ShellLayout.STACKED
    // The List by default: the board is a choice for wide panes (its columns need ~280dp each).
    var boardMode by rememberSaveable { mutableStateOf(false) }
    val board = wide && boardMode && pick?.auto != false

    LaunchedEffect(Unit) { if (tc.zoneItems.value.isEmpty()) tc.fetchZones() }

    // Fresh on coming back: reminders added on the web or by Dana show without a relaunch (pull refreshes too).
    val lifecycle = androidx.lifecycle.compose.LocalLifecycleOwner.current.lifecycle
    DisposableEffect(lifecycle) {
        val obs = androidx.lifecycle.LifecycleEventObserver { _, e ->
            if (e == androidx.lifecycle.Lifecycle.Event.ON_RESUME) { tc.fetchTasks(); viewModel.dayController.refreshIfStale() }
        }
        lifecycle.addObserver(obs)
        onDispose { lifecycle.removeObserver(obs) }
    }

    // Keep the stage meaningful: show the first open reminder unfolded (list mode), and drop a
    // pick whose reminder is gone (deleted here or elsewhere).
    LaunchedEffect(wide, board, tasks, pick, loading) {
        val current = pick
        if (current != null && tasks.none { it.id == current.id } && !loading && tasks.isNotEmpty()) {
            shell.selectReminder(null)
        } else if (wide && !board && current == null) {
            momentSections(tasks.filter(::isOpen), LocalDateTime.now()).firstOrNull()?.tasks?.firstOrNull()?.let {
                shell.selectReminder(it.id, auto = true)
            }
        } else if (board && current?.auto == true) {
            shell.selectReminder(null)
        }
    }

    // Folded, the conversation button and Ask Dana sit in the header (they scroll with it); unfolded, List | Board does (the rail has the mic).
    val toggle: @Composable () -> Unit = {
        if (wide) ViewToggle(board = boardMode, onBoard = { boardMode = it; if (it) shell.selectReminder(null) })
        else HeaderAsk(viewModel, conversation = true)
    }
    // A row, a day-view dot or a Board card opens the reminder on the stage (folded: drills in).
    val openSheet: (String) -> Unit = { shell.selectReminder(it) }
    val selectedId = if (wide && !board) pick?.id else null

    return Destination(
        place = Place.REMINDERS,
        picked = pick?.auto == false,
        onBack = { shell.selectReminder(null) },
        list = {
            if (board) ReminderBoard(
                viewModel,
                onMoments = openSheet,
                onSuggest = {
                    shell.openThread()
                    viewModel.chatController.sendChatMessage("Suggest a moment for each of my reminders that has none. Ask me before changing them.")
                },
                headerExtra = toggle
            ) else if (wide) ReminderListPane(viewModel, onMoments = openSheet, belowHeader = toggle, selectedId = selectedId)
            // Folded, the day view heads the list (unfolded it sits above the panes).
            else ReminderListPane(viewModel, onMoments = openSheet, headerExtra = toggle, top = {
                DayView(viewModel, onNow = { shell.showToday() }, onOpenReminder = openSheet, compact = true)
            })
        },
        stage = if (board) null else ({ ReminderStage(viewModel, onMoments = openSheet) }),
        wide = board,
        askSlot = false
    )
}

/** List | Board, unfolded: two joined buttons in the header, each with its glyph. */
@Composable
private fun ViewToggle(board: Boolean, onBoard: (Boolean) -> Unit) {
    Row(horizontalArrangement = Arrangement.spacedBy(2.dp)) {
        ToggleHalf("List", Icons.Outlined.ViewAgenda, !board, RoundedCornerShape(topStart = 20.dp, bottomStart = 20.dp, topEnd = 6.dp, bottomEnd = 6.dp)) { onBoard(false) }
        ToggleHalf("Board", Icons.Outlined.ViewKanban, board, RoundedCornerShape(topStart = 6.dp, bottomStart = 6.dp, topEnd = 20.dp, bottomEnd = 20.dp)) { onBoard(true) }
    }
}

@Composable
private fun ToggleHalf(label: String, icon: ImageVector, on: Boolean, shape: RoundedCornerShape, onClick: () -> Unit) {
    val c = circuitColors
    Row(
        Modifier.clip(shape).background(if (on) c.indicator else MaterialTheme.colorScheme.surfaceContainerLow)
            .clickable(role = Role.Tab, onClick = onClick).heightIn(min = 44.dp).padding(horizontal = 14.dp),
        verticalAlignment = Alignment.CenterVertically
    ) {
        Icon(icon, contentDescription = null, tint = if (on) c.onIndicator else c.inkSoft, modifier = Modifier.padding(end = 6.dp).size(18.dp))
        Text(label, style = MaterialTheme.typography.labelLarge, color = if (on) c.onIndicator else c.ink)
    }
}

@Composable
private fun ReminderStage(viewModel: MainViewModel, onMoments: (String) -> Unit) {
    val shell = viewModel.shellController
    val tc = viewModel.tasksController
    val pick by shell.reminder.collectAsState()
    val tasks by tc.tasks.collectAsState()
    val stacked = LocalShellLayout.current == ShellLayout.STACKED
    val task = tasks.firstOrNull { it.id == pick?.id }

    if (task == null) RemindersNothingPicked(tasks, onOpen = onMoments)
    else OpenReminder(viewModel, task, stacked)
}

@Composable
private fun OpenReminder(viewModel: MainViewModel, task: Task, stacked: Boolean) {
    val shell = viewModel.shellController
    val tc = viewModel.tasksController
    val tasks by tc.tasks.collectAsState()
    val groups by tc.taskGroups.collectAsState()
    val context = LocalContext.current
    // After Done / Delete: back to the list when folded, the next reminder when unfolded.
    fun leave() {
        if (stacked) shell.selectReminder(null)
        else {
            val next = momentSections(tasks.filter { isOpen(it) && it.id != task.id }, LocalDateTime.now()).firstOrNull()?.tasks?.firstOrNull()
            shell.selectReminder(next?.id, auto = true)
        }
    }
    ReminderEditor(
        task = task,
        tasks = tc,
        groups = groups,
        onBack = if (stacked) ({ shell.selectReminder(null) }) else null,
        onDoneChanged = { done ->
            tc.setDone(task.id, done)
            if (done) leave()
        },
        onDeleted = {
            leave()
            tc.deleteWithUndo(task.id)
        },
        onOpenCall = { io.github.ronganam.dana.CallDebriefActivity.open(context, it) },
        onAsk = { shell.openThread(ThreadContext("task", task.id, task.title)) }
    )
}

/**
 * The stage with nothing open: what the day holds (late, today, open) and
 * the next few to open, or "Nothing to remember" when the list is empty.
 */
@Composable
private fun RemindersNothingPicked(tasks: List<Task>, onOpen: (String) -> Unit) {
    val c = circuitColors
    val now by io.github.ronganam.dana.ui.shell.rememberNow()
    val sections = remember(tasks, now) { momentSections(tasks.filter(::isOpen), now) }
    val next = sections.flatMap { s -> s.tasks.map { s.group to it } }.take(4)
    Column(Modifier.fillMaxSize().verticalScroll(androidx.compose.foundation.rememberScrollState())) {
        io.github.ronganam.dana.ui.components.circuit.PageHeader(
            if (next.isEmpty()) "Nothing to remember" else "Pick a reminder", onBack = null,
            supporting = if (next.isEmpty()) "Add one on the left, or tell Dana." else io.github.ronganam.dana.ui.screens.reminders.listSummary(sections)
        )
        if (next.isNotEmpty()) Column(Modifier.padding(horizontal = 16.dp).padding(top = 8.dp)) {
            io.github.ronganam.dana.ui.components.circuit.SectionHeader("Up next")
            io.github.ronganam.dana.ui.components.circuit.GroupedSection {
                next.forEach { (group, t) ->
                    item {
                        Row(
                            Modifier.fillMaxWidth().clickable { onOpen(t.id) }.heightIn(min = 72.dp).padding(horizontal = 16.dp, vertical = 10.dp),
                            verticalAlignment = Alignment.CenterVertically
                        ) {
                            Column(Modifier.weight(1f)) {
                                Text(
                                    t.title,
                                    style = MaterialTheme.typography.titleMedium.copy(textDirection = androidx.compose.ui.text.style.TextDirection.Content),
                                    color = c.ink, maxLines = 1, overflow = androidx.compose.ui.text.style.TextOverflow.Ellipsis
                                )
                                Text(
                                    group.title, style = MaterialTheme.typography.bodyMedium,
                                    color = if (group == io.github.ronganam.dana.ui.screens.reminders.MomentGroup.LATE) c.warm else c.inkSoft
                                )
                            }
                            Icon(androidx.compose.material.icons.Icons.AutoMirrored.Outlined.KeyboardArrowRight, contentDescription = null, tint = c.mute)
                        }
                    }
                }
            }
        }
    }
}
