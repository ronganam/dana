package io.github.ronganam.dana.ui.screens.notifications

import androidx.activity.compose.BackHandler
import androidx.compose.animation.core.Animatable
import androidx.compose.foundation.ExperimentalFoundationApi
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.combinedClickable
import androidx.compose.foundation.gestures.Orientation
import androidx.compose.foundation.gestures.draggable
import androidx.compose.foundation.gestures.rememberDraggableState
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.pager.HorizontalPager
import androidx.compose.foundation.pager.rememberPagerState
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.BasicTextField
import androidx.compose.foundation.text.KeyboardActions
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.Check
import androidx.compose.material.icons.filled.Close
import androidx.compose.material.icons.outlined.Checklist
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.DropdownMenu
import androidx.compose.material3.DropdownMenuItem
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.SegmentedButton
import androidx.compose.material3.SegmentedButtonDefaults
import androidx.compose.material3.SingleChoiceSegmentedButtonRow
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.*
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.draw.clipToBounds
import androidx.compose.ui.draw.drawBehind
import androidx.compose.ui.graphics.SolidColor
import androidx.compose.ui.layout.onSizeChanged
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.semantics.CustomAccessibilityAction
import androidx.compose.ui.semantics.customActions
import androidx.compose.ui.semantics.selected
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.ImeAction
import androidx.compose.ui.text.input.KeyboardCapitalization
import androidx.compose.ui.text.style.TextDirection
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.IntOffset
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import io.github.ronganam.dana.data.models.PhoneNotification
import io.github.ronganam.dana.data.notifications.PhoneNotificationActions
import io.github.ronganam.dana.data.notifications.Snoozer
import io.github.ronganam.dana.ui.components.ActionPill
import io.github.ronganam.dana.ui.components.InkButton
import io.github.ronganam.dana.ui.components.InkEmphasis
import io.github.ronganam.dana.ui.components.MenuEntry
import io.github.ronganam.dana.ui.components.circuit.PlaceHeader
import io.github.ronganam.dana.ui.components.OverflowMenu
import io.github.ronganam.dana.ui.components.Rule
import io.github.ronganam.dana.ui.components.relativeAge
import io.github.ronganam.dana.ui.screens.common.byScript
import io.github.ronganam.dana.ui.screens.common.isolatedParts
import io.github.ronganam.dana.ui.theme.Hue
import io.github.ronganam.dana.ui.theme.Motion
import io.github.ronganam.dana.ui.theme.hues
import io.github.ronganam.dana.ui.viewmodels.BoardArrangement
import io.github.ronganam.dana.ui.viewmodels.BoardColumn
import io.github.ronganam.dana.ui.viewmodels.BoardModel
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch
import kotlin.math.roundToInt

private val BOARD_GUTTER = 18.dp

/** What the board can do (the destination wires them to `NotificationOverviewController`). */
class BoardActions(
    val clear: (List<PhoneNotification>) -> Unit,
    val snooze: (List<PhoneNotification>, Long) -> Unit,
    val move: (List<PhoneNotification>, BoardColumn) -> Unit,
    val open: (PhoneNotification) -> Unit,
    val reply: (PhoneNotification, String) -> Unit,
    val select: (String) -> Unit,
    val selectAll: (List<String>) -> Unit,
    val clearSelection: () -> Unit,
    val showTab: (BoardColumn) -> Unit,
    /** The bulk bar's height (the snackbar sits above it), 0 when it is gone. */
    val bulkBarHeight: (Dp) -> Unit
)

private fun inAnHour(): Long = System.currentTimeMillis() + 60 * 60_000L
private fun tomorrowMorning(): Long =
    Snoozer.options().firstOrNull { it.label.startsWith("Tomorrow") }?.untilMillis ?: (System.currentTimeMillis() + 12 * 3_600_000L)

/**
 * Every active notification in Dana's three columns (Needs you, Can wait,
 * Noise), newest first. Side by side when each column gets [BoardModel.MIN_COLUMN_DP],
 * else one at a time under the column tabs (swipe between them). A card clears
 * with its pill or a swipe towards the start, snoozes an hour with a swipe
 * towards the end; the rest is in its ⋯. Long-press starts selecting; the bulk
 * bar acts on the selection, Back leaves it first.
 */
