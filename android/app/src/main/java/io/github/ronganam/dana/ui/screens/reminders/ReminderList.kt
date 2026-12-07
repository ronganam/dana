package io.github.ronganam.dana.ui.screens.reminders

import androidx.compose.animation.core.tween
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.LazyRow
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.lazy.itemsIndexed
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.BasicTextField
import androidx.compose.foundation.text.KeyboardActions
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.outlined.Add
import androidx.compose.material.icons.outlined.Close
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.FilterChip
import androidx.compose.material3.FilterChipDefaults
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.SuggestionChip
import androidx.compose.material3.Text
import androidx.compose.material3.pulltorefresh.PullToRefreshBox
import androidx.compose.material3.pulltorefresh.PullToRefreshDefaults
import androidx.compose.material3.pulltorefresh.rememberPullToRefreshState
import androidx.compose.runtime.*
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.focus.FocusRequester
import androidx.compose.ui.focus.focusRequester
import androidx.compose.ui.graphics.SolidColor
import androidx.compose.ui.platform.LocalFocusManager
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.ImeAction
import androidx.compose.ui.text.input.KeyboardCapitalization
import androidx.compose.ui.text.style.TextDirection
import androidx.compose.ui.unit.dp
import io.github.ronganam.dana.data.models.Task
import io.github.ronganam.dana.ui.components.arrive
import io.github.ronganam.dana.ui.components.circuit.PlaceHeader
import io.github.ronganam.dana.ui.components.circuit.SectionHeader
import io.github.ronganam.dana.ui.components.circuit.groupItemShape
import io.github.ronganam.dana.ui.shell.rememberNow
import io.github.ronganam.dana.ui.theme.Motion
import io.github.ronganam.dana.ui.theme.circuitColors
import io.github.ronganam.dana.ui.theme.tabular
import io.github.ronganam.dana.ui.viewmodels.MainViewModel

private val GUTTER = 16.dp

/**
 * Reminders, the list: every open reminder grouped by the moment it reaches
 * you (Late · On waking · Today · Places & car · Later · No moment), each
 * group a header over joined items ([GroupItem], the Board's items too):
 * the circle completes it (Undo in the message), a tap opens it on the
 * stage ([onMoments]; [selectedId] is lifted), Dana's suggestion opens under one snoozed again and
 * again. The lists filter at the top; "Done recently" stays at the end (its
 * circles bring one back). [top] goes under the header (the folded day view);
 * unfolded, an item can be dragged onto the day view above.
 */
