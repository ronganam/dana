package io.github.ronganam.dana.ui.shell.destinations

import androidx.activity.compose.BackHandler
import androidx.compose.foundation.background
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
import androidx.compose.material.icons.outlined.Notifications
import androidx.compose.material.icons.outlined.Visibility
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
import androidx.compose.ui.graphics.SolidColor
import androidx.compose.ui.text.input.ImeAction
import androidx.compose.ui.text.input.TextFieldValue
import androidx.compose.ui.text.style.TextDirection
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.graphics.Color
import io.github.ronganam.dana.ui.components.arrive
import io.github.ronganam.dana.ui.components.circuit.GroupedSection
import io.github.ronganam.dana.ui.components.circuit.PlaceHeader
import io.github.ronganam.dana.ui.shell.SearchPane
import io.github.ronganam.dana.ui.theme.circuitColors
import io.github.ronganam.dana.ui.viewmodels.SearchController
import io.github.ronganam.dana.ui.screens.MemoryScreen
import io.github.ronganam.dana.ui.screens.SettingsScreen
import io.github.ronganam.dana.ui.screens.about.AboutScreen
import io.github.ronganam.dana.data.models.Task
import io.github.ronganam.dana.ui.screens.reminders.isOpen
import io.github.ronganam.dana.ui.screens.reminders.listSummary
import io.github.ronganam.dana.ui.screens.reminders.momentSections
import io.github.ronganam.dana.data.watches.kickerWords
import io.github.ronganam.dana.data.models.AddonScreenEntry
import io.github.ronganam.dana.data.models.ScreenRef
import io.github.ronganam.dana.ui.screens.addons.AddonScreenView
import io.github.ronganam.dana.ui.screens.addons.ScreenIcon
import io.github.ronganam.dana.ui.shell.Destination
import io.github.ronganam.dana.ui.shell.LibraryPlaces
import io.github.ronganam.dana.ui.shell.LocalShellLayout
import io.github.ronganam.dana.ui.shell.PaneWindow
import io.github.ronganam.dana.ui.shell.ShellLayout
import io.github.ronganam.dana.ui.viewmodels.MainViewModel
import io.github.ronganam.dana.ui.viewmodels.LibraryItem
import io.github.ronganam.dana.ui.viewmodels.Place
import io.github.ronganam.dana.ui.viewmodels.ShellController

/**
 * The Library: every other screen by name, Settings last (server docs/day.md,
 * "The places"). Reminders, Watching, Shopping, Money and Projects (each only
 * with its addon), Jobs, Browser, People and Calls take over the place with
 * their own list and stage, and a back arrow to the Library; the others open
 * their screen in the stage (full screen on the cover). Settings takes the
 * whole place as one page, unfolded too; Signals, Dana's setup and What Dana
 * did open from it and come back to it. The old Memory screen only from a
 * "memory" route (previous-layout links), backing out to About you.
 */