@Composable
fun NotificationsBoard(
    columns: Map<BoardColumn, List<PhoneNotification>>?,
    selection: Set<String>,
    tab: BoardColumn,
    onBack: (() -> Unit)?,
    actions: BoardActions
) {
    val selecting = selection.isNotEmpty()
    BackHandler(enabled = selecting) { actions.clearSelection() }
    var confirmNeeds by remember { mutableStateOf<List<PhoneNotification>?>(null) }
    val clearColumn: (BoardColumn, List<PhoneNotification>) -> Unit = { c, list ->
        if (c == BoardColumn.NEEDS_YOU) confirmNeeds = list else actions.clear(list)
    }

    Column(Modifier.fillMaxSize()) {
        BoardHeader(columns, onBack)
        BoxWithConstraints(Modifier.weight(1f).fillMaxWidth()) {
            val cols = columns
            when {
                cols == null -> Text(
                    "Loading…", style = MaterialTheme.typography.bodyMedium, color = MaterialTheme.colorScheme.onSurfaceVariant,
                    modifier = Modifier.padding(horizontal = BOARD_GUTTER, vertical = 12.dp)
                )
                BoardModel.arrangement(maxWidth.value - 2 * BOARD_GUTTER.value) == BoardArrangement.COLUMNS -> Row(
                    Modifier.fillMaxSize().padding(start = BOARD_GUTTER, end = BOARD_GUTTER, bottom = 12.dp),
                    horizontalArrangement = Arrangement.spacedBy(BoardModel.GAP_DP.dp)
                ) {
                    BoardColumn.entries.forEach { c ->
                        val shape = RoundedCornerShape(14.dp)
                        Column(
                            Modifier.weight(1f).fillMaxHeight().clip(shape)
                                .background(MaterialTheme.colorScheme.surfaceContainerLow)
                        ) {
                            ColumnList(c, cols[c].orEmpty(), selection, showTitle = true, clearColumn, actions)
                        }
                    }
                }
                else -> PagedColumns(cols, selection, tab, clearColumn, actions)
            }
        }
        if (selecting && columns != null) BulkBar(BoardModel.selected(selection, columns), actions)
    }
    DisposableEffect(selecting) {
        onDispose { if (selecting) actions.bulkBarHeight(0.dp) }
    }

    confirmNeeds?.let { list ->
        AlertDialog(
            onDismissRequest = { confirmNeeds = null },
            title = { Text(if (list.size == 1) "Clear the one that needs you?" else "Clear all ${list.size} that need you?") },
            text = { Text("They leave Dana and your phone's shade. You can undo it right after.") },
            confirmButton = { TextButton(onClick = { confirmNeeds = null; actions.clear(list) }) { Text("Clear all") } },
            dismissButton = { TextButton(onClick = { confirmNeeds = null }) { Text("Cancel") } }
        )
    }
}

@Composable
private fun BoardHeader(columns: Map<BoardColumn, List<PhoneNotification>>?, onBack: (() -> Unit)?) {
    Column(Modifier.fillMaxWidth().padding(bottom = 8.dp)) {
        if (onBack != null) Text(
            "← Inbox",
            style = MaterialTheme.typography.bodyMedium.copy(fontWeight = FontWeight.Medium),
            color = MaterialTheme.colorScheme.onSurfaceVariant,
            modifier = Modifier.padding(horizontal = BOARD_GUTTER).clickable(onClick = onBack).padding(top = 10.dp)
        )
        val total = columns?.values?.sumOf { it.size }
        val needs = columns?.get(BoardColumn.NEEDS_YOU)?.size ?: 0
        PlaceHeader(
            "All notifications",
            supporting = when {
                total == null -> "On your phone"
                needs > 0 -> "$total waiting · $needs need you"
                else -> "$total waiting"
            }
        )
    }
}