@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun ReminderListPane(
    viewModel: MainViewModel,
    onMoments: (String) -> Unit,
    headerExtra: (@Composable () -> Unit)? = null,
    belowHeader: (@Composable () -> Unit)? = null,
    top: (@Composable () -> Unit)? = null,
    /** The reminder open on the stage beside the list (its row is lifted). */
    selectedId: String? = null
) {
    val tc = viewModel.tasksController
    val tasks by tc.tasks.collectAsState()
    val groups by tc.taskGroups.collectAsState()
    val zones by tc.zones.collectAsState()
    val loading by tc.isLoadingTasks.collectAsState()
    val filter by tc.selectedGroupFilter.collectAsState()
    val now by rememberNow()
    // The reminder just added by hand: a row of moments under the field until one is picked or it is closed.
    var justAdded by rememberSaveable { mutableStateOf<String?>(null) }
    val addFocus = remember { FocusRequester() }
    val doneOpen by viewModel.shellController.doneOpen.collectAsState()
    val actions = rememberReminderActions(tc, onMoments, zones)

    val open = remember(tasks) { tasks.filter(::isOpen) }
    val shown = remember(open, filter) { if (filter == null) open else open.filter { it.groupId == filter } }
    val sections = remember(shown, now) { momentSections(shown, now) }
    val done = remember(tasks, filter) { doneRecently(tasks.filter { filter == null || it.groupId == filter }, limit = 10) }
    fun listName(t: Task) = listNameOf(t, groups)
    val rowIndex = remember(sections) { sections.flatMap { it.tasks }.withIndex().associate { (i, t) -> t.id to i } }
    // Beside the editor the list pane is tinted: its items sit one step up.
    val itemSurface = if (belowHeader != null) MaterialTheme.colorScheme.surfaceContainerHigh else MaterialTheme.colorScheme.surfaceContainerLow
    val placement = tween<androidx.compose.ui.unit.IntOffset>(Motion.SLOW, easing = Motion.Standard)

    val pull = rememberPullToRefreshState()
    var pulling by remember { mutableStateOf(false) }
    LaunchedEffect(loading) { if (!loading) pulling = false }
    PullToRefreshBox(
        isRefreshing = pulling, onRefresh = { pulling = true; tc.fetchTasks(); viewModel.dayController.refreshIfStale() }, state = pull,
        modifier = Modifier.fillMaxSize(),
        indicator = {
            PullToRefreshDefaults.Indicator(
                state = pull, isRefreshing = pulling, modifier = Modifier.align(Alignment.TopCenter),
                containerColor = MaterialTheme.colorScheme.surfaceContainerHigh, color = MaterialTheme.colorScheme.primary
            )
        }
    ) {
    LazyColumn(Modifier.fillMaxSize(), contentPadding = PaddingValues(bottom = 32.dp)) {
        item(key = "head") {
            val add: @Composable () -> Unit = {
                // The place's own action, FAB-like: a tonal rounded square that focuses the add field.
                androidx.compose.material3.FilledTonalIconButton(
                    onClick = { runCatching { addFocus.requestFocus() } },
                    shape = RoundedCornerShape(16.dp),
                    colors = androidx.compose.material3.IconButtonDefaults.filledTonalIconButtonColors(containerColor = circuitColors.accentTonal, contentColor = circuitColors.onAccentTonal),
                    modifier = Modifier.size(48.dp)
                ) {
                    Icon(Icons.Outlined.Add, contentDescription = "Add a reminder")
                }
            }
            val summary = if (loading && tasks.isEmpty()) null else listSummary(sections)
            // A narrow pane (unfolded, beside the editor) puts its buttons on a row of their own.
            if (belowHeader != null) {
                PlaceHeader("Reminders", supporting = summary)
                Row(Modifier.fillMaxWidth().padding(horizontal = GUTTER).padding(top = 4.dp), verticalAlignment = Alignment.CenterVertically) {
                    belowHeader()
                    Spacer(Modifier.weight(1f))
                    add()
                }
            } else PlaceHeader("Reminders", supporting = summary, trailing = {
                add()
                headerExtra?.invoke()
            })
        }
        if (top != null) item(key = "top") { top() }
        if (groups.size > 1) item(key = "filters") {
            ListFilters(
                all = open.size,
                groups = groups.sortedBy { it.sortOrder }.map { g -> Triple(g.id, g.name, open.count { it.groupId == g.id }) }.filter { it.third > 0 || it.first == filter },
                selected = filter,
                onSelect = { tc.setGroupFilter(it) }
            )
        }
        // Add by hand: type, Enter, it's added with no moment; then one tap sets a moment (or More… opens the sheet).
        item(key = "add") {
            Column(Modifier.padding(horizontal = GUTTER).padding(top = 12.dp)) {
                ReminderQuickAdd(
                    onAdd = { title -> tc.quickAdd(title, filter) { id -> justAdded = id } },
                    onCancel = {},
                    focusRequester = addFocus,
                    autoFocus = false
                )
                val added = justAdded?.let { id -> tasks.firstOrNull { it.id == id } }
                if (added != null) QuickMoments(
                    added, now, zones,
                    onPick = { w -> tc.setTriggers(added.id, added.triggers.with(w), undoLabel = dropPhrase(w, now)); justAdded = null },
                    onMore = { justAdded = null; onMoments(added.id) },
                    onClose = { justAdded = null }
                )
            }
        }
        if (shown.isEmpty() && !loading) item(key = "empty") {
            Text(
                "Nothing to remember. Add one above, or tell Dana.",
                style = MaterialTheme.typography.bodyLarge, color = circuitColors.inkSoft,
                modifier = Modifier.padding(horizontal = GUTTER, vertical = 24.dp).arrive("reminders-empty", 0)
            )
        }
        sections.forEach { section ->
            item(key = "s_${section.group}") {
                GroupHeader(section, Modifier.padding(horizontal = GUTTER).padding(top = 20.dp).animateItem(fadeInSpec = null, fadeOutSpec = null, placementSpec = placement))
            }
            itemsIndexed(section.tasks, key = { _, t -> "t_${t.id}" }) { i, t ->
                GroupItem(
                    task = t,
                    group = section.group,
                    index = i,
                    count = section.tasks.size,
                    now = now,
                    listName = listName(t),
                    zones = zones,
                    actions = actions,
                    surface = itemSurface,
                    selected = t.id == selectedId,
                    modifier = Modifier
                        .padding(horizontal = GUTTER)
                        .padding(top = if (i == 0) 0.dp else 2.dp)
                        .animateItem(fadeInSpec = null, fadeOutSpec = null, placementSpec = placement)
                        .arrive("reminders", rowIndex[t.id] ?: 0)
                )
            }
        }
        if (done.isNotEmpty()) {
            item(key = "done_head") {
                SectionHeader(
                    "Done recently",
                    meta = if (doneOpen) "Hide" else "Show ${done.size}",
                    metaColor = circuitColors.accent,
                    onMeta = { viewModel.shellController.toggleDone() },
                    modifier = Modifier.padding(horizontal = GUTTER).padding(top = 28.dp).animateItem(fadeInSpec = null, fadeOutSpec = null, placementSpec = placement)
                )
            }
            if (doneOpen) itemsIndexed(done, key = { _, t -> "d_${t.id}" }) { i, t ->
                ReminderItem(
                    task = t,
                    line = listName(t).orEmpty(),
                    late = false,
                    onOpen = { actions.open(t) },
                    onComplete = { actions.complete(t) },
                    shape = groupItemShape(i, done.size),
                    surface = itemSurface,
                    selected = t.id == selectedId,
                    titleLines = 1,
                    modifier = Modifier.padding(horizontal = GUTTER).padding(top = if (i == 0) 0.dp else 2.dp)
                        .animateItem(fadeInSpec = null, fadeOutSpec = null, placementSpec = placement)
                )
            }
        }
    }
    }
}

