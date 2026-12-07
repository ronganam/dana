package io.github.ronganam.dana.ui.screens.notifications

import androidx.compose.foundation.Image
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.LazyListScope
import androidx.compose.foundation.lazy.itemsIndexed
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.selection.selectable
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.BasicTextField
import androidx.compose.foundation.text.KeyboardActions
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.outlined.KeyboardArrowRight
import androidx.compose.material.icons.filled.Close
import androidx.compose.material.icons.filled.MoreHoriz
import androidx.compose.material.icons.filled.Search
import androidx.compose.material.icons.outlined.Autorenew
import androidx.compose.material.icons.outlined.CleaningServices
import androidx.compose.material.icons.outlined.EventAvailable
import androidx.compose.material.icons.outlined.NotificationAdd
import androidx.compose.material.icons.outlined.NotificationsOff
import androidx.compose.material3.Button
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.DropdownMenu
import androidx.compose.material3.DropdownMenuItem
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.FilterChip
import androidx.compose.material3.FilterChipDefaults
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.RadioButton
import androidx.compose.material3.RadioButtonDefaults
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.material3.pulltorefresh.PullToRefreshBox
import androidx.compose.material3.pulltorefresh.PullToRefreshDefaults
import androidx.compose.material3.pulltorefresh.rememberPullToRefreshState
import androidx.compose.runtime.*
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.draw.drawBehind
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.ImageBitmap
import androidx.compose.ui.graphics.SolidColor
import androidx.compose.ui.graphics.asImageBitmap
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.LocalFocusManager
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.semantics.selected
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.semantics.clearAndSetSemantics
import androidx.compose.ui.semantics.heading
import androidx.compose.material.icons.automirrored.filled.ArrowBack
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.ImeAction
import androidx.compose.ui.text.input.KeyboardCapitalization
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.text.style.TextDirection
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import io.github.ronganam.dana.data.models.AlertChoice
import io.github.ronganam.dana.data.models.CallSuggestion
import io.github.ronganam.dana.data.models.LoopCounts
import io.github.ronganam.dana.data.models.NotificationChoices
import io.github.ronganam.dana.data.models.NotificationCounts
import io.github.ronganam.dana.data.models.PhoneNotification
import io.github.ronganam.dana.data.models.QuietConversation
import io.github.ronganam.dana.data.models.RuleSuggestion
import io.github.ronganam.dana.data.notifications.AppIcons
import io.github.ronganam.dana.data.notifications.PhoneNotificationActions
import io.github.ronganam.dana.ui.components.ActionPill
import io.github.ronganam.dana.ui.components.ContentTitle
import io.github.ronganam.dana.ui.components.MenuEntry
import io.github.ronganam.dana.ui.components.MetaLabel
import io.github.ronganam.dana.ui.components.OverflowMenu
import io.github.ronganam.dana.ui.components.arrive
import io.github.ronganam.dana.ui.components.circuit.GroupedSection
import io.github.ronganam.dana.ui.components.circuit.PageHeader
import io.github.ronganam.dana.ui.components.circuit.PlaceHeader
import io.github.ronganam.dana.ui.components.circuit.SectionHeader
import io.github.ronganam.dana.ui.components.circuit.groupItemShape
import io.github.ronganam.dana.ui.components.contentEdge
import io.github.ronganam.dana.ui.components.isolate
import io.github.ronganam.dana.ui.components.relativeAge
import io.github.ronganam.dana.ui.theme.Group
import io.github.ronganam.dana.ui.theme.circuitColors
import io.github.ronganam.dana.ui.theme.hues
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext

private val GUTTER = 16.dp

private val NEEDS_FLAG = Regex("""\s*\[needs [^\]]*\]\s*""", RegexOption.IGNORE_CASE)

/**
 * A summary point without the "[needs <name>]" flag the server's model sometimes
 * copies from its input (server/addons/phone/notifications/summary.py), and whether it had it.
 */
internal fun summaryPoint(raw: String): Pair<String, Boolean> =
    if (NEEDS_FLAG.containsMatchIn(raw)) NEEDS_FLAG.replace(raw, " ").trim() to true else raw to false

/** What the Inbox can do (the destination wires each to its controller). */
class InboxActions(
    val refresh: () -> Unit,
    val setView: (InboxModel.View) -> Unit,
    val setQuery: (String) -> Unit,
    /** Show it in the detail (unfolded: the stage; folded: drill in). */
    val open: (PhoneNotification) -> Unit,
    val done: (PhoneNotification) -> Unit,
    val snooze: (PhoneNotification, Long) -> Unit,
    val wake: (PhoneNotification) -> Unit,
    val restore: (PhoneNotification) -> Unit,
    /** To clear: everything Dana suggests clearing. */
    val clearAll: () -> Unit,
    val openOnPhone: (PhoneNotification) -> Unit,
    val reply: (PhoneNotification, String) -> Unit,
    val press: (PhoneNotification, String) -> Unit,
    val askDana: (PhoneNotification) -> Unit,
    /** The app's rule (`none` | `important` | `alert` | `mute`). */
    val setRule: (PhoneNotification, String) -> Unit,
    val stopCapturing: (PhoneNotification) -> Unit,
    val acceptSuggestion: (CallSuggestion) -> Unit,
    /** Add it with what was changed in its detail. */
    val acceptEdited: (CallSuggestion, io.github.ronganam.dana.data.network.SuggestionEdits) -> Unit,
    /** Show a suggestion in the detail (unfolded: the stage; folded: drill in). */
    val openSuggestion: (CallSuggestion) -> Unit,
    /** The notification (or call) a suggestion came from. */
    val openSuggestionSource: (CallSuggestion) -> Unit,
    val dismissSuggestions: (List<CallSuggestion>) -> Unit,
    val askSuggestion: (CallSuggestion) -> Unit,
    val allowAccess: () -> Unit,
    /** Open loops on the stage (they come from your messages and calls); null without them. */
    val openLoops: (() -> Unit)?,
    val answerOffer: (RuleSuggestion, Boolean) -> Unit,
    val letThrough: (QuietConversation) -> Unit,
    val setAlertKind: (AlertChoice, String) -> Unit
)