@Composable
fun rememberLibraryDestination(viewModel: MainViewModel): Destination {
    val shell = viewModel.shellController
    val item by shell.library.collectAsState()
    val addons by viewModel.addons.collectAsState()
    val toLibrary = { shell.selectLibrary(null) }
    // Its addon went away (turned off): back to the Library's list.
    LaunchedEffect(item, addons) {
        if ((item == LibraryItem.SHOPPING && "shopping" !in addons) || (item == LibraryItem.MONEY && "money" !in addons) ||
            (item == LibraryItem.PROJECTS && "knowledge" !in addons) || (item == LibraryItem.JOBS && JOBS_ADDON !in addons && addons.isNotEmpty()) ||
            (item == LibraryItem.BROWSER && io.github.ronganam.dana.ui.viewmodels.BrowserController.ADDON !in addons)
        ) toLibrary()
    }
    // Back leaves for where it was opened: the Day, else the Library's list.
    val leave = { if (!shell.backToDay()) toLibrary() }
    val dest = when (item) {
        LibraryItem.REMINDERS -> takeOver(rememberRemindersDestination(viewModel), shell, leave)
        LibraryItem.WATCHING -> takeOver(rememberWatchingDestination(viewModel), shell, leave)
        LibraryItem.SHOPPING -> takeOver(rememberShoppingDestination(viewModel), shell, leave)
        LibraryItem.MONEY -> takeOver(rememberMoneyDestination(viewModel), shell, leave)
        LibraryItem.PROJECTS -> takeOver(rememberProjectsDestination(viewModel), shell, leave)
        LibraryItem.BROWSER -> takeOver(rememberBrowserDestination(viewModel), shell, leave)
        LibraryItem.JOBS -> takeOver(rememberJobsDestination(viewModel), shell, leave)
        LibraryItem.PEOPLE -> takeOver(rememberPeopleDestination(viewModel), shell, leave)
        LibraryItem.CALLS -> takeOver(io.github.ronganam.dana.ui.screens.rememberCallsDestination(viewModel), shell, leave)
        // Settings is a page of its own: it takes the whole place (one pane, its back arrow to the Library), unfolded as on the cover.
        LibraryItem.SETTINGS, LibraryItem.SIGNALS -> Destination(
            place = Place.LIBRARY,
            picked = true,
            onBack = { shell.clearPick(Place.LIBRARY) },
            list = { SettingsPlace(viewModel, item!!) },
            stage = null,
            backable = true
        )
        else -> Destination(
            place = Place.LIBRARY,
            picked = item != null,
            onBack = { shell.clearPick(Place.LIBRARY) },
            list = { LibraryList(viewModel, item) },
            stage = { LibraryStage(viewModel, item) }
        )
    }
    // One thing opened on the Day and closed any other way (its own arrow, Done, Delete): the Day, not that screen's list.
    val stacked = LocalShellLayout.current == ShellLayout.STACKED
    var open by remember(item) { mutableStateOf(false) }
    LaunchedEffect(item, stacked, dest.picked) {
        if (stacked && open && !dest.picked && shell.dayReturn == ShellController.DayReturn.ITEM) shell.backToDay()
        open = stacked && dest.picked
    }
    return dest
}

/**
 * Settings (or its Signals page) in place of the Library: one pane with the page's
 * own header and back arrow (a Settings sub-page back to the hub, the hub
 * back to the Library), and Back doing the same.
 */
@Composable
private fun SettingsPlace(viewModel: MainViewModel, item: LibraryItem) {
    val shell = viewModel.shellController
    val back = { shell.clearPick(Place.LIBRARY) }
    androidx.activity.compose.BackHandler(onBack = back)
    PaneWindow(Modifier.fillMaxSize()) {
        if (item == LibraryItem.SIGNALS) io.github.ronganam.dana.ui.screens.signals.SignalsScreen(viewModel, onBack = back)
        else SettingsScreen(
            viewModel, onBack = back, onOpenSignals = { shell.selectLibrary(LibraryItem.SIGNALS) },
            onOpenActions = { shell.openFrom(LibraryItem.SETTINGS, LibraryItem.ACTIONS) },
            onOpenSetup = { shell.openFrom(LibraryItem.SETTINGS, LibraryItem.SETUP) }
        )
    }
}

/**
 * A Library item with its own list + stage, shown in place of the Library: its
 * header gets the back arrow ([LocalPageBack]), and Back from its list [leave]s
 * it (one thing opened on the Day: from that thing).
 */
private fun takeOver(inner: Destination, shell: ShellController, leave: () -> Unit) = Destination(
    place = Place.LIBRARY,
    picked = inner.picked,
    onBack = {
        val fromDay = shell.dayReturn == ShellController.DayReturn.ITEM
        if (inner.backable) inner.onBack()
        if (!inner.backable || fromDay) leave()
    },
    list = { CompositionLocalProvider(LocalPageBack provides leave) { inner.list() } },
    stage = inner.stage,
    backable = true,
    dayView = inner.dayView,
    listWidth = inner.listWidth
)

/**
 * One row of the Library: one of the app's [item]s or an add-on's [screen], and one line under its name: what is in
 * it now, else the server's few words, else nothing ([warm]: something there needs you). [matches]: the items whose
 * pages mark it as open.
 */
private class LibraryRow(
    val item: LibraryItem?, val line: String?, val warm: Boolean = false, val matches: Set<LibraryItem> = setOfNotNull(item),
    val screen: AddonScreenEntry? = null
)

/** The Browser row: what waits on you or runs. */
@Composable
private fun browserLine(viewModel: MainViewModel): String? {
    val overview by viewModel.browserController.overview.collectAsState()
    val tasks = overview?.tasks.orEmpty()
    val waiting = tasks.count { it.status.waits }
    val running = tasks.count { it.status == io.github.ronganam.dana.data.browser.BrowserTaskStatus.RUNNING }
    return when {
        waiting > 0 -> if (waiting == 1) "1 task needs you" else "$waiting tasks need you"
        running > 0 -> if (running == 1) "Dana is browsing" else "$running tasks running"
        else -> null
    }
}

