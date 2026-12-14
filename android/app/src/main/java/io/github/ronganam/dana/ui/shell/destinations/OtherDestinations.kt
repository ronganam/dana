package io.github.ronganam.dana.ui.shell.destinations

import androidx.activity.compose.BackHandler
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.BasicTextField
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.Close
import androidx.compose.material.icons.outlined.WbSunny
import androidx.compose.material.icons.outlined.Search
import androidx.compose.material.icons.outlined.ShoppingCart
import androidx.compose.material.icons.outlined.AccountBalanceWallet
import androidx.compose.material.icons.outlined.FolderOpen
import androidx.compose.material.icons.outlined.Call
import androidx.compose.material.icons.outlined.People
import androidx.compose.material.icons.outlined.Autorenew
import androidx.compose.material.icons.outlined.History
import androidx.compose.material.icons.outlined.Person
import androidx.compose.material.icons.outlined.CalendarMonth
import androidx.compose.material.icons.outlined.Settings
import androidx.compose.material.icons.outlined.Home
import androidx.compose.material.icons.outlined.Extension
import androidx.compose.material.icons.outlined.Language
import io.github.ronganam.dana.ui.screens.now.IconCircle
import io.github.ronganam.dana.ui.screens.now.NowRowLayout
import io.github.ronganam.dana.ui.components.circuit.SectionHeader
import androidx.compose.ui.graphics.vector.ImageVector
import io.github.ronganam.dana.ui.components.circuit.LocalPageBack
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.draw.drawBehind
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.graphics.SolidColor
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.ImeAction
import androidx.compose.ui.text.input.TextFieldValue
import androidx.compose.ui.text.style.TextDirection
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.ui.graphics.Color
import io.github.ronganam.dana.ui.components.arrive
import io.github.ronganam.dana.ui.theme.hues
import io.github.ronganam.dana.ui.components.circuit.GroupRow
import io.github.ronganam.dana.ui.components.circuit.GroupedSection
import io.github.ronganam.dana.ui.components.circuit.PlaceHeader
import io.github.ronganam.dana.ui.shell.HeaderAsk
import io.github.ronganam.dana.ui.shell.SearchPane
import io.github.ronganam.dana.ui.theme.circuitColors
import io.github.ronganam.dana.ui.viewmodels.SearchController
import io.github.ronganam.dana.ui.screens.MemoryScreen
import io.github.ronganam.dana.ui.screens.SettingsScreen
import io.github.ronganam.dana.ui.screens.about.AboutScreen
import io.github.ronganam.dana.ui.shell.Destination
import io.github.ronganam.dana.ui.shell.LocalShellLayout
import io.github.ronganam.dana.ui.shell.PaneWindow
import io.github.ronganam.dana.ui.shell.ShellLayout
import io.github.ronganam.dana.ui.viewmodels.MainViewModel
import io.github.ronganam.dana.ui.viewmodels.MoreItem
import io.github.ronganam.dana.ui.viewmodels.Place

/**
 * More: Shopping, Money and Projects (each only with its addon: `shopping`,
 * `money`, `knowledge`), Calls, People, What Dana did, About you and
 * Settings (Open loops live in the Inbox). Shopping, Money, People, Calls and
 * Projects take over the place with their own list and stage, under a
 * "← More" link; the others open their screen in the stage
 * (full screen with "← More" on the cover). Settings takes the whole place (its
 * own page, back to More; unfolded too). The
 * weekly review from its notification; the old Memory screen only from a
 * "memory" route (previous-layout links), backing out to About you.
 */