/** What the Inbox list shows. */
data class InboxState(
    val view: InboxModel.View,
    val query: String,
    /** Active notifications (Inbox and To clear). */
    val items: List<PhoneNotification>,
    val snoozed: List<PhoneNotification>,
    val history: List<PhoneNotification>,
    val counts: NotificationCounts,
    val suggestions: List<CallSuggestion>,
    val busySuggestions: Set<String>,
    val loadedOnce: Boolean,
    val failed: Boolean,
    val accessGranted: Boolean,
    val choices: NotificationChoices?,
    val loops: LoopCounts?
) {
    /** The notifications of the open view (the Inbox view's are sectioned by [InboxModel.sections]). */
    val viewItems: List<PhoneNotification>
        get() = when (view) {
            InboxModel.View.INBOX -> items
            InboxModel.View.TO_CLEAR -> items.filter { it.bucket == "dismiss" }
            InboxModel.View.SNOOZED -> snoozed
            InboxModel.View.DISMISSED -> history
            InboxModel.View.CHOICES -> emptyList()
        }

    /** The rows in screen order (to pick the next one when the open one leaves). */
    val order: List<PhoneNotification>
        get() = if (view == InboxModel.View.INBOX) InboxModel.order(InboxModel.sections(items, suggestions).sections) else viewItems

    /** An app's name by its package, from what is loaded. */
    fun appOf(pkg: String): String? = (items + snoozed + history).firstOrNull { it.packageName == pkg }?.let { InboxModel.appName(it) }
}

// ---------------------------------------------------------------------------------------
// The list
// ---------------------------------------------------------------------------------------

/**
 * The Inbox list, the same product as the web Inbox: the header ("Inbox" +
 * "3 need you · 2 suggestions · 10 in all"), search, the views (Inbox · To
 * clear · Snoozed · Dismissed · Your choices), then the view: the Inbox's
 * sections **Needs you** · **Dana suggests** · **Everything else** and the
 * folded rows to To clear and Open loops; To clear with its one filled
 * "Clear all n"; Snoozed (Wake now); Dismissed (Restore); Your choices.
 * A row: the app's tile, who it is from, one line, the time, one tonal action
 * and ⋯.
 */
@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun InboxListPane(
    state: InboxState,
    selectedId: String?,
    /** The suggestion open on the stage beside the list (its row is lifted). */
    selectedSuggestion: String? = null,
    loading: Boolean,
    actions: InboxActions,
    headerAsk: (@Composable () -> Unit)? = null,
    /** Open loops is open on the stage (unfolded: that row is lifted). */
    loopsOpen: Boolean = false
) {
    val pull = rememberPullToRefreshState()
    var pullRefreshing by remember { mutableStateOf(false) }
    LaunchedEffect(loading) { if (!loading) pullRefreshing = false }
    val now = remember(state.items, state.snoozed, state.history) { System.currentTimeMillis() }

    PullToRefreshBox(
        isRefreshing = pullRefreshing, onRefresh = { pullRefreshing = true; actions.refresh() }, state = pull, modifier = Modifier.fillMaxSize(),
        indicator = {
            PullToRefreshDefaults.Indicator(
                state = pull, isRefreshing = pullRefreshing, modifier = Modifier.align(Alignment.TopCenter),
                containerColor = MaterialTheme.colorScheme.surfaceContainerHigh, color = MaterialTheme.colorScheme.primary
            )
        }
    ) {
        LazyColumn(Modifier.fillMaxSize(), contentPadding = PaddingValues(bottom = 32.dp)) {
            item(key = "head") {
                PlaceHeader(
                    "Inbox",
                    supporting = InboxModel.kicker(state.counts.needsYou, state.suggestions.size, state.counts.active),
                    trailing = headerAsk
                )
            }
            if (!state.accessGranted) item(key = "access") {
                Box(Modifier.padding(horizontal = GUTTER).padding(top = 12.dp)) { AccessRow(actions.allowAccess) }
            }
            item(key = "search") {
                SearchField(state.query, actions.setQuery, Modifier.padding(horizontal = GUTTER).padding(top = 16.dp))
            }
            item(key = "views") { ViewTabs(state, actions.setView) }
            when {
                state.view == InboxModel.View.CHOICES -> item(key = "choices") {
                    Box(Modifier.padding(horizontal = GUTTER)) {
                        if (state.choices == null) Quiet("Loading…") else ChoicesBody(state.choices, actions)
                    }
                }
                !state.loadedOnce && state.failed -> item(key = "unreachable") {
                    Calm("Can't reach Dana.", "Your notifications show here once the server answers.")
                }
                !state.loadedOnce -> item(key = "loading") { Quiet("Looking…", Modifier.padding(horizontal = GUTTER)) }
                state.view == InboxModel.View.INBOX -> inboxView(state, selectedId, selectedSuggestion, now, actions, loopsOpen)
                else -> otherView(state, selectedId, now, actions)
            }
        }
    }
}

/** The Inbox view: Needs you · Dana suggests · Everything else, then the folded rows (To clear, Open loops). */
private fun LazyListScope.inboxView(state: InboxState, selectedId: String?, selectedSuggestion: String?, now: Long, actions: InboxActions, loopsOpen: Boolean) {
    val searching = state.query.isNotBlank()
    val secs = InboxModel.sections(state.items, if (searching) emptyList() else state.suggestions)
    if (secs.sections.isEmpty()) item(key = "empty") {
        Calm(
            if (searching) "Nothing matches ${isolate(state.query)}." else "Nothing in your Inbox.",
            if (searching) "Search looks at the app, the sender and the text." else "Notifications from your phone show here."
        )
    }
    var arrival = 0
    secs.sections.forEach { s ->
        if (s.suggestions.isNotEmpty()) {
            suggestionsSection(s.suggestions, state, selectedSuggestion, now, actions)
            return@forEach
        }
        item(key = "h_" + s.key) {
            SectionHeader(
                s.title, Modifier.padding(horizontal = GUTTER).padding(top = 24.dp), meta = s.items.size.toString(),
                metaColor = if (s.key == "needs") circuitColors.warm else Color.Unspecified
            )
        }
        val base = arrival
        itemsIndexed(s.items, key = { _, n -> s.key + n.id }) { i, n ->
            GroupTile(i, s.items.size, selected = n.id == selectedId, modifier = Modifier.arrive("inbox", base + i)) {
                NotificationRow(
                    n, now, onOpen = { actions.open(n) },
                    trailing = if (s.key == "needs") ("Done" to { actions.done(n) }) else null,
                    menu = rowMenu(n, InboxModel.View.INBOX, actions)
                )
            }
        }
        arrival += s.items.size
    }
    val more = buildList {
        if (secs.clear > 0 && !searching) add("clear")
        if (state.loops != null && actions.openLoops != null && !searching) add("loops")
    }
    if (more.isNotEmpty()) {
        item(key = "more_gap") { Spacer(Modifier.height(24.dp)) }
        more.forEachIndexed { i, m ->
            item(key = "more_$m") {
                GroupTile(i, more.size, selected = m == "loops" && loopsOpen) {
                    if (m == "clear") LinkRow("To clear", "${secs.clear} Dana thinks ${if (secs.clear == 1) "is" else "are"} safe to clear", Icons.Outlined.CleaningServices) {
                        actions.setView(InboxModel.View.TO_CLEAR)
                    } else {
                        val l = state.loops!!
                        LinkRow("Open loops", loopsLine(l), Icons.Outlined.Autorenew, warm = l.waitingOnMe > 0) { actions.openLoops?.invoke() }
                    }
                }
            }
        }
    }
}