/** One column at a time: the segmented tabs (with counts) over a pager. */
@Composable
private fun PagedColumns(
    cols: Map<BoardColumn, List<PhoneNotification>>,
    selection: Set<String>,
    tab: BoardColumn,
    clearColumn: (BoardColumn, List<PhoneNotification>) -> Unit,
    actions: BoardActions
) {
    val entries = BoardColumn.entries
    val pager = rememberPagerState(initialPage = tab.ordinal) { entries.size }
    val scope = rememberCoroutineScope()
    LaunchedEffect(pager.currentPage) { actions.showTab(entries[pager.currentPage]) }
    LaunchedEffect(tab) { if (pager.currentPage != tab.ordinal) pager.animateScrollToPage(tab.ordinal) }
    Column(Modifier.fillMaxSize()) {
        SingleChoiceSegmentedButtonRow(Modifier.fillMaxWidth().padding(horizontal = BOARD_GUTTER).padding(bottom = 6.dp)) {
            entries.forEachIndexed { i, c ->
                SegmentedButton(
                    selected = pager.currentPage == i,
                    onClick = { scope.launch { pager.animateScrollToPage(i) } },
                    shape = SegmentedButtonDefaults.itemShape(i, entries.size),
                    icon = {}
                ) {
                    Text("${c.title} ${cols[c].orEmpty().size}", maxLines = 1, overflow = TextOverflow.Ellipsis)
                }
            }
        }
        HorizontalPager(pager, Modifier.weight(1f).fillMaxWidth(), beyondViewportPageCount = 1) { page ->
            val c = entries[page]
            Column(Modifier.fillMaxSize()) {
                ColumnList(c, cols[c].orEmpty(), selection, showTitle = false, clearColumn, actions)
            }
        }
    }
}

/** A column: its header (title, count, select all, clear all) and its cards. */
@Composable
private fun ColumnScope.ColumnList(
    column: BoardColumn,
    items: List<PhoneNotification>,
    selection: Set<String>,
    showTitle: Boolean,
    clearColumn: (BoardColumn, List<PhoneNotification>) -> Unit,
    actions: BoardActions
) {
    val pad = if (showTitle) 14.dp else BOARD_GUTTER
    Row(
        Modifier.fillMaxWidth().padding(start = pad, end = pad - 8.dp, top = if (showTitle) 8.dp else 4.dp, bottom = 4.dp),
        verticalAlignment = Alignment.CenterVertically
    ) {
        if (showTitle) {
            Text(column.title, style = MaterialTheme.typography.titleMedium.copy(fontWeight = FontWeight.SemiBold), maxLines = 1)
            Text(
                "  ${items.size}", style = MaterialTheme.typography.bodyMedium, color = MaterialTheme.colorScheme.onSurfaceVariant,
                modifier = Modifier.weight(1f), maxLines = 1
            )
        } else Text(
            if (items.size == 1) "1 notification" else "${items.size} notifications",
            style = MaterialTheme.typography.bodyMedium, color = MaterialTheme.colorScheme.onSurfaceVariant, modifier = Modifier.weight(1f)
        )
        if (items.isNotEmpty()) {
            val ids = items.map { it.id }
            val all = selection.containsAll(ids)
            IconButton(onClick = { actions.selectAll(ids) }, modifier = Modifier.size(40.dp)) {
                Icon(
                    Icons.Outlined.Checklist,
                    contentDescription = if (all) "Unselect all in ${column.title}" else "Select all in ${column.title}",
                    tint = if (all) MaterialTheme.colorScheme.primary else MaterialTheme.colorScheme.onSurfaceVariant,
                    modifier = Modifier.size(20.dp)
                )
            }
            InkButton("Clear all", emphasis = InkEmphasis.BARE) { clearColumn(column, items) }
        }
    }
    Rule(Modifier.padding(horizontal = pad))
    if (items.isEmpty()) Text(
        column.empty, style = MaterialTheme.typography.bodyMedium, color = MaterialTheme.colorScheme.onSurfaceVariant,
        modifier = Modifier.padding(horizontal = pad, vertical = 16.dp)
    ) else LazyColumn(Modifier.weight(1f).fillMaxWidth(), contentPadding = PaddingValues(bottom = 24.dp)) {
        items(items, key = { it.id }) { n ->
            BoardCard(n, column, pad, selected = n.id in selection, selecting = selection.isNotEmpty(), actions = actions)
        }
    }
}

