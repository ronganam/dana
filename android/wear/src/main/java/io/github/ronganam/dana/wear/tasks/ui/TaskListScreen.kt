package io.github.ronganam.dana.wear.tasks.ui

import android.view.HapticFeedbackConstants
import androidx.compose.animation.core.Animatable
import androidx.compose.animation.core.tween
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.Check
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.draw.clipToBounds
import androidx.compose.ui.draw.drawBehind
import androidx.compose.ui.draw.drawWithContent
import androidx.compose.ui.focus.FocusRequester
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.graphicsLayer
import androidx.compose.ui.layout.layout
import androidx.compose.ui.platform.LocalLocale
import androidx.compose.ui.platform.LocalView
import androidx.compose.ui.res.pluralStringResource
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.platform.LocalLayoutDirection
import androidx.compose.ui.text.TextLayoutResult
import androidx.compose.ui.text.style.ResolvedTextDirection
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.LayoutDirection
import androidx.compose.ui.unit.dp
import androidx.wear.compose.foundation.ExperimentalWearFoundationApi
import androidx.wear.compose.foundation.lazy.ScalingLazyColumn
import androidx.wear.compose.foundation.lazy.items
import androidx.wear.compose.foundation.lazy.rememberScalingLazyListState
import androidx.wear.compose.material.*
import io.github.ronganam.dana.wear.R
import io.github.ronganam.dana.wear.tasks.TasksViewModel
import io.github.ronganam.dana.wear.tasks.WearTask
import io.github.ronganam.dana.wear.ui.components.FilledButton
import io.github.ronganam.dana.wear.ui.components.GroupLabel
import io.github.ronganam.dana.wear.ui.components.QuietLine
import io.github.ronganam.dana.wear.ui.components.RowShape
import io.github.ronganam.dana.wear.ui.components.ScreenHeader
import io.github.ronganam.dana.wear.ui.components.TextButton
import io.github.ronganam.dana.wear.ui.components.TonalButton
import io.github.ronganam.dana.wear.ui.components.rotaryScroll
import io.github.ronganam.dana.wear.ui.theme.DanaInsets
import io.github.ronganam.dana.wear.ui.theme.DanaMotion
import io.github.ronganam.dana.wear.ui.theme.DanaType
import io.github.ronganam.dana.wear.ui.theme.DanaWear
import kotlinx.coroutines.launch
import java.time.LocalDate
import java.time.format.DateTimeFormatter
import kotlin.math.roundToInt

private sealed interface TaskListRow {
    val key: String
    data class Header(val title: String, val hue: Color) : TaskListRow {
        override val key: String = "header:$title"
    }
    data class Item(val task: WearTask, val hue: Color) : TaskListRow {
        override val key: String = task.id
    }
}

private fun buildTaskRows(tasks: List<WearTask>, general: String): List<TaskListRow> {
    val grouped = tasks.groupBy { it.groupName?.takeIf { g -> g.isNotBlank() } }
    val rows = mutableListOf<TaskListRow>()
    grouped.entries.sortedBy { (it.key ?: general).lowercase() }.forEach { (name, groupTasks) ->
        val hue = DanaWear.groupHue(name)
        rows.add(TaskListRow.Header(name ?: general, hue))
        rows.addAll(groupTasks.map { TaskListRow.Item(it, hue) })
    }
    return rows
}

/** A due date ("2026-12-05") as a day; null when it doesn't read. */
private fun parseDue(due: String?): LocalDate? = due?.let { runCatching { LocalDate.parse(it.take(10)) }.getOrNull() }

/**
 * Reminders by list: each list's name with its dot, its rows in tonal pills with the ring in the list's hue (the hue
 * marks the list, never the row). A tap opens Done (filled) and Snooze (tonal) under the row. Done fills the ring,
 * strikes the title through and folds the row away before the phone is told.
 */