@Composable
fun rememberMoreDestination(viewModel: MainViewModel): Destination {
    val shell = viewModel.shellController
    val item by shell.more.collectAsState()
    val addons by viewModel.addons.collectAsState()
    val toMore = { shell.selectMore(null) }
    // Its addon went away (turned off): back to More's list.
    LaunchedEffect(item, addons) {
        if ((item == MoreItem.SHOPPING && "shopping" !in addons) || (item == MoreItem.MONEY && "money" !in addons) ||
            (item == MoreItem.PROJECTS && "knowledge" !in addons) || (item == MoreItem.JOBS && JOBS_ADDON !in addons && addons.isNotEmpty()) ||
            (item == MoreItem.BROWSER && io.github.ronganam.dana.ui.viewmodels.BrowserController.ADDON !in addons)
        ) toMore()
    }
    return when (item) {
        MoreItem.SHOPPING -> takeOver(rememberShoppingDestination(viewModel), toMore)
        MoreItem.MONEY -> takeOver(rememberMoneyDestination(viewModel), toMore)
        MoreItem.PROJECTS -> takeOver(rememberProjectsDestination(viewModel), toMore)
        MoreItem.BROWSER -> takeOver(rememberBrowserDestination(viewModel), toMore)
        MoreItem.JOBS -> takeOver(rememberJobsDestination(viewModel), toMore)
        MoreItem.PEOPLE -> takeOver(rememberPeopleDestination(viewModel), toMore)
        MoreItem.CALLS -> takeOver(io.github.ronganam.dana.ui.screens.rememberCallsDestination(viewModel), toMore)
        // Settings is a page of its own: it takes the whole place (one pane, its back arrow to More), unfolded as on the cover.
        MoreItem.SETTINGS, MoreItem.SIGNALS -> Destination(
            place = Place.MORE,
            picked = true,
            onBack = { shell.clearPick(Place.MORE) },
            list = { SettingsPlace(viewModel, item!!) },
            stage = null,
            backable = true,
            askSlot = false
        )
        else -> Destination(
            place = Place.MORE,
            picked = item != null,
            onBack = { shell.clearPick(Place.MORE) },
            list = { MoreList(viewModel, item) },
            stage = { MoreStage(viewModel, item) },
            // Its header has the buttons (PlaceHeader's trailing slot).
            askSlot = false
        )
    }
}

/**
 * Settings (or its Signals page) in place of More: one pane with the page's
 * own header and back arrow (a Settings sub-page back to the hub, the hub
 * back to More), and Back doing the same.
 */
@Composable
private fun SettingsPlace(viewModel: MainViewModel, item: MoreItem) {
    val shell = viewModel.shellController
    val back = { shell.clearPick(Place.MORE) }
    androidx.activity.compose.BackHandler(onBack = back)
    PaneWindow(Modifier.fillMaxSize()) {
        if (item == MoreItem.SIGNALS) io.github.ronganam.dana.ui.screens.signals.SignalsScreen(viewModel, onBack = back)
        else SettingsScreen(
            viewModel, onBack = back, onOpenSignals = { shell.selectMore(MoreItem.SIGNALS) },
            onOpenActions = { shell.openActionsFromSettings() }
        )
    }
}

/**
 * A More item with its own list + stage, shown in place of More: its top
 * level's [io.github.ronganam.dana.ui.components.circuit.PageHeader] gets the
 * back arrow to More ([io.github.ronganam.dana.ui.components.circuit.LocalPageBack]),
 * and Back from its list returns to More.
 */
private fun takeOver(inner: Destination, toMore: () -> Unit) = Destination(
    place = Place.MORE,
    picked = inner.picked,
    onBack = { if (inner.backable) inner.onBack() else toMore() },
    list = {
        CompositionLocalProvider(io.github.ronganam.dana.ui.components.circuit.LocalPageBack provides toMore) { inner.list() }
    },
    stage = inner.stage,
    title = inner.title,
    kicker = inner.kicker,
    backable = true,
    wide = inner.wide,
    askSlot = false
)

/** One row of More: the item, what is in it in one line, and the items whose pages mark it as open. */
private class MoreRow(val item: MoreItem, val line: String, val matches: Set<MoreItem> = setOf(item))

/** More's Browser row: what waits on you or runs, else what it is. */
@Composable
private fun browserLine(viewModel: MainViewModel): String {
    val overview by viewModel.browserController.overview.collectAsState()
    val tasks = overview?.tasks.orEmpty()
    val waiting = tasks.count { it.status.waits }
    val running = tasks.count { it.status == io.github.ronganam.dana.data.browser.BrowserTaskStatus.RUNNING }
    return when {
        waiting > 0 -> if (waiting == 1) "1 task needs you" else "$waiting tasks need you"
        running > 0 -> if (running == 1) "Dana is browsing" else "$running tasks running"
        else -> "Watch Dana browse, or browse yourself"
    }
}