/** The jobs add-on's name in `/api/me`'s `addons`. */
internal const val JOBS_ADDON = "jobs"

/** The Jobs row: what needs you, else how many Dana is on. */
@Composable
private fun jobsLine(viewModel: MainViewModel): String? {
    val list by viewModel.jobsController.list.collectAsState()
    val l = list
    return when {
        l == null -> null
        l.counts.needsYou > 0 -> if (l.counts.needsYou == 1) "1 needs you" else "${l.counts.needsYou} need you"
        l.jobs.isNotEmpty() -> if (l.jobs.size == 1) "Dana is on 1 job" else "Dana is on ${l.jobs.size} jobs"
        else -> null
    }
}

/** "1 person" / "12 people". */
private fun count(n: Int, one: String, many: String) = if (n == 1) "1 $one" else "$n $many"

@Composable
private fun LibraryList(viewModel: MainViewModel, selected: LibraryItem?) {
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
    val tasks by viewModel.tasksController.tasks.collectAsState()
    val watches by viewModel.watchingController.watches.collectAsState()
    // Add-ons' own screens (server docs/screens.md): whatever the user's add-ons describe, none named here.
    val screens = viewModel.addonScreensController
    val addonEntries by screens.entries.collectAsState()
    val pages by screens.pages.collectAsState()
    val addonOpen by shell.addonScreen.collectAsState()
    LaunchedEffect(addons) { screens.fetchEntries() }
    // What is in each of the app's own places right now; null: the server's few words for it.
    val lines = mapOf(
        LibraryItem.REMINDERS to remember(tasks) { reminderWords(tasks) },
        LibraryItem.WATCHING to if (watches.isEmpty()) null else kickerWords(watches),
        LibraryItem.SHOPPING to if (toBuy > 0) "$toBuy to buy" else null,
        LibraryItem.JOBS to jobsLine(viewModel),
        LibraryItem.BROWSER to browserLine(viewModel),
        LibraryItem.PEOPLE to if (people.isNotEmpty()) count(people.size, "person", "people") else null,
        LibraryItem.CALLS to if (calls.isNotEmpty()) count(calls.size, "call recorded", "calls recorded") else null,
        LibraryItem.HOME to home?.let { h ->
            val on = h.pinned.count { it.isOn == true }
            if (h.pinned.isEmpty()) "Pin the lights and switches you use" else "${if (on == 0) "All off" else "$on on"} · ${count(h.pinned.size, "control", "controls")}"
        }
    )
    val items = listOfNotNull(
        LibraryItem.REMINDERS.takeIf { "tasks" in addons || addons.isEmpty() },
        LibraryItem.WATCHING,
        LibraryItem.SHOPPING.takeIf { "shopping" in addons },
        LibraryItem.MONEY.takeIf { "money" in addons },
        LibraryItem.PROJECTS.takeIf { "knowledge" in addons },
        LibraryItem.JOBS.takeIf { JOBS_ADDON in addons },
        LibraryItem.BROWSER.takeIf { io.github.ronganam.dana.ui.viewmodels.BrowserController.ADDON in addons },
        LibraryItem.PEOPLE,
        LibraryItem.CALLS,
        LibraryItem.ABOUT,
        LibraryItem.HOME.takeIf { home != null }
    )
    val yours = LibraryPlaces.list(items, addonEntries, pages).map { e ->
        LibraryRow(
            e.item, e.item?.let(lines::get) ?: e.text.ifBlank { null }, screen = e.screen,
            matches = if (e.item == LibraryItem.ABOUT) setOf(LibraryItem.ABOUT, LibraryItem.MEMORY) else setOfNotNull(e.item)
        )
    }
    // Today's briefing and the weekly review: full pages over the shell.
    val briefing by viewModel.reviewController.briefing.collectAsState()
    val review by viewModel.reviewController.review.collectAsState()
    LaunchedEffect(Unit) {
        viewModel.reviewController.fetchBriefing()
        viewModel.reviewController.fetch()
    }
    val today = java.time.LocalDate.now().toString()
    val days = listOfNotNull(
        LibraryRow(LibraryItem.BRIEFING, briefing?.takeIf { it.date == today && it.headline.isNotBlank() }?.headline ?: "Your day in one page"),
        LibraryRow(LibraryItem.REVIEW, review?.let { r ->
            val open = r.items.size
            when {
                r.status == "pending" && open > 0 -> if (open == 1) "1 thing to decide" else "$open things to decide"
                r.status == "applied" -> "Done for this week"
                else -> null
            }
        } ?: "Every Saturday evening").takeIf { "tasks" in addons }
    )
    val toFix = nowPayload?.setup.orEmpty().size
    val dana = listOf(
        LibraryRow(LibraryItem.ACTIONS, "Things she did on her own, each with undo"),
        LibraryRow(
            LibraryItem.SETTINGS,
            // Dana's own setup shows here with its count, not on the Day.
            when (toFix) { 0 -> "Server, notifications, voice and calls"; 1 -> "1 thing to fix"; else -> "$toFix things to fix" },
            warm = toFix > 0, matches = setOf(LibraryItem.SETTINGS, LibraryItem.SIGNALS, LibraryItem.SETUP)
        )
    )
    val search by viewModel.searchController.state.collectAsState()
    val query = shell.searchDraft.text
    Column(Modifier.fillMaxSize()) {
        PlaceHeader("Library", supporting = "Your things and Dana's settings")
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
            val open = addonOpen?.takeIf { selected == LibraryItem.ADDON }
            val select = { r: LibraryRow -> if (r.screen != null) shell.openAddonScreen(r.screen.ref) else r.item?.let(shell::selectLibrary); Unit }
            LibraryGroup("Your things", yours, selected, open, wide, 0, onSelect = select)
            LibraryGroup("Your days", days, selected, open, wide, yours.size, Modifier.padding(top = 24.dp), select)
            LibraryGroup("Dana", dana, selected, open, wide, yours.size + days.size, Modifier.padding(top = 24.dp), select)
        }
    }
}