@OptIn(ExperimentalWearFoundationApi::class)
@Composable
fun TaskListScreen(
    viewModel: TasksViewModel,
    onTaskSnooze: (taskId: String, taskTitle: String) -> Unit
) {
    val tasks by viewModel.tasks.collectAsState()
    val isLoading by viewModel.isLoading.collectAsState()
    val statusText by viewModel.statusText.collectAsState()
    var expandedTaskId by remember { mutableStateOf<String?>(null) }
    var completing by remember { mutableStateOf(emptySet<String>()) }
    val view = LocalView.current

    val general = stringResource(R.string.tasks_group_general)
    val rows = remember(tasks, general) { buildTaskRows(tasks, general) }
    val today = remember { LocalDate.now() }
    val late = remember(tasks, today) { tasks.count { t -> parseDue(t.dueDate)?.isBefore(today) == true } }

    val listState = rememberScalingLazyListState(initialCenterItemIndex = 0)
    val focusRequester = remember { FocusRequester() }

    Scaffold(
        timeText = { TimeText() },
        positionIndicator = { PositionIndicator(scalingLazyListState = listState) }
    ) {
        ScalingLazyColumn(
            state = listState,
            // Lists start at the top (under the time), not centred on their second item.
            autoCentering = null,
            modifier = Modifier
                .fillMaxSize()
                .rotaryScroll(listState, focusRequester),
            horizontalAlignment = Alignment.CenterHorizontally,
            verticalArrangement = Arrangement.spacedBy(4.dp),
            contentPadding = DanaInsets.screen()
        ) {
            item(key = "title") {
                val supporting = when {
                    tasks.isEmpty() -> null
                    late > 0 -> stringResource(R.string.tasks_open_late, pluralStringResource(R.plurals.tasks_open, tasks.size, tasks.size), late)
                    else -> pluralStringResource(R.plurals.tasks_open, tasks.size, tasks.size)
                }
                ScreenHeader(stringResource(R.string.label_tasks), supporting, supportingColor = if (late > 0) DanaWear.Warm else DanaWear.InkSoft)
            }

            if (statusText.isNotEmpty()) {
                item(key = "status") { QuietLine(statusText) }
            }

            if (isLoading) {
                item(key = "loading") {
                    CircularProgressIndicator(modifier = Modifier.size(24.dp), strokeWidth = 2.dp, indicatorColor = DanaWear.Accent)
                }
            }

            items(rows, key = { it.key }) { row ->
                when (row) {
                    is TaskListRow.Header -> GroupLabel(row.title, row.hue)
                    is TaskListRow.Item -> TaskRow(
                        task = row.task,
                        hue = row.hue,
                        today = today,
                        isExpanded = expandedTaskId == row.task.id,
                        completing = row.task.id in completing,
                        onClick = {
                            expandedTaskId = if (expandedTaskId == row.task.id) null else row.task.id
                        },
                        onComplete = {
                            view.performHapticFeedback(HapticFeedbackConstants.CONFIRM)
                            completing = completing + row.task.id
                            expandedTaskId = null
                        },
                        onFolded = {
                            viewModel.completeTask(row.task.id)
                            completing = completing - row.task.id
                        },
                        onSnooze = {
                            onTaskSnooze(row.task.id, row.task.title)
                            expandedTaskId = null
                        }
                    )
                }
            }

            item(key = "refresh") {
                TextButton(stringResource(R.string.refresh), onClick = { viewModel.refreshTasks() }, modifier = Modifier.padding(top = 4.dp))
            }
        }
    }
}

/**
 * One reminder as a row: the ring in [hue], the title, its due day. A tap ([onClick]) opens Done and Snooze under it;
 * [completing] plays the done motion, then [onFolded]. The Reminders list and the alarm's list of several use it.
 */