/** The jobs add-on's name in `/api/me`'s `addons`. */
internal const val JOBS_ADDON = "jobs"

/** More's Jobs row: what needs you, else how many Dana is on, else what a job is. */
@Composable
private fun jobsLine(viewModel: MainViewModel): String {
    val list by viewModel.jobsController.list.collectAsState()
    val l = list
    return when {
        l == null -> "Things Dana takes care of over days"
        l.counts.needsYou > 0 -> if (l.counts.needsYou == 1) "1 needs you" else "${l.counts.needsYou} need you"
        l.jobs.isNotEmpty() -> if (l.jobs.size == 1) "Dana is on 1 job" else "Dana is on ${l.jobs.size} jobs"
        else -> "Things Dana takes care of over days"
    }
}

/** "1 person" / "12 people". */
private fun count(n: Int, one: String, many: String) = if (n == 1) "1 $one" else "$n $many"

@Composable
private fun MoreList(viewModel: MainViewModel, selected: MoreItem?) {
    val shell = viewModel.shellController
    val calls by viewModel.callsController.calls.collectAsState()
    val people by viewModel.peopleController.people.collectAsState()
    val addons by viewModel.addons.collectAsState()
    val shoppingScreen by viewModel.shoppingController.screen.collectAsState()
    val nowPayload by viewModel.nowController.payload.collectAsState()
    val home = nowPayload?.home
    val toBuy = shoppingScreen?.takeIf { it.isActive }?.counts?.toBuy ?: 0
    val wide = LocalShellLayout.current != ShellLayout.STACKED
    LaunchedEffect(Unit) {
        viewModel.peopleController.fetch()
    }
    val yours = listOfNotNull(
        MoreRow(MoreItem.SHOPPING, if (toBuy > 0) "$toBuy to buy" else "Your shopping list").takeIf { "shopping" in addons },
        MoreRow(MoreItem.MONEY, "Spending, accounts and savings").takeIf { "money" in addons },
        MoreRow(MoreItem.PROJECTS, "Plans, decisions and files").takeIf { "knowledge" in addons },
        MoreRow(MoreItem.JOBS, jobsLine(viewModel)).takeIf { JOBS_ADDON in addons },
        MoreRow(MoreItem.BROWSER, browserLine(viewModel)).takeIf { io.github.ronganam.dana.ui.viewmodels.BrowserController.ADDON in addons },
        MoreRow(MoreItem.PEOPLE, if (people.isNotEmpty()) count(people.size, "person", "people") else "The people in your life"),
        MoreRow(MoreItem.CALLS, if (calls.isNotEmpty()) count(calls.size, "call recorded", "calls recorded") else "Your recorded calls and their notes"),
        home?.let { h ->
            val on = h.pinned.count { it.isOn == true }
            MoreRow(MoreItem.HOME, if (h.pinned.isEmpty()) "Pin the lights and switches you use" else "${if (on == 0) "All off" else "$on on"} · ${count(h.pinned.size, "control", "controls")}")
        }
    )
    // Today's briefing and the weekly review: full pages over the shell.
    val briefing by viewModel.reviewController.briefing.collectAsState()
    val review by viewModel.reviewController.review.collectAsState()
    LaunchedEffect(Unit) {
        viewModel.reviewController.fetchBriefing()
        viewModel.reviewController.fetch()
    }
    val today = java.time.LocalDate.now().toString()
    val days = listOfNotNull(
        MoreRow(MoreItem.BRIEFING, briefing?.takeIf { it.date == today && it.headline.isNotBlank() }?.headline ?: "Your day in one page"),
        MoreRow(MoreItem.REVIEW, review?.let { r ->
            val open = r.items.size
            when {
                r.status == "pending" && open > 0 -> if (open == 1) "1 thing to decide" else "$open things to decide"
                r.status == "applied" -> "Done for this week"
                else -> null
            }
        } ?: "Every Saturday evening").takeIf { "tasks" in addons }
    )
    val dana = listOf(
        MoreRow(MoreItem.ACTIONS, "Things she did on her own, each with undo"),
        MoreRow(MoreItem.ABOUT, "What Dana knows about you", setOf(MoreItem.ABOUT, MoreItem.MEMORY, MoreItem.SETUP)),
        MoreRow(MoreItem.SETTINGS, "Server, notifications, voice and calls", setOf(MoreItem.SETTINGS, MoreItem.SIGNALS))
    )
    // Add-ons' own screens (server docs/screens.md): whatever the user's add-ons describe, none named here.
    val screens = viewModel.addonScreensController
    val addonEntries by screens.entries.collectAsState()
    val addonOpen by shell.addonScreen.collectAsState()
    LaunchedEffect(addons) { screens.fetchEntries() }
    val search by viewModel.searchController.state.collectAsState()
    val query = shell.searchDraft.text
    Column(Modifier.fillMaxSize()) {
        // The header buttons (folded: the conversation and Ask Dana) on the 16dp margin, as on every place.
        PlaceHeader("More", supporting = "Your things and Dana's settings", trailing = if (!wide) ({ HeaderAsk(viewModel, conversation = true) }) else null)
        // Search your things: reminders, calls, people, notes, notifications, shopping (GET /api/search).
        SearchField(
            value = shell.searchDraft,
            onChange = { shell.searchDraft = it },
            modifier = Modifier.padding(start = 16.dp, end = 16.dp, top = 16.dp, bottom = 8.dp)
        )
        if (SearchController.isSearchable(query)) {
            BackHandler { shell.searchDraft = TextFieldValue("") }
            Box(Modifier.weight(1f).fillMaxWidth()) {
                SearchPane(
                    query = query,
                    state = search,
                    wide = false,
                    onResult = { r ->
                        shell.searchDraft = TextFieldValue("")
                        viewModel.openSearchResult(r)
                    },
                    onAsk = {
                        shell.openThread()
                        if (viewModel.chatController.sendChatMessage(query.trim())) shell.searchDraft = TextFieldValue("")
                    },
                    onRetry = { viewModel.searchController.retry() }
                )
            }
        } else Column(Modifier.weight(1f).fillMaxWidth().verticalScroll(rememberScrollState()).padding(start = 16.dp, end = 16.dp, top = 8.dp, bottom = 24.dp)) {
            MoreGroup("Your things", yours, selected, wide, 0) { shell.selectMore(it) }
            if (addonEntries.isNotEmpty()) AddonGroup(
                addonEntries, open = addonOpen?.takeIf { wide && selected == MoreItem.ADDON }, arriveFrom = yours.size,
                modifier = Modifier.padding(top = 24.dp)
            ) { shell.openAddonScreen(it.ref) }
            MoreGroup("Your days", days, selected, wide, yours.size, Modifier.padding(top = 24.dp)) { shell.selectMore(it) }
            MoreGroup("Dana", dana, selected, wide, yours.size + days.size, Modifier.padding(top = 24.dp)) { shell.selectMore(it) }
        }
    }
}