/**
 * A notification: app icon (a check while selected), title and age, who, up
 * to three lines (all of them once tapped), a dot for important / urgent, the
 * Clear pill and the ⋯ (snooze, move, open, reply).
 */
@OptIn(ExperimentalFoundationApi::class, ExperimentalLayoutApi::class)
@Composable
private fun BoardCard(
    n: PhoneNotification,
    column: BoardColumn,
    pad: Dp,
    selected: Boolean,
    selecting: Boolean,
    actions: BoardActions
) {
    val accent = MaterialTheme.colorScheme.primary
    val canvas = MaterialTheme.colorScheme.background
    val h = hues
    var expanded by rememberSaveable(n.id) { mutableStateOf(false) }
    var replying by rememberSaveable(n.id) { mutableStateOf(false) }
    val replyButton = remember(n.key) { PhoneNotificationActions.replyButton(n.key) }
    val density = LocalDensity.current
    val threshold = with(density) { 96.dp.toPx() }
    val offset = remember(n.id) { Animatable(0f) }
    val scope = rememberCoroutineScope()
    val title = BoardModel.title(n)
    val who = BoardModel.who(n)
    val body = n.text?.trim().orEmpty()

    fun swipeOut(direction: Float, width: Float, act: () -> Unit) {
        scope.launch {
            offset.animateTo(direction * width, Motion.leave())
            act()
            delay(Motion.COMPLETE + 200L)
            offset.snapTo(0f)
        }
    }

    val entries = buildList {
        add(MenuEntry("Snooze 1 h") { actions.snooze(listOf(n), inAnHour()) })
        add(MenuEntry("Tomorrow 08:00") { actions.snooze(listOf(n), tomorrowMorning()) })
        BoardModel.moveTargets(column).forEach { c -> add(MenuEntry("Move to ${c.title}") { actions.move(listOf(n), c) }) }
        add(MenuEntry("Open on phone") { actions.open(n) })
        if (replyButton != null) add(MenuEntry("Reply") { replying = true; expanded = true })
        add(MenuEntry("Select") { actions.select(n.id) })
    }

    Column(Modifier.fillMaxWidth()) {
        BoxWithConstraints(Modifier.fillMaxWidth().clipToBounds()) {
            val width = constraints.maxWidth.toFloat()
            // What the swipe will do, revealed under the card as it moves.
            if (offset.value != 0f) Row(Modifier.matchParentSize().padding(horizontal = pad), verticalAlignment = Alignment.CenterVertically) {
                if (offset.value > 0f) Text(
                    "Snooze 1 h", style = MaterialTheme.typography.bodyMedium.copy(fontWeight = FontWeight.SemiBold), color = h.text(h.of(Hue.AMBER))
                )
                Spacer(Modifier.weight(1f))
                if (offset.value < 0f) Text(
                    "Clear", style = MaterialTheme.typography.bodyMedium.copy(fontWeight = FontWeight.SemiBold), color = MaterialTheme.colorScheme.onSurfaceVariant
                )
            }
            Row(
                Modifier
                    .fillMaxWidth()
                    .offset { IntOffset(offset.value.roundToInt(), 0) }
                    .drawBehind {
                        if (offset.value != 0f) drawRect(canvas)
                        if (selected) drawRect(h.tint(accent))
                    }
                    .then(
                        if (selecting) Modifier else Modifier.draggable(
                            orientation = Orientation.Horizontal,
                            state = rememberDraggableState { d -> scope.launch { offset.snapTo((offset.value + d).coerceIn(-width, width)) } },
                            onDragStopped = {
                                when {
                                    offset.value > threshold -> swipeOut(1f, width) { actions.snooze(listOf(n), inAnHour()) }
                                    offset.value < -threshold -> swipeOut(-1f, width) { actions.clear(listOf(n)) }
                                    else -> offset.animateTo(0f, Motion.base())
                                }
                            }
                        )
                    )
                    .semantics {
                        this.selected = selected
                        customActions = listOf(
                            CustomAccessibilityAction("Clear") { actions.clear(listOf(n)); true },
                            CustomAccessibilityAction("Snooze 1 h") { actions.snooze(listOf(n), inAnHour()); true },
                            CustomAccessibilityAction(if (selected) "Unselect" else "Select") { actions.select(n.id); true }
                        )
                    }
                    .combinedClickable(
                        onClickLabel = if (selecting) (if (selected) "Unselect" else "Select") else (if (expanded) "Less" else "More"),
                        onLongClickLabel = "Select",
                        onLongClick = { actions.select(n.id) },
                        onClick = { if (selecting) actions.select(n.id) else expanded = !expanded }
                    )
                    .padding(start = pad, end = pad - 10.dp, top = 12.dp, bottom = 12.dp),
                verticalAlignment = Alignment.Top
            ) {
                if (selected) Box(
                    Modifier.size(26.dp).clip(RoundedCornerShape(8.dp)).background(accent),
                    contentAlignment = Alignment.Center
                ) { Icon(Icons.Filled.Check, contentDescription = null, tint = MaterialTheme.colorScheme.onPrimary, modifier = Modifier.size(18.dp)) }
                else AppTile(n.packageName, n.appName, size = 26.dp)
                Spacer(Modifier.width(11.dp))
                Column(Modifier.weight(1f)) {
                    Row(verticalAlignment = Alignment.CenterVertically) {
                        if (BoardModel.flagged(n)) Box(
                            Modifier.padding(end = 6.dp).size(7.dp).clip(CircleShape)
                                .background(if (n.priority == "urgent") h.of(Hue.ROSE) else accent)
                        )
                        Text(
                            title,
                            style = MaterialTheme.typography.bodyLarge.copy(fontWeight = FontWeight.Medium, fontSize = 15.sp, textDirection = TextDirection.Content),
                            maxLines = if (expanded) 3 else 1,
                            overflow = TextOverflow.Ellipsis,
                            modifier = Modifier.weight(1f)
                        )
                        Text(
                            relativeAge(n.postedAt), style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant,
                            maxLines = 1, modifier = Modifier.padding(start = 8.dp)
                        )
                    }
                    if (who != title) Text(
                        isolatedParts(who),
                        style = MaterialTheme.typography.bodySmall.copy(fontSize = 13.sp, textDirection = TextDirection.Content),
                        color = MaterialTheme.colorScheme.onSurfaceVariant,
                        maxLines = 1, overflow = TextOverflow.Ellipsis,
                        modifier = Modifier.fillMaxWidth().padding(top = 2.dp)
                    )
                    if (body.isNotEmpty()) Text(
                        body,
                        style = MaterialTheme.typography.bodyMedium.byScript(body),
                        maxLines = if (expanded) 12 else 3,
                        overflow = TextOverflow.Ellipsis,
                        modifier = Modifier.fillMaxWidth().padding(top = 3.dp)
                    )
                    if (!selecting) ActionPill("Clear", modifier = Modifier.padding(top = 10.dp)) { actions.clear(listOf(n)) }
                    if (replying && replyButton != null) ReplyField(n, who) { text -> actions.reply(n, text); replying = false }
                }
                Spacer(Modifier.width(2.dp))
                if (!selecting) OverflowMenu(entries, Modifier.offset(y = (-8).dp), divideBefore = 2)
            }
        }
        Rule(Modifier.padding(horizontal = pad))
    }
}