private fun loopsLine(l: LoopCounts): String = listOfNotNull(
    l.waitingOnMe.takeIf { it > 0 }?.let { "$it waiting on you" },
    l.waitingOnThem.takeIf { it > 0 }?.let { "$it on others" }
).joinToString(" · ").ifEmpty { "Nothing open" }

/** Dana suggests: the first three (Show n more), "Dismiss all" in the header when there are several. */
private fun LazyListScope.suggestionsSection(list: List<CallSuggestion>, state: InboxState, selected: String?, now: Long, actions: InboxActions) {
    item(key = "h_suggest") {
        SectionHeader(
            "Dana suggests", Modifier.padding(horizontal = GUTTER).padding(top = 24.dp),
            meta = if (list.size > 1) "Dismiss all" else list.size.toString(),
            metaColor = if (list.size > 1) circuitColors.accent else Color.Unspecified,
            onMeta = if (list.size > 1) ({ actions.dismissSuggestions(list) }) else null
        )
    }
    item(key = "suggest_rows") {
        var all by rememberSaveable { mutableStateOf(false) }
        val shown = if (all) list else list.take(3)
        val more = list.size - shown.size
        Column(Modifier.padding(horizontal = GUTTER), verticalArrangement = Arrangement.spacedBy(Group.gap)) {
            val count = shown.size + if (more > 0) 1 else 0
            shown.forEachIndexed { i, s ->
                val on = s.id == selected
                val accent = MaterialTheme.colorScheme.primary
                Box(
                    Modifier.fillMaxWidth().clip(groupItemShape(i, count))
                        .background(if (on) circuitColors.indicator else MaterialTheme.colorScheme.surfaceContainerLow)
                        .then(if (on) Modifier.drawBehind { drawLine(accent, Offset(1.5.dp.toPx(), 0f), Offset(1.5.dp.toPx(), size.height), 3.dp.toPx()) } else Modifier)
                ) {
                    SuggestionRow(s, now, busy = s.id in state.busySuggestions, appOf = state::appOf, actions = actions)
                }
            }
            if (more > 0) Box(
                Modifier.fillMaxWidth().clip(groupItemShape(count - 1, count)).background(MaterialTheme.colorScheme.surfaceContainerLow)
                    .clickable { all = true }.heightIn(min = 56.dp).padding(horizontal = 16.dp),
                contentAlignment = Alignment.CenterStart
            ) { Text("Show $more more", style = MaterialTheme.typography.labelLarge, color = circuitColors.accent) }
        }
    }
}

/** To clear (one filled "Clear all n" at the top), Snoozed (Wake now), Dismissed (Restore): one section each. */
private fun LazyListScope.otherView(state: InboxState, selectedId: String?, now: Long, actions: InboxActions) {
    val list = state.viewItems
    val view = state.view
    if (list.isEmpty()) {
        item(key = "empty") {
            Calm(
                when {
                    state.query.isNotBlank() -> "Nothing matches ${isolate(state.query)}."
                    view == InboxModel.View.TO_CLEAR -> "Nothing to clear."
                    view == InboxModel.View.SNOOZED -> "Nothing snoozed."
                    else -> "Nothing dismissed lately."
                },
                when (view) {
                    InboxModel.View.TO_CLEAR -> "What Dana thinks is safe to clear shows here."
                    InboxModel.View.SNOOZED -> "A snoozed notification waits here until its time."
                    else -> "What you clear stays here a while, to bring back."
                }
            )
        }
        return
    }
    if (view == InboxModel.View.TO_CLEAR) item(key = "clear_all") {
        Row(Modifier.fillMaxWidth().padding(horizontal = GUTTER).padding(top = 16.dp), verticalAlignment = Alignment.CenterVertically) {
            Text(
                "Dana thinks these are safe to clear.", style = MaterialTheme.typography.bodyMedium, color = circuitColors.inkSoft,
                modifier = Modifier.weight(1f).padding(end = 12.dp)
            )
            FilledButton("Clear all ${list.size}", onClick = actions.clearAll)
        }
    }
    item(key = "h_" + view.id) {
        SectionHeader(
            when (view) { InboxModel.View.TO_CLEAR -> "Dana suggests clearing"; else -> view.label },
            Modifier.padding(horizontal = GUTTER).padding(top = 24.dp), meta = list.size.toString()
        )
    }
    itemsIndexed(list, key = { _, n -> view.id + n.id }) { i, n ->
        GroupTile(i, list.size, selected = n.id == selectedId, modifier = Modifier.arrive("inbox", i)) {
            NotificationRow(
                n, now, onOpen = { actions.open(n) },
                lead = when (view) {
                    InboxModel.View.SNOOZED -> n.snoozedUntil?.let { "Back ${InboxModel.whenLabel(it, now)}" }
                    InboxModel.View.DISMISSED -> n.removedReason?.takeIf { it.isNotBlank() }?.replaceFirstChar { it.uppercase() }
                    else -> null
                },
                trailing = when (view) {
                    InboxModel.View.SNOOZED -> "Wake now" to { actions.wake(n) }
                    InboxModel.View.DISMISSED -> "Restore" to { actions.restore(n) }
                    else -> null
                },
                menu = rowMenu(n, view, actions)
            )
        }
    }
}

/** A row's ⋯: everything but its one visible action (the web's `rowMenu`). */
private fun rowMenu(n: PhoneNotification, view: InboxModel.View, actions: InboxActions): RowMenu {
    val active = view == InboxModel.View.INBOX || view == InboxModel.View.TO_CLEAR
    return RowMenu(
        entries = buildList {
            if (active || view == InboxModel.View.SNOOZED) add(MenuEntry("Dismiss") { actions.done(n) })
            if (view == InboxModel.View.SNOOZED) add(MenuEntry("Wake now") { actions.wake(n) })
            if (view == InboxModel.View.DISMISSED) add(MenuEntry("Back to the Inbox") { actions.restore(n) })
            add(MenuEntry("Ask Dana") { actions.askDana(n) })
            add(MenuEntry("Open on phone") { actions.openOnPhone(n) })
            add(MenuEntry("Mute this app") { actions.setRule(n, "mute") })
        },
        snooze = if (active) ({ until -> actions.snooze(n, until) }) else null
    )
}

/** A row's ⋯ menu: its [entries], with "Snooze…" (a second list of presets) second when [snooze] is set. */
class RowMenu(val entries: List<MenuEntry>, val snooze: ((Long) -> Unit)?) {
    /** The row's own action first (no room for its button), without a twin ("Done" and "Dismiss"). */
    fun withFirst(e: MenuEntry) = RowMenu(listOf(e) + entries.filterNot { it.label == "Dismiss" && e.label == "Done" }, snooze)
}