/** A titled group of More's rows; unfolded, the open item's row is marked (the accent tint and bar). */
@Composable
private fun MoreGroup(title: String, rows: List<MoreRow>, selected: MoreItem?, wide: Boolean, arriveFrom: Int, modifier: Modifier = Modifier, onSelect: (MoreItem) -> Unit) {
    val c = circuitColors
    Column(modifier.fillMaxWidth()) {
        SectionHeader(title)
        Spacer(Modifier.height(4.dp))
        GroupedSection {
            rows.forEachIndexed { index, r ->
                item(key = r.item, modifier = Modifier.arrive("more", arriveFrom + index)) {
                    NowRowLayout(
                        title = r.item.label,
                        supporting = r.line,
                        leading = { IconCircle(r.item.icon(), c.accent) },
                        selected = wide && selected in r.matches,
                        onClick = { onSelect(r.item) }
                    )
                }
            }
        }
    }
}

/** "Add-ons": a row per screen the user's add-ons list (its icon from Dana's set, its title and one line). */
@Composable
private fun AddonGroup(
    entries: List<io.github.ronganam.dana.data.models.AddonScreenEntry>,
    open: io.github.ronganam.dana.data.models.ScreenRef?,
    arriveFrom: Int,
    modifier: Modifier = Modifier,
    onSelect: (io.github.ronganam.dana.data.models.AddonScreenEntry) -> Unit
) {
    val c = circuitColors
    Column(modifier.fillMaxWidth()) {
        SectionHeader("Add-ons")
        Spacer(Modifier.height(4.dp))
        GroupedSection {
            entries.forEachIndexed { index, e ->
                item(key = "addon:${e.addon}/${e.id}", modifier = Modifier.arrive("more", arriveFrom + index)) {
                    NowRowLayout(
                        title = e.title,
                        supporting = e.text.ifBlank { null },
                        leading = {
                            Box(Modifier.size(40.dp).clip(CircleShape).background(hues.tint(c.accent)), contentAlignment = Alignment.Center) {
                                Icon(
                                    androidx.compose.ui.res.painterResource(io.github.ronganam.dana.push.LiveActivities.icon(e.icon)),
                                    contentDescription = null, tint = c.accent, modifier = Modifier.size(22.dp)
                                )
                            }
                        },
                        selected = open?.addon == e.addon && open.id == e.id,
                        onClick = { onSelect(e) }
                    )
                }
            }
        }
    }
}