/**
 * Under the field after adding: "Added ‘title’ · when should it reach you?"
 * and one tap per moment ([quickMoments]), More… for the rest; × leaves it
 * with no moment.
 */
@OptIn(ExperimentalLayoutApi::class)
@Composable
private fun QuickMoments(task: Task, now: java.time.LocalDateTime, zones: List<String>, onPick: (RemindWhen) -> Unit, onMore: () -> Unit, onClose: () -> Unit) {
    val c = circuitColors
    val choices = remember(now.toLocalDate(), now.hour, zones) { quickMoments(now, zones) }
    Column(
        Modifier.fillMaxWidth().padding(top = 8.dp).clip(RoundedCornerShape(16.dp)).background(MaterialTheme.colorScheme.surfaceContainerLow)
            .padding(start = 16.dp, end = 4.dp, top = 4.dp, bottom = 12.dp)
    ) {
        Row(verticalAlignment = Alignment.CenterVertically) {
            Text(
                "Added ${io.github.ronganam.dana.ui.components.quoted(task.title)}. When should it reach you?",
                style = MaterialTheme.typography.bodyMedium, color = c.inkSoft, modifier = Modifier.weight(1f)
            )
            IconButton(onClick = onClose, modifier = Modifier.size(48.dp)) {
                Icon(Icons.Outlined.Close, contentDescription = "Leave it without a moment", tint = c.inkSoft)
            }
        }
        FlowRow(horizontalArrangement = Arrangement.spacedBy(8.dp), modifier = Modifier.padding(end = 12.dp)) {
            choices.forEach { (label, w) ->
                SuggestionChip(onClick = { onPick(w) }, label = { Text(label) }, icon = momentIcon(w)?.let { v -> { Icon(v, contentDescription = null, modifier = Modifier.size(18.dp)) } })
            }
            SuggestionChip(onClick = onMore, label = { Text("More…") })
        }
    }
}