@Composable
private fun RowMenuButton(menu: RowMenu, label: String) {
    var open by remember { mutableStateOf(false) }
    var presets by remember { mutableStateOf(false) }
    Box {
        IconButton(onClick = { open = true; presets = false }, modifier = Modifier.size(48.dp)) {
            Icon(Icons.Filled.MoreHoriz, contentDescription = "More for $label", tint = MaterialTheme.colorScheme.onSurfaceVariant, modifier = Modifier.size(20.dp))
        }
        MenuSurface(open, onDismiss = { open = false }) {
            if (presets) SnoozeItems { until -> open = false; menu.snooze?.invoke(until) }
            else menu.entries.forEachIndexed { i, e ->
                MenuItem(e.label) { open = false; e.onClick() }
                if (i == 0 && menu.snooze != null) MenuItem("Snooze…") { presets = true }
            }
        }
    }
}

@Composable
private fun MenuSurface(open: Boolean, onDismiss: () -> Unit, content: @Composable ColumnScope.() -> Unit) {
    DropdownMenu(
        expanded = open, onDismissRequest = onDismiss, shape = RoundedCornerShape(14.dp),
        containerColor = MaterialTheme.colorScheme.surfaceContainerHigh, tonalElevation = 0.dp,
        border = androidx.compose.foundation.BorderStroke(1.dp, MaterialTheme.colorScheme.outlineVariant),
        content = content
    )
}

@Composable
private fun MenuItem(label: String, hint: String = "", onClick: () -> Unit) {
    DropdownMenuItem(
        text = { Text(label, style = MaterialTheme.typography.bodyMedium.copy(textDirection = TextDirection.Content), color = MaterialTheme.colorScheme.onSurface) },
        trailingIcon = if (hint.isNotEmpty()) ({ Text(hint, style = MaterialTheme.typography.bodyMedium, color = circuitColors.inkSoft) }) else null,
        onClick = onClick
    )
}

/** The snooze presets (In 1 hour … Next week), as menu items. */
@Composable
private fun SnoozeItems(onPick: (Long) -> Unit) {
    val choices = remember { InboxModel.snoozeChoices(java.time.ZonedDateTime.now()) }
    choices.forEach { c -> MenuItem(c.label, c.hint) { onPick(c.untilMs) } }
}

/**
 * The views as one connected button group (the web's segmented control), a count where it
 * helps ("To clear 3"); it scrolls sideways when the pane is narrow.
 */
@OptIn(ExperimentalMaterial3Api::class)
@Composable
private fun ViewTabs(state: InboxState, onPick: (InboxModel.View) -> Unit) {
    val views = InboxModel.View.entries
    io.github.ronganam.dana.ui.components.circuit.SegmentedTabs(
        segments = views.map { v -> io.github.ronganam.dana.ui.components.circuit.Segment(v.label, v.count?.invoke(state.counts) ?: 0) },
        selected = views.indexOf(state.view),
        onPick = { onPick(views[it]) },
        modifier = Modifier.fillMaxWidth().padding(horizontal = GUTTER).padding(top = 12.dp)
    )
}

@Composable
private fun SearchField(query: String, onQuery: (String) -> Unit, modifier: Modifier = Modifier) {
    val focus = LocalFocusManager.current
    Row(
        modifier.fillMaxWidth().height(48.dp).clip(RoundedCornerShape(24.dp))
            .background(MaterialTheme.colorScheme.surfaceContainerHigh).padding(start = 14.dp, end = 4.dp),
        verticalAlignment = Alignment.CenterVertically
    ) {
        Icon(Icons.Filled.Search, null, Modifier.size(20.dp), tint = MaterialTheme.colorScheme.onSurfaceVariant)
        Spacer(Modifier.width(10.dp))
        Box(Modifier.weight(1f)) {
            if (query.isEmpty()) Text("Search the Inbox", style = MaterialTheme.typography.bodyLarge, color = MaterialTheme.colorScheme.onSurfaceVariant, maxLines = 1)
            BasicTextField(
                value = query, onValueChange = onQuery, singleLine = true,
                textStyle = MaterialTheme.typography.bodyLarge.copy(color = MaterialTheme.colorScheme.onSurface, textDirection = TextDirection.Content),
                cursorBrush = SolidColor(MaterialTheme.colorScheme.primary),
                keyboardOptions = KeyboardOptions(imeAction = ImeAction.Search),
                keyboardActions = KeyboardActions(onSearch = { focus.clearFocus() }),
                modifier = Modifier.fillMaxWidth()
            )
        }
        if (query.isNotEmpty()) IconButton(onClick = { onQuery("") }) {
            Icon(Icons.Filled.Close, "Clear search", Modifier.size(18.dp), tint = MaterialTheme.colorScheme.onSurfaceVariant)
        }
    }
}

/**
 * One joined row of a tonal group inside a lazy list (the group's corners on
 * its outside, 2dp between rows), on the 16dp margin; [selected] (unfolded,
 * what is in the detail) lifts it with the accent bar at its start.
 */
@Composable
private fun GroupTile(index: Int, count: Int, selected: Boolean, modifier: Modifier = Modifier, content: @Composable () -> Unit) {
    val accent = MaterialTheme.colorScheme.primary
    Box(
        modifier
            .padding(horizontal = GUTTER)
            .padding(bottom = if (index < count - 1) Group.gap else 0.dp)
            .fillMaxWidth()
            .clip(groupItemShape(index, count))
            .background(if (selected) circuitColors.indicator else MaterialTheme.colorScheme.surfaceContainerLow)
            .then(
                if (selected) Modifier.drawBehind {
                    drawLine(accent, Offset(1.5.dp.toPx(), 0f), Offset(1.5.dp.toPx(), size.height), 3.dp.toPx())
                } else Modifier
            )
    ) { content() }
}

/**
 * A notification's row: the app's tile · who it is from (one line, its own
 * direction on the shared left edge) and the time · one line of what it says
 * ([lead] before it: "Back Today 20:00") · one tonal action and ⋯.
 */