/** The reply box (only while the shade still has a reply button), with the app's quick replies. */
@OptIn(ExperimentalLayoutApi::class)
@Composable
private fun ReplyField(n: PhoneNotification, who: String, onSend: (String) -> Unit) {
    val quick = remember(n.key) { PhoneNotificationActions.quickReplies(n.key) }
    var text by rememberSaveable(n.id) { mutableStateOf("") }
    val shape = RoundedCornerShape(10.dp)
    fun send() { if (text.isNotBlank()) { onSend(text.trim()); text = "" } }
    if (quick.isNotEmpty()) FlowRow(Modifier.padding(top = 8.dp), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
        quick.forEach { q -> InkButton(q) { text = q } }
    }
    BasicTextField(
        value = text,
        onValueChange = { text = it },
        textStyle = MaterialTheme.typography.bodyMedium.copy(color = MaterialTheme.colorScheme.onSurface, textDirection = TextDirection.Content),
        cursorBrush = SolidColor(MaterialTheme.colorScheme.primary),
        maxLines = 4,
        keyboardOptions = KeyboardOptions(capitalization = KeyboardCapitalization.Sentences, imeAction = ImeAction.Send),
        keyboardActions = KeyboardActions(onSend = { send() }),
        modifier = Modifier.fillMaxWidth().padding(top = 8.dp),
        decorationBox = { inner ->
            Box(
                Modifier.fillMaxWidth().clip(shape).background(MaterialTheme.colorScheme.background)
                    .border(1.dp, MaterialTheme.colorScheme.outlineVariant, shape).padding(horizontal = 11.dp, vertical = 9.dp)
            ) {
                if (text.isEmpty()) Text("Reply to $who…", style = MaterialTheme.typography.bodyMedium, color = MaterialTheme.colorScheme.onSurfaceVariant)
                inner()
            }
        }
    )
    InkButton("Send", emphasis = InkEmphasis.SOLID, enabled = text.isNotBlank(), modifier = Modifier.padding(top = 8.dp)) { send() }
}