/** The Reminders row: how many are open, and late ones first. */
private fun reminderWords(tasks: List<Task>): String {
    val open = tasks.filter(::isOpen)
    if (open.isEmpty()) return "Nothing to remember"
    return listSummary(momentSections(open, java.time.LocalDateTime.now()))
}

/** A titled group of the Library's rows; unfolded, the open row is marked (the accent tint and bar). [open]: the add-on's screen shown. */
@Composable
private fun LibraryGroup(
    title: String, rows: List<LibraryRow>, selected: LibraryItem?, open: ScreenRef?, wide: Boolean, arriveFrom: Int,
    modifier: Modifier = Modifier, onSelect: (LibraryRow) -> Unit
) {
    val c = circuitColors
    Column(modifier.fillMaxWidth()) {
        SectionHeader(title)
        Spacer(Modifier.height(4.dp))
        GroupedSection {
            rows.forEachIndexed { index, r ->
                item(key = r.screen?.let { "addon:${it.addon}/${it.id}" } ?: r.item!!, modifier = Modifier.arrive("library", arriveFrom + index)) {
                    NowRowLayout(
                        title = r.screen?.title ?: r.item!!.label,
                        supporting = r.line,
                        supportingColor = if (r.warm) c.warm else Color.Unspecified,
                        leading = { if (r.screen != null) ScreenIcon(r.screen.icon) else IconCircle(r.item!!.icon(), c.accent) },
                        selected = wide && if (r.screen != null) open?.addon == r.screen.addon && open.id == r.screen.id else selected in r.matches,
                        onClick = { onSelect(r) }
                    )
                }
            }
        }
    }
}

/** A Library item's icon (Material Symbols, outlined). */
private fun LibraryItem.icon(): ImageVector = when (this) {
    LibraryItem.REMINDERS -> Icons.Outlined.Notifications
    LibraryItem.WATCHING -> Icons.Outlined.Visibility
    LibraryItem.SHOPPING -> Icons.Outlined.ShoppingCart
    LibraryItem.MONEY -> Icons.Outlined.AccountBalanceWallet
    LibraryItem.PROJECTS -> Icons.Outlined.FolderOpen
    LibraryItem.BROWSER -> Icons.Outlined.Language
    LibraryItem.JOBS -> io.github.ronganam.dana.ui.screens.jobs.JobGlyph
    LibraryItem.CALLS -> Icons.Outlined.Call
    LibraryItem.PEOPLE -> Icons.Outlined.People
    LibraryItem.LOOPS -> Icons.Outlined.Autorenew
    LibraryItem.ACTIONS -> Icons.Outlined.History
    LibraryItem.ABOUT, LibraryItem.MEMORY -> Icons.Outlined.Person
    LibraryItem.REVIEW -> Icons.Outlined.CalendarMonth
    LibraryItem.BRIEFING -> Icons.Outlined.WbSunny
    LibraryItem.SETUP -> Icons.Outlined.Person
    LibraryItem.HOME -> Icons.Outlined.Home
    LibraryItem.SETTINGS, LibraryItem.SIGNALS -> Icons.Outlined.Settings
    LibraryItem.ADDON -> Icons.Outlined.Extension
}