@Composable
private fun NotificationRow(
    n: PhoneNotification,
    now: Long,
    onOpen: () -> Unit,
    trailing: Pair<String, () -> Unit>?,
    menu: RowMenu,
    lead: String? = null
) {
    val c = circuitColors
    val t = InboxModel.rowText(n)
    val urgent = n.priority == "urgent"
    // A narrow pane (the list beside the detail) keeps the words: the tonal action moves into ⋯ (and the detail).
    BoxWithConstraints(Modifier.fillMaxWidth()) {
    val roomy = maxWidth >= 400.dp
    Row(
        Modifier.fillMaxWidth().clickable(onClick = onOpen).heightIn(min = 72.dp).padding(start = 16.dp, end = 4.dp, top = 10.dp, bottom = 10.dp),
        verticalAlignment = Alignment.CenterVertically
    ) {
        AppTile(n.packageName, InboxModel.appName(n))
        Spacer(Modifier.width(14.dp))
        Column(Modifier.weight(1f)) {
            Row(verticalAlignment = Alignment.CenterVertically) {
                Text(
                    t.title,
                    style = MaterialTheme.typography.titleMedium.copy(textDirection = TextDirection.Content, textAlign = TextAlign.Left),
                    color = c.ink, maxLines = 1, overflow = TextOverflow.Ellipsis,
                    modifier = Modifier.weight(1f)
                )
                val time = InboxModel.timeLabel(n.postedAt, now)
                if (time.isNotEmpty()) Text(
                    time, style = MaterialTheme.typography.bodySmall, color = c.inkSoft, maxLines = 1,
                    modifier = Modifier.padding(start = 10.dp)
                )
            }
            val line = listOfNotNull(if (urgent) "Urgent" else null, lead, t.line).joinToString(" · ")
            Text(
                line,
                style = MaterialTheme.typography.bodyMedium.copy(textDirection = TextDirection.Content, textAlign = TextAlign.Left),
                color = if (urgent) c.warm else c.inkSoft, maxLines = 1, overflow = TextOverflow.Ellipsis,
                modifier = Modifier.fillMaxWidth().padding(top = 2.dp)
            )
        }
        if (trailing != null && roomy) {
            Spacer(Modifier.width(10.dp))
            ActionPill(trailing.first, onClick = trailing.second)
        }
        RowMenuButton(if (trailing != null && !roomy) menu.withFirst(MenuEntry(trailing.first, trailing.second)) else menu, t.title)
    }
    }
}

/** A suggestion's row: a tonal icon circle, what it would add, from where and when, its one action and ⋯ (Ask Dana, Dismiss); a tap opens it ([SuggestionDetail]). */
@Composable
private fun SuggestionRow(s: CallSuggestion, now: Long, busy: Boolean, appOf: (String) -> String?, actions: InboxActions) {
    val c = circuitColors
    val t = InboxModel.suggText(s, now, appOf)
    val hue = if (s.kind == "event") hues.sky else hues.plum
    // Narrow (the list beside the stage, the cover), the row keeps its words: Add moves into ⋯.
    BoxWithConstraints(Modifier.fillMaxWidth()) {
    val roomy = maxWidth >= 440.dp
    Row(
        Modifier.fillMaxWidth().clickable(onClickLabel = "Open") { actions.openSuggestion(s) }
            .heightIn(min = 72.dp).padding(start = 16.dp, end = 4.dp, top = 10.dp, bottom = 10.dp),
        verticalAlignment = Alignment.CenterVertically
    ) {
        Box(Modifier.size(40.dp).clip(CircleShape).background(hues.tint(hue)), contentAlignment = Alignment.Center) {
            Icon(if (s.kind == "event") Icons.Outlined.EventAvailable else Icons.Outlined.NotificationAdd, null, tint = hues.text(hue), modifier = Modifier.size(20.dp))
        }
        Spacer(Modifier.width(14.dp))
        ContentTitle(t.title, Modifier.weight(1f), supporting = t.line, titleColor = c.ink, supportingColor = c.inkSoft)
        if (roomy) {
            Spacer(Modifier.width(10.dp))
            ActionPill("Add", enabled = !busy) { actions.acceptSuggestion(s) }
        }
        OverflowMenu(
            listOf(MenuEntry(t.action) { actions.acceptSuggestion(s) }, MenuEntry("Edit, then add") { actions.openSuggestion(s) }, MenuEntry("Ask Dana") { actions.askSuggestion(s) }, MenuEntry("Dismiss") { actions.dismissSuggestions(listOf(s)) }),
            label = "More for ${t.title}"
        )
    }
    }
}

/**
 * An app's 40dp tile: its real launcher icon (synced from the phone's
 * notifications, [AppIcons]) over its letter on the app's hue
 * ([InboxModel.hue]: messaging teal, calendar sky…), as on the web.
 */
@Composable
fun AppTile(pkg: String, name: String, size: Dp = 40.dp) {
    val ctx = LocalContext.current.applicationContext
    val icon by produceState<ImageBitmap?>(AppIcons.cached(pkg)?.asImageBitmap(), pkg) {
        if (value == null) value = withContext(Dispatchers.IO) { AppIcons.load(ctx, pkg) }?.asImageBitmap()
    }
    val bmp = icon
    val hue = hues.of(InboxModel.hue(pkg))
    Box(
        Modifier.size(size).clearAndSetSemantics { }.clip(RoundedCornerShape(12.dp)).background(if (bmp == null) hues.tint(hue) else Color.Transparent),
        contentAlignment = Alignment.Center
    ) {
        if (bmp != null) Image(bmp, contentDescription = null, modifier = Modifier.fillMaxSize())
        else Text(
            InboxModel.initials(name).take(1), style = MaterialTheme.typography.titleMedium.copy(fontSize = (size.value * 0.42f).sp),
            fontWeight = FontWeight.SemiBold, color = hues.text(hue), maxLines = 1
        )
    }
}

/** A row that opens another view or page: its icon, name, one line, a chevron. */
@Composable
private fun LinkRow(title: String, line: String, icon: ImageVector, warm: Boolean = false, onClick: () -> Unit) {
    val c = circuitColors
    Row(
        Modifier.fillMaxWidth().clickable(onClick = onClick).heightIn(min = 72.dp).padding(start = 16.dp, end = 12.dp, top = 10.dp, bottom = 10.dp),
        verticalAlignment = Alignment.CenterVertically
    ) {
        Box(Modifier.size(40.dp).clip(CircleShape).background(MaterialTheme.colorScheme.surfaceContainerHighest), contentAlignment = Alignment.Center) {
            Icon(icon, contentDescription = null, tint = if (warm) c.warm else c.inkSoft, modifier = Modifier.size(20.dp))
        }
        Spacer(Modifier.width(14.dp))
        Column(Modifier.weight(1f)) {
            Text(title, style = MaterialTheme.typography.titleMedium, color = c.ink, maxLines = 1)
            Text(line, style = MaterialTheme.typography.bodyMedium, color = if (warm) c.warm else c.inkSoft, maxLines = 1, overflow = TextOverflow.Ellipsis)
        }
        Icon(Icons.AutoMirrored.Outlined.KeyboardArrowRight, contentDescription = null, tint = c.mute, modifier = Modifier.size(24.dp))
    }
}