/** "All 14 · Personal 6 · Work 5": one pill per list with open reminders. */
@Composable
private fun ListFilters(all: Int, groups: List<Triple<String, String, Int>>, selected: String?, onSelect: (String?) -> Unit) {
    LazyRow(
        contentPadding = PaddingValues(horizontal = GUTTER),
        horizontalArrangement = Arrangement.spacedBy(8.dp),
        modifier = Modifier.padding(top = 8.dp)
    ) {
        item(key = "all") { FilterPill("All", all, selected == null) { onSelect(null) } }
        items(groups, key = { it.first }) { (id, name, n) -> FilterPill(name, n, selected == id) { onSelect(if (selected == id) null else id) } }
    }
}

/** A list filter: an M3 filter chip, its count in words for TalkBack. */
@Composable
private fun FilterPill(label: String, count: Int, on: Boolean, onClick: () -> Unit) {
    val c = circuitColors
    FilterChip(
        selected = on,
        onClick = onClick,
        label = {
            Text(label, maxLines = 1)
            Text(" $count", style = MaterialTheme.typography.labelLarge.copy(fontWeight = FontWeight.Normal).tabular(), color = if (on) c.onIndicator.copy(alpha = 0.75f) else c.inkSoft)
        },
        colors = FilterChipDefaults.filterChipColors(selectedContainerColor = c.indicator, selectedLabelColor = c.onIndicator, labelColor = c.ink),
        border = null,
        modifier = Modifier.semantics { contentDescription = "$label, $count open" }
    )
}

/**
 * The field a new reminder is typed in (List and Board): Enter adds it (with
 * no moment) and keeps the field for the next one. [autoFocus] opens the
 * keyboard as it appears (the Board's +).
 */
@Composable
fun ReminderQuickAdd(
    onAdd: (String) -> Unit,
    onCancel: () -> Unit,
    modifier: Modifier = Modifier,
    focusRequester: FocusRequester = remember { FocusRequester() },
    autoFocus: Boolean = true
) {
    var text by rememberSaveable { mutableStateOf("") }
    val focus = LocalFocusManager.current
    val requester = focusRequester
    val c = circuitColors
    LaunchedEffect(Unit) { if (autoFocus) requester.requestFocus() }
    fun submit() {
        val t = text.trim()
        if (t.isEmpty()) { onCancel(); focus.clearFocus(); return }
        onAdd(t)
        text = ""
        focus.clearFocus()
    }
    BasicTextField(
        value = text,
        onValueChange = { text = it },
        singleLine = true,
        textStyle = MaterialTheme.typography.bodyLarge.copy(color = c.ink, textDirection = TextDirection.Content),
        cursorBrush = SolidColor(c.accent),
        keyboardOptions = KeyboardOptions(capitalization = KeyboardCapitalization.Sentences, imeAction = ImeAction.Done),
        keyboardActions = KeyboardActions(onDone = { submit() }),
        modifier = modifier.fillMaxWidth().focusRequester(requester).semantics { contentDescription = "Add a reminder" },
        decorationBox = { inner ->
            Row(
                Modifier.fillMaxWidth().heightIn(min = 56.dp).clip(RoundedCornerShape(28.dp))
                    .background(MaterialTheme.colorScheme.surfaceContainerHigh).padding(start = 16.dp, end = 16.dp),
                verticalAlignment = Alignment.CenterVertically
            ) {
                Icon(Icons.Outlined.Add, contentDescription = null, tint = c.accent, modifier = Modifier.size(24.dp))
                Spacer(Modifier.width(12.dp))
                Box(Modifier.weight(1f), contentAlignment = Alignment.CenterStart) {
                    if (text.isEmpty()) Text("Add a reminder", style = MaterialTheme.typography.bodyLarge, color = c.mute)
                    // The field fills its box, so typed Hebrew starts at the right.
                    Box(Modifier.fillMaxWidth(), propagateMinConstraints = true) { inner() }
                }
            }
        }
    )
}