/** A More item's icon (Material Symbols, outlined). */
private fun MoreItem.icon(): ImageVector = when (this) {
    MoreItem.SHOPPING -> Icons.Outlined.ShoppingCart
    MoreItem.MONEY -> Icons.Outlined.AccountBalanceWallet
    MoreItem.PROJECTS -> Icons.Outlined.FolderOpen
    MoreItem.BROWSER -> Icons.Outlined.Language
    MoreItem.JOBS -> io.github.ronganam.dana.ui.screens.jobs.JobGlyph
    MoreItem.CALLS -> Icons.Outlined.Call
    MoreItem.PEOPLE -> Icons.Outlined.People
    MoreItem.LOOPS -> Icons.Outlined.Autorenew
    MoreItem.ACTIONS -> Icons.Outlined.History
    MoreItem.ABOUT, MoreItem.MEMORY -> Icons.Outlined.Person
    MoreItem.REVIEW -> Icons.Outlined.CalendarMonth
    MoreItem.BRIEFING -> Icons.Outlined.WbSunny
    MoreItem.SETUP -> Icons.Outlined.Person
    MoreItem.HOME -> Icons.Outlined.Home
    MoreItem.SETTINGS, MoreItem.SIGNALS -> Icons.Outlined.Settings
    MoreItem.ADDON -> Icons.Outlined.Extension
}

/** More's search field: a tonal pill with a search icon and × to clear. */
@Composable
private fun SearchField(value: TextFieldValue, onChange: (TextFieldValue) -> Unit, modifier: Modifier = Modifier) {
    val c = circuitColors
    BasicTextField(
        value = value,
        onValueChange = onChange,
        singleLine = true,
        textStyle = MaterialTheme.typography.bodyLarge.copy(color = c.ink, textDirection = TextDirection.Content),
        cursorBrush = SolidColor(c.accent),
        keyboardOptions = KeyboardOptions(imeAction = ImeAction.Search),
        modifier = modifier.fillMaxWidth(),
        decorationBox = { inner ->
            Row(
                Modifier.fillMaxWidth().heightIn(min = 48.dp).clip(RoundedCornerShape(24.dp))
                    .background(MaterialTheme.colorScheme.surfaceContainerHigh).padding(start = 14.dp, end = 4.dp),
                verticalAlignment = Alignment.CenterVertically
            ) {
                Icon(Icons.Outlined.Search, contentDescription = null, tint = c.inkSoft, modifier = Modifier.size(20.dp))
                Box(Modifier.weight(1f).padding(horizontal = 12.dp)) {
                    if (value.text.isEmpty()) Text("Search reminders, calls, people…", style = MaterialTheme.typography.bodyLarge, color = c.mute, maxLines = 1, overflow = TextOverflow.Ellipsis)
                    // The field fills its box, so typed Hebrew starts at the right.
                    androidx.compose.foundation.layout.Box(Modifier.fillMaxWidth(), propagateMinConstraints = true) { inner() }
                }
                if (value.text.isNotEmpty()) IconButton(onClick = { onChange(TextFieldValue("")) }, modifier = Modifier.size(40.dp)) {
                    Icon(Icons.Filled.Close, contentDescription = "Clear the search", tint = c.inkSoft, modifier = Modifier.size(18.dp))
                }
            }
        }
    )
}