/** Notification access is off: one warm row with the one thing to do. */
@Composable
private fun AccessRow(onAllow: () -> Unit) {
    val c = circuitColors
    GroupedSection {
        item(color = c.warmSurface) {
            Row(Modifier.fillMaxWidth().padding(start = 16.dp, end = 12.dp, top = 12.dp, bottom = 12.dp), verticalAlignment = Alignment.CenterVertically) {
                Icon(Icons.Outlined.NotificationsOff, null, tint = c.warm, modifier = Modifier.size(24.dp))
                Spacer(Modifier.width(14.dp))
                ContentTitle(
                    "Notification access is off", Modifier.weight(1f),
                    supporting = "Nothing new reaches Dana until you allow it.", titleColor = c.ink, supportingColor = c.inkSoft, titleLines = 2, supportingLines = 3
                )
                Spacer(Modifier.width(8.dp))
                TextButton(onClick = onAllow, modifier = Modifier.heightIn(min = 48.dp)) { Text("Allow", color = c.accent) }
            }
        }
    }
}

/** A region's one filled button. */
@Composable
internal fun FilledButton(text: String, modifier: Modifier = Modifier, enabled: Boolean = true, onClick: () -> Unit) {
    val c = circuitColors
    Button(
        onClick = onClick, enabled = enabled,
        colors = ButtonDefaults.buttonColors(containerColor = c.accentFilled, contentColor = c.onAccentFilled),
        modifier = modifier.heightIn(min = 48.dp)
    ) { Text(text, style = MaterialTheme.typography.labelLarge, maxLines = 1) }
}

/** A tonal button (every action after the region's one filled). */
@Composable
internal fun TonalButton(text: String, modifier: Modifier = Modifier, enabled: Boolean = true, onClick: () -> Unit) {
    val c = circuitColors
    Button(
        onClick = onClick, enabled = enabled,
        colors = ButtonDefaults.buttonColors(containerColor = c.accentTonal, contentColor = c.onAccentTonal),
        modifier = modifier.heightIn(min = 48.dp)
    ) { Text(text, style = MaterialTheme.typography.labelLarge.copy(textDirection = TextDirection.Content), maxLines = 1) }
}

@Composable
private fun Calm(title: String, line: String, modifier: Modifier = Modifier) {
    Column(modifier.padding(horizontal = GUTTER).padding(top = 24.dp, bottom = 10.dp)) {
        Text(title, style = MaterialTheme.typography.titleMedium, color = circuitColors.ink)
        Text(line, style = MaterialTheme.typography.bodyMedium, color = MaterialTheme.colorScheme.onSurfaceVariant, modifier = Modifier.padding(top = 2.dp))
    }
}

@Composable
private fun Quiet(text: String, modifier: Modifier = Modifier) {
    Text(text, style = MaterialTheme.typography.bodyMedium, color = MaterialTheme.colorScheme.onSurfaceVariant, modifier = modifier.padding(vertical = 16.dp))
}

// ---------------------------------------------------------------------------------------
// The detail
// ---------------------------------------------------------------------------------------

/**
 * One notification, all of it (the web's detail): who and the app with
 * when, ⋯; how Dana filed it ("Needs you · Important"); the whole message in
 * its own direction; the actions (Done filled, Snooze tonal, Ask Dana);
 * **On your phone** (Open on phone, the app's own buttons, "Reply as you…");
 * its suggestions; **Notifications from <app>** (the app's rule as one
 * single-choice list) and Stop capturing.
 */