/** While selecting: how many, and Clear / Snooze / Needs me / Noise / Cancel for all of them. */
@OptIn(ExperimentalLayoutApi::class)
@Composable
private fun BulkBar(selected: List<PhoneNotification>, actions: BoardActions) {
    val density = LocalDensity.current
    var snoozeOpen by remember { mutableStateOf(false) }
    Column(
        Modifier.fillMaxWidth()
            .onSizeChanged { actions.bulkBarHeight(with(density) { it.height.toDp() }) }
            .background(MaterialTheme.colorScheme.surfaceContainerHigh)
    ) {
        Rule()
        FlowRow(
            Modifier.fillMaxWidth().padding(start = BOARD_GUTTER, end = 8.dp, top = 8.dp, bottom = 10.dp),
            horizontalArrangement = Arrangement.spacedBy(8.dp),
            verticalArrangement = Arrangement.spacedBy(8.dp),
            itemVerticalAlignment = Alignment.CenterVertically
        ) {
            Text(
                "${selected.size} selected", style = MaterialTheme.typography.bodyLarge.copy(fontWeight = FontWeight.Medium),
                modifier = Modifier.padding(end = 4.dp)
            )
            ActionPill("Clear") { actions.clear(selected) }
            Box {
                InkButton("Snooze") { snoozeOpen = true }
                DropdownMenu(
                    expanded = snoozeOpen, onDismissRequest = { snoozeOpen = false },
                    shape = RoundedCornerShape(14.dp), containerColor = MaterialTheme.colorScheme.surfaceContainerHigh
                ) {
                    DropdownMenuItem(text = { Text("1 hour") }, onClick = { snoozeOpen = false; actions.snooze(selected, inAnHour()) })
                    DropdownMenuItem(text = { Text("Tomorrow 08:00") }, onClick = { snoozeOpen = false; actions.snooze(selected, tomorrowMorning()) })
                }
            }
            InkButton("Needs me") { actions.move(selected, BoardColumn.NEEDS_YOU) }
            InkButton("Noise") { actions.move(selected, BoardColumn.NOISE) }
            IconButton(onClick = actions.clearSelection, modifier = Modifier.size(40.dp)) {
                Icon(Icons.Filled.Close, contentDescription = "Cancel selection", tint = MaterialTheme.colorScheme.onSurfaceVariant)
            }
        }
    }
}