@Composable
private fun MoreStage(viewModel: MainViewModel, item: MoreItem?) {
    val stacked = LocalShellLayout.current == ShellLayout.STACKED
    if (item == null) {
        // Unfolded with nothing open: one plain line (docs/design.md §3, Empty state).
        Text(
            "What you pick in More opens here.",
            style = MaterialTheme.typography.bodyLarge,
            color = circuitColors.inkSoft,
            modifier = Modifier.padding(horizontal = 24.dp, vertical = 28.dp)
        )
    } else MoreItemStage(viewModel, item, stacked)
}

/**
 * One More item's page. Each page draws its own PageHeader: the back arrow on
 * the cover (null unfolded, where the page sits beside More's list), always
 * for the pages reached from another page (Settings' Signals, About you's
 * Memory, the weekly review). [LocalPageBack] carries the same back for the
 * pages that don't take it as a parameter (Calls).
 */
@Composable
private fun MoreItemStage(viewModel: MainViewModel, item: MoreItem, stacked: Boolean) {
    val shell = viewModel.shellController
    val back = { shell.clearPick(Place.MORE) }
    val coverBack = if (stacked) back else null
    CompositionLocalProvider(LocalPageBack provides coverBack) {
        PaneWindow(Modifier.fillMaxSize()) {
            when (item) {
                // They take over the place (rememberMoreDestination); never shown in this stage.
                MoreItem.SHOPPING, MoreItem.MONEY, MoreItem.PROJECTS, MoreItem.BROWSER, MoreItem.JOBS, MoreItem.PEOPLE, MoreItem.CALLS -> Unit
                MoreItem.MEMORY -> MemoryScreen(viewModel, onBack = back)
                MoreItem.ABOUT -> AboutScreen(viewModel, onBack = coverBack, onOpenSetup = { shell.openSetupFromAbout() })
                // From About you (Back returns there) or Now's "Dana needs setup" row.
                MoreItem.SETUP -> io.github.ronganam.dana.ui.screens.about.SetupScreen(viewModel, onBack = if (stacked || shell.setupFromAbout) back else null)
                // A row of More: its back goes there; a Settings sub-page always has its own (to Settings).
                MoreItem.SETTINGS -> SettingsScreen(
                    viewModel, onBack = coverBack, onOpenSignals = { shell.selectMore(MoreItem.SIGNALS) },
                    onOpenActions = { shell.openActionsFromSettings() }
                )
                // Open loops live in the Inbox now; an old pick of this item still shows them.
                MoreItem.LOOPS -> io.github.ronganam.dana.ui.screens.loops.LoopsScreen(viewModel, onBack = coverBack)
                MoreItem.ACTIONS -> io.github.ronganam.dana.ui.screens.actions.ActionLogScreen(viewModel, onBack = if (stacked || shell.actionsFromSettings) back else null)
                // Reached from Settings, so Back returns there.
                MoreItem.SIGNALS -> io.github.ronganam.dana.ui.screens.signals.SignalsScreen(viewModel, onBack = back)
                // Full pages over the shell (ShellController.selectMore opens them); never shown in this stage.
                MoreItem.BRIEFING, MoreItem.REVIEW -> Unit
                MoreItem.ADDON -> {
                    val ref by shell.addonScreen.collectAsState()
                    val screens = viewModel.addonScreensController
                    // Opened from More's row or a link; a fold / unfold keeps the screens opened from it.
                    LaunchedEffect(ref) {
                        val r = ref
                        val first = screens.stack.value.firstOrNull()?.ref
                        if (r != null && (first == null || first.addon != r.addon || first.id != r.id)) screens.open(r)
                    }
                    io.github.ronganam.dana.ui.screens.addons.AddonScreenView(screens, onBack = coverBack)
                }
                MoreItem.HOME -> {
                    val homeState = rememberHomeState(viewModel)
                    LaunchedEffect(Unit) { viewModel.nowController.refresh() }
                    io.github.ronganam.dana.ui.screens.now.HomeControlsPage(homeState.home, homeState.handlers, onBack = coverBack)
                }
            }
        }
    }
}