@OptIn(ExperimentalLayoutApi::class)
@Composable
fun InboxDetail(
    n: PhoneNotification,
    view: InboxModel.View,
    rule: String?,
    suggestions: List<CallSuggestion>,
    busySuggestions: Set<String>,
    onBack: (() -> Unit)?,
    actions: InboxActions
) {
    val c = circuitColors
    val now = remember(n.id) { System.currentTimeMillis() }
    val t = InboxModel.rowText(n)
    val app = InboxModel.appName(n)
    var confirmStop by remember(n.packageName) { mutableStateOf(false) }
    Column(Modifier.fillMaxSize()) {
        // The page header's shape (48dp back arrow when stacked), with the app's tile: who it is from and the app with when.
        Row(
            Modifier.widthIn(max = 760.dp).fillMaxWidth().heightIn(min = 72.dp)
                .padding(start = if (onBack != null) 4.dp else 16.dp, end = 4.dp, top = 8.dp, bottom = 4.dp),
            verticalAlignment = Alignment.CenterVertically
        ) {
            if (onBack != null) {
                IconButton(onClick = onBack, modifier = Modifier.size(48.dp)) {
                    Icon(Icons.AutoMirrored.Filled.ArrowBack, contentDescription = "Back", tint = c.ink)
                }
                Spacer(Modifier.width(4.dp))
            }
            AppTile(n.packageName, app)
            Spacer(Modifier.width(14.dp))
            Column(Modifier.weight(1f)) {
                Text(
                    t.title,
                    style = MaterialTheme.typography.titleLarge.copy(fontSize = 22.sp, lineHeight = 28.sp, fontWeight = FontWeight.Medium,
                        textDirection = TextDirection.Content, textAlign = TextAlign.Left),
                    color = c.ink, maxLines = 1, overflow = TextOverflow.Ellipsis,
                    modifier = Modifier.fillMaxWidth().semantics { heading() }
                )
                Text(
                    listOf(app, InboxModel.whenLabel(n.postedAt, now)).filter { it.isNotBlank() }.joinToString(" · "),
                    style = MaterialTheme.typography.bodyMedium, color = c.inkSoft, maxLines = 1
                )
            }
            OverflowMenu(
                buildList {
                    add(MenuEntry("Open on phone") { actions.openOnPhone(n) })
                    add(MenuEntry("Ask Dana") { actions.askDana(n) })
                    add(MenuEntry("Mute this app") { actions.setRule(n, "mute") })
                    add(MenuEntry("Stop capturing $app…") { confirmStop = true })
                },
                label = "More for ${t.title}"
            )
        }
        Column(
            Modifier.weight(1f).widthIn(max = 720.dp).fillMaxWidth().verticalScroll(rememberScrollState())
                .padding(horizontal = GUTTER).padding(bottom = 32.dp)
        ) {
            val facts = InboxModel.statusLine(n, now)
            // Only "Needs you" is warm.
            if (facts.isNotEmpty()) Text(
                androidx.compose.ui.text.buildAnnotatedString {
                    if (facts.startsWith("Needs you")) {
                        pushStyle(androidx.compose.ui.text.SpanStyle(color = c.warm, fontWeight = FontWeight.Medium))
                        append("Needs you")
                        pop()
                        append(facts.removePrefix("Needs you"))
                    } else append(facts)
                },
                style = MaterialTheme.typography.bodyMedium, color = c.inkSoft, modifier = Modifier.padding(top = 4.dp)
            )
            // A subject that isn't who it's from (mail) heads the message.
            val own = n.title?.trim().orEmpty()
            if (own.isNotEmpty() && own != t.title && own != n.sender?.trim()) Text(
                own, style = MaterialTheme.typography.titleMedium.copy(textDirection = TextDirection.Content, textAlign = TextAlign.Start),
                color = c.ink, modifier = Modifier.fillMaxWidth().padding(top = 16.dp)
            )
            val body = n.text?.trim().orEmpty()
            if (body.isNotEmpty()) Text(
                (if (n.isGroup && !n.sender.isNullOrBlank() && n.sender != t.title) "${n.sender}: " else "") + body,
                style = MaterialTheme.typography.bodyLarge.copy(textDirection = TextDirection.Content, textAlign = TextAlign.Start, lineHeight = 26.sp),
                color = c.ink, modifier = Modifier.fillMaxWidth().padding(top = 12.dp)
            )
            n.transcript?.let { Transcript(it, Modifier.padding(top = 12.dp)) }

            FlowRow(
                Modifier.fillMaxWidth().padding(top = 20.dp), horizontalArrangement = Arrangement.spacedBy(8.dp),
                verticalArrangement = Arrangement.spacedBy(8.dp), itemVerticalAlignment = Alignment.CenterVertically
            ) {
                when (view) {
                    InboxModel.View.SNOOZED -> {
                        FilledButton("Wake now") { actions.wake(n) }
                        TonalButton("Dismiss") { actions.done(n) }
                    }
                    InboxModel.View.DISMISSED -> FilledButton("Back to the Inbox") { actions.restore(n) }
                    else -> {
                        FilledButton("Done") { actions.done(n) }
                        SnoozeButton { until -> actions.snooze(n, until) }
                    }
                }
                TextButton(onClick = { actions.askDana(n) }, modifier = Modifier.heightIn(min = 48.dp)) { Text("Ask Dana", color = c.accent) }
            }

            OnYourPhone(n, actions)

            val mine = suggestions.filter { it.fromNotification && it.sourceId == n.id }
            if (mine.isNotEmpty()) {
                SectionHeader("Dana suggests", Modifier.padding(top = 28.dp))
                GroupedSection {
                    mine.forEach { s -> item(key = s.id) { SuggestionRow(s, now, s.id in busySuggestions, { pkg -> app.takeIf { pkg == n.packageName } }, actions) } }
                }
            }

            SectionHeader("Notifications from ${isolate(app)}", Modifier.padding(top = 28.dp))
            val current = InboxModel.ruleOf(rule)
            GroupedSection {
                InboxModel.RULES.forEach { r ->
                    item(key = r.action) { RuleChoice(r, selected = r == current) { if (r != current) actions.setRule(n, r.action) } }
                }
            }
        }
    }
    if (confirmStop) androidx.compose.material3.AlertDialog(
        onDismissRequest = { confirmStop = false },
        title = { Text("Stop capturing ${isolate(app)}?") },
        text = { Text("Dana stops reading its notifications on this phone and forgets the ones it has. It stays listed under Settings → Apps → Never captured.") },
        confirmButton = {
            Button(
                onClick = { confirmStop = false; actions.stopCapturing(n) },
                colors = ButtonDefaults.buttonColors(containerColor = MaterialTheme.colorScheme.error, contentColor = MaterialTheme.colorScheme.onError)
            ) { Text("Stop capturing") }
        },
        dismissButton = { TextButton(onClick = { confirmStop = false }) { Text("Keep capturing") } }
    )
}

/** Snooze (tonal) opening the presets. */
@Composable
private fun SnoozeButton(onPick: (Long) -> Unit) {
    var open by remember { mutableStateOf(false) }
    Box {
        TonalButton("Snooze") { open = true }
        MenuSurface(open, onDismiss = { open = false }) { SnoozeItems { open = false; onPick(it) } }
    }
}

/**
 * On your phone: Open on phone and the app's own buttons (Mark as read…) as
 * tonal buttons, and "Reply as you…" while it is in the shade with a reply
 * button; otherwise one line on why its buttons are gone.
 */