/** The Library's search field: a tonal pill with a search icon and × to clear. */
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
private fun LibraryStage(viewModel: MainViewModel, item: LibraryItem?) {
    val stacked = LocalShellLayout.current == ShellLayout.STACKED
    if (item == null) {
        // Unfolded with nothing open: one plain line (docs/design.md §3, Empty state).
        Text(
            "What you pick in the Library opens here.",
            style = MaterialTheme.typography.bodyLarge,
            color = circuitColors.inkSoft,
            modifier = Modifier.padding(horizontal = 24.dp, vertical = 28.dp)
        )
    } else LibraryItemStage(viewModel, item, stacked)
}

/**
 * One Library item's page. Each page draws its own PageHeader: the back arrow on
 * the cover (null unfolded, where the page sits beside the Library's list), always
 * for the pages reached from another page (Settings' Signals, About you's
 * Memory, the weekly review). [LocalPageBack] carries the same back for the
 * pages that don't take it as a parameter (Calls).
 */
@Composable
private fun LibraryItemStage(viewModel: MainViewModel, item: LibraryItem, stacked: Boolean) {
    val shell = viewModel.shellController
    val back = { shell.clearPick(Place.LIBRARY) }
    val coverBack = if (stacked) back else null
    CompositionLocalProvider(LocalPageBack provides coverBack) {
        PaneWindow(Modifier.fillMaxSize()) {
            when (item) {
                // They take over the place (rememberLibraryDestination); never shown in this stage.
                LibraryItem.REMINDERS, LibraryItem.WATCHING, LibraryItem.SHOPPING, LibraryItem.MONEY, LibraryItem.PROJECTS, LibraryItem.BROWSER,
                LibraryItem.JOBS, LibraryItem.PEOPLE, LibraryItem.CALLS, LibraryItem.SETTINGS, LibraryItem.SIGNALS -> Unit
                LibraryItem.MEMORY -> MemoryScreen(viewModel, onBack = back)
                LibraryItem.ABOUT -> AboutScreen(viewModel, onBack = coverBack, onOpenSetup = { shell.openFrom(LibraryItem.ABOUT, LibraryItem.SETUP) })
                // From Settings or About you (Back returns there).
                LibraryItem.SETUP -> io.github.ronganam.dana.ui.screens.about.SetupScreen(viewModel, onBack = if (stacked || shell.openedFrom != null) back else null)
                // Open loops live in Messages now; an old pick of this item still shows them.
                LibraryItem.LOOPS -> io.github.ronganam.dana.ui.screens.loops.LoopsScreen(viewModel, onBack = coverBack)
                LibraryItem.ACTIONS -> io.github.ronganam.dana.ui.screens.actions.ActionLogScreen(viewModel, onBack = if (stacked || shell.openedFrom != null) back else null)
                // Full pages over the shell (ShellController.selectLibrary opens them); never shown in this stage.
                LibraryItem.BRIEFING, LibraryItem.REVIEW -> Unit
                LibraryItem.ADDON -> {
                    val ref by shell.addonScreen.collectAsState()
                    val screens = viewModel.addonScreensController
                    // Opened from its row or a link; a fold / unfold keeps the screens opened from it.
                    LaunchedEffect(ref) { ref?.let(screens::show) }
                    AddonScreenView(screens, onBack = coverBack, onFollow = { openPath(viewModel, it) })
                }
                LibraryItem.HOME -> {
                    val homeState = rememberHomeState(viewModel)
                    LaunchedEffect(Unit) { viewModel.nowController.refresh() }
                    io.github.ronganam.dana.ui.screens.now.HomeControlsPage(homeState.home, homeState.handlers, onBack = coverBack)
                }
            }
        }
    }
}