@Composable
internal fun TaskRow(
    task: WearTask,
    hue: Color,
    today: LocalDate,
    isExpanded: Boolean,
    completing: Boolean,
    onClick: () -> Unit,
    onComplete: () -> Unit,
    onFolded: () -> Unit,
    onSnooze: () -> Unit
) {
    val due = remember(task.dueDate) { parseDue(task.dueDate) }
    val isOverdue = due?.isBefore(today) == true

    // Done: the ring fills and the strike-through grows (fill), then the row
    // fades and folds (fold 1 → 0), ~380 ms in all; only then is the phone told.
    // Read in draw / layer / layout lambdas only, so a frame never recomposes.
    val fill = remember { Animatable(0f) }
    val fold = remember { Animatable(1f) }
    val folded by rememberUpdatedState(onFolded)
    LaunchedEffect(completing) {
        if (!completing) return@LaunchedEffect
        fill.animateTo(1f, tween(DanaMotion.BASE - 40, easing = DanaMotion.Standard))
        launch { fold.animateTo(0f, tween(DanaMotion.BASE + 20, easing = DanaMotion.Accelerate)) }.join()
        folded()
    }

    val layoutHolder = remember { arrayOfNulls<TextLayoutResult>(1) }
    val locale = LocalLocale.current.platformLocale
    Column(
        modifier = Modifier
            .fillMaxWidth()
            .clipToBounds()
            .layout { measurable, constraints ->
                val p = measurable.measure(constraints)
                val h = (p.height * fold.value).roundToInt()
                layout(p.width, h) { p.placeRelative(0, 0) }
            }
            .graphicsLayer { alpha = fold.value },
        verticalArrangement = Arrangement.spacedBy(4.dp)
    ) {
        Row(
            Modifier
                .fillMaxWidth()
                .heightIn(min = 52.dp)
                .clip(RowShape)
                .background(if (isExpanded) DanaWear.SurfaceHigh else DanaWear.Surface)
                .clickable(enabled = !completing, role = Role.Button, onClick = onClick)
                .padding(start = 14.dp, end = 16.dp, top = 8.dp, bottom = 8.dp),
            verticalAlignment = Alignment.CenterVertically
        ) {
            Ring(hue, fill)
            Spacer(Modifier.width(10.dp))
            Column(Modifier.weight(1f)) {
                Text(
                    text = task.title,
                    style = DanaType.Row,
                    color = DanaWear.Ink,
                    // From the ring's side in every language.
                    textAlign = if (LocalLayoutDirection.current == LayoutDirection.Ltr) TextAlign.Left else TextAlign.Right,
                    maxLines = 2,
                    overflow = TextOverflow.Ellipsis,
                    onTextLayout = { layoutHolder[0] = it },
                    modifier = Modifier.fillMaxWidth().drawWithContent {
                        drawContent()
                        val f = fill.value
                        val layout = layoutHolder[0]
                        if (f > 0f && layout != null) {
                            for (line in 0 until layout.lineCount) {
                                val y = (layout.getLineTop(line) + layout.getLineBottom(line)) / 2f
                                val left = layout.getLineLeft(line)
                                val right = layout.getLineRight(line)
                                val rtl = layout.getParagraphDirection(layout.getLineStart(line)) == ResolvedTextDirection.Rtl
                                val len = (right - left) * f
                                val (x0, x1) = if (rtl) (right - len) to right else left to (left + len)
                                drawLine(DanaWear.Ink, Offset(x0, y), Offset(x1, y), strokeWidth = 1.5.dp.toPx())
                            }
                        }
                    }
                )
                if (due != null) {
                    val day = due.format(DateTimeFormatter.ofPattern("d MMM", locale))
                    Text(
                        text = stringResource(if (isOverdue) R.string.task_overdue else R.string.task_due, day),
                        style = DanaType.Label.copy(fontFeatureSettings = "tnum"),
                        // Late needs the user: warm.
                        color = if (isOverdue) DanaWear.Warm else DanaWear.InkSoft
                    )
                }
            }
        }

        if (isExpanded) {
            FilledButton(stringResource(R.string.done), onClick = onComplete, icon = Icons.Filled.Check)
            TonalButton(stringResource(R.string.snooze), onClick = onSnooze)
        }
    }
}

/** The ring in the list's hue; [fill] 0 → 1 fills it and draws the check in. */
@Composable
private fun Ring(hue: Color, fill: Animatable<Float, *>) {
    Box(
        Modifier
            .size(22.dp)
            .border(2.dp, hue, CircleShape)
            .drawBehind { if (fill.value > 0f) drawCircle(hue, alpha = fill.value) },
        contentAlignment = Alignment.Center
    ) {
        Icon(
            Icons.Filled.Check,
            contentDescription = null,
            tint = DanaWear.OnFilled,
            modifier = Modifier
                .size(14.dp)
                .graphicsLayer {
                    alpha = fill.value
                    scaleX = 0.4f + 0.6f * fill.value
                    scaleY = 0.4f + 0.6f * fill.value
                }
        )
    }
}