@OptIn(ExperimentalLayoutApi::class)
@Composable
private fun OnYourPhone(n: PhoneNotification, actions: InboxActions) {
    val c = circuitColors
    val replyButton = remember(n.key) { PhoneNotificationActions.replyButton(n.key) }
    val buttons = remember(n.key) { PhoneNotificationActions.buttons(n.key) }
    var text by rememberSaveable(n.id) { mutableStateOf("") }
    SectionHeader("On your phone", Modifier.padding(top = 28.dp))
    GroupedSection {
        item {
            Column(Modifier.fillMaxWidth().padding(16.dp)) {
                FlowRow(horizontalArrangement = Arrangement.spacedBy(8.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
                    TonalButton("Open on phone") { actions.openOnPhone(n) }
                    buttons.forEach { b -> TonalButton(b) { actions.press(n, b) } }
                }
                if (replyButton != null) {
                    val send = {
                        if (text.isNotBlank()) {
                            actions.reply(n, text.trim())
                            text = ""
                        }
                    }
                    Row(Modifier.fillMaxWidth().padding(top = 12.dp), verticalAlignment = Alignment.CenterVertically) {
                        BasicTextField(
                            value = text, onValueChange = { text = it },
                            textStyle = MaterialTheme.typography.bodyLarge.copy(color = c.ink, textDirection = TextDirection.Content),
                            cursorBrush = SolidColor(c.accent), maxLines = 4,
                            keyboardOptions = KeyboardOptions(capitalization = KeyboardCapitalization.Sentences, imeAction = ImeAction.Send),
                            keyboardActions = KeyboardActions(onSend = { send() }),
                            modifier = Modifier.weight(1f),
                            decorationBox = { inner ->
                                Box(
                                    Modifier.fillMaxWidth().heightIn(min = 48.dp).clip(RoundedCornerShape(16.dp))
                                        .background(MaterialTheme.colorScheme.surfaceContainerHighest).padding(horizontal = 14.dp, vertical = 12.dp)
                                ) {
                                    if (text.isEmpty()) Text("${replyButton.replaceFirstChar { it.uppercase() }} as you…", style = MaterialTheme.typography.bodyLarge, color = c.mute)
                                    Box(Modifier.fillMaxWidth(), propagateMinConstraints = true) { inner() }
                                }
                            }
                        )
                        Spacer(Modifier.width(8.dp))
                        TonalButton("Send", enabled = text.isNotBlank()) { send() }
                    }
                } else Text(
                    if (buttons.isEmpty()) "No longer in your phone's notification shade, so it can't be answered from here. Open shows it in its app."
                    else "It can't be answered from here.",
                    style = MaterialTheme.typography.bodyMedium, color = c.inkSoft, modifier = Modifier.padding(top = 12.dp)
                )
            }
        }
    }
}

/** One choice of a single-choice list: the name and its sentence, the radio at the end; the whole row is the target. */
@Composable
private fun RuleChoice(rule: InboxModel.Rule, selected: Boolean, onPick: () -> Unit) {
    val c = circuitColors
    Row(
        Modifier.fillMaxWidth()
            .selectable(selected = selected, role = Role.RadioButton, onClick = onPick)
            .heightIn(min = 64.dp)
            .padding(start = 16.dp, end = 4.dp, top = 8.dp, bottom = 8.dp),
        verticalAlignment = Alignment.CenterVertically
    ) {
        Column(Modifier.weight(1f)) {
            Text(rule.label, style = MaterialTheme.typography.titleMedium, color = c.ink)
            Text(rule.hint, style = MaterialTheme.typography.bodyMedium, color = c.inkSoft)
        }
        RadioButton(selected = selected, onClick = null, colors = RadioButtonDefaults.colors(selectedColor = c.accent), modifier = Modifier.size(48.dp))
    }
}

/** A WhatsApp voice note's words: a teal start rule, "Voice note", the transcript. */
@Composable
internal fun Transcript(text: String, modifier: Modifier = Modifier) {
    val teal = hues.teal
    Column(
        modifier.fillMaxWidth().drawBehind {
            drawLine(teal, Offset(1.dp.toPx(), 0f), Offset(1.dp.toPx(), size.height), 2.dp.toPx())
        }.padding(start = 12.dp)
    ) {
        MetaLabel("Voice note", color = hues.text(teal))
        Text(text, style = MaterialTheme.typography.bodyMedium.copy(textDirection = TextDirection.Content, textAlign = contentEdge(text)), maxLines = 12, overflow = TextOverflow.Ellipsis,
            modifier = Modifier.fillMaxWidth().padding(top = 2.dp))
    }
}

/** The stage with nothing picked (unfolded): calm. */
@Composable
fun InboxNothingPicked(view: InboxModel.View, empty: Boolean) {
    Column(Modifier.padding(horizontal = 26.dp, vertical = 28.dp)) {
        Text(
            when {
                view == InboxModel.View.CHOICES -> "Your choices"
                empty -> "All clear."
                else -> "Pick a notification."
            },
            style = MaterialTheme.typography.titleLarge
        )
        Text(
            when {
                view == InboxModel.View.CHOICES -> "What Dana keeps quiet for you, the alerts it stopped, and what it offers to quiet. Everything here can be changed back."
                empty -> "Nothing is waiting on your phone."
                else -> "All of it opens here, with what you can do from your phone."
            },
            style = MaterialTheme.typography.bodyMedium,
            color = MaterialTheme.colorScheme.onSurfaceVariant
        )
    }
}

// ---------------------------------------------------------------------------------------
// Your choices
// ---------------------------------------------------------------------------------------

/**
 * Your choices (`GET /api/notifications/choices`): Dana's offers to keep an
 * app or a conversation quiet (Keep quiet; "Don't suggest this" in ⋯), the
 * kinds of alert Dana stopped (Alert again) or that alert again (⋯ Stop
 * alerting), and everything kept quiet (Let Dana decide). Each change has
 * Undo; nothing is hidden for good.
 */
@Composable
private fun ChoicesBody(choices: NotificationChoices, actions: InboxActions) {
    Column {
        if (choices.offers.isNotEmpty()) {
            SectionHeader("Dana suggests keeping quiet", Modifier.padding(top = 24.dp), meta = choices.offers.size.toString())
            GroupedSection {
                choices.offers.forEach { o ->
                    item {
                        ChoiceRow(
                            o.packageName, o.app,
                            title = if (o.sender.isNotEmpty()) "${isolate(o.sender)} · ${o.app}" else o.app,
                            line = o.reason,
                            primary = "Keep quiet" to { actions.answerOffer(o, true) },
                            more = listOf(MenuEntry("Don't suggest this") { actions.answerOffer(o, false) })
                        )
                    }
                }
            }
        }
        if (choices.alerts.isNotEmpty()) {
            SectionHeader("Alerts", Modifier.padding(top = 24.dp), meta = choices.alerts.size.toString())
            GroupedSection {
                choices.alerts.forEach { a ->
                    val stopped = a.state == "stopped"
                    item {
                        ChoiceRow(
                            a.packageName, a.app,
                            title = a.message,
                            line = if (stopped) "Dana stopped these alerts" else "You turned these alerts back on",
                            primary = if (stopped) "Alert again" to { actions.setAlertKind(a, "alerting") } else "Stop alerting" to { actions.setAlertKind(a, "stopped") },
                            more = emptyList()
                        )
                    }
                }
            }
        }
        SectionHeader("Kept quiet", Modifier.padding(top = 24.dp), meta = choices.quiet.size.takeIf { it > 0 }?.toString())
        if (choices.quiet.isEmpty()) Text(
            "Apps and conversations you keep quiet show here, to change later.",
            style = MaterialTheme.typography.bodyMedium, color = MaterialTheme.colorScheme.onSurfaceVariant
        )
        else GroupedSection {
            choices.quiet.forEach { q ->
                item {
                    ChoiceRow(
                        q.packageName, q.app,
                        title = if (q.sender.isNotEmpty()) "${isolate(q.sender)} · ${q.app}" else q.app,
                        line = (if (q.sender.isNotEmpty()) "This conversation goes to To clear" else "Everything from this app goes to To clear") +
                            (q.since?.let { s -> relativeAge(s).takeIf { it.isNotBlank() }?.let { " · since $it" } } ?: ""),
                        primary = "Let Dana decide" to { actions.letThrough(q) },
                        more = emptyList()
                    )
                }
            }
        }
    }
}

@Composable
private fun ChoiceRow(pkg: String, app: String, title: String, line: String, primary: Pair<String, () -> Unit>, more: List<MenuEntry>) {
    val c = circuitColors
    Row(
        Modifier.fillMaxWidth().heightIn(min = 72.dp).padding(start = 16.dp, end = if (more.isEmpty()) 12.dp else 4.dp, top = 10.dp, bottom = 10.dp),
        verticalAlignment = Alignment.CenterVertically
    ) {
        AppTile(pkg, app)
        Spacer(Modifier.width(14.dp))
        ContentTitle(title, Modifier.weight(1f), supporting = line, titleColor = c.ink, supportingColor = c.inkSoft)
        Spacer(Modifier.width(10.dp))
        ActionPill(primary.first, onClick = primary.second)
        if (more.isNotEmpty()) OverflowMenu(more, label = "More for $title")
    }
}
