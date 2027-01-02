package io.github.ronganam.dana.ui.shell

import androidx.activity.compose.BackHandler
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.*
import androidx.compose.material3.LocalContentColor
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.SnackbarDuration
import androidx.compose.material3.SnackbarHostState
import androidx.compose.material3.SnackbarResult
import androidx.compose.material3.Text
import androidx.compose.runtime.*
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.luminance
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.text.TextRange
import androidx.compose.ui.text.input.TextFieldValue
import androidx.compose.ui.unit.dp
import io.github.ronganam.dana.ui.adaptive.rememberTabletopPosture
import io.github.ronganam.dana.ui.components.ServerStatusBanner
import io.github.ronganam.dana.ui.components.enterOnChange
import io.github.ronganam.dana.ui.screens.day.heroIsLight
import io.github.ronganam.dana.ui.shell.destinations.rememberLibraryDestination
import io.github.ronganam.dana.ui.shell.destinations.rememberMessagesDestination
import io.github.ronganam.dana.ui.shell.destinations.rememberDayDestination
import io.github.ronganam.dana.ui.viewmodels.MainViewModel
import io.github.ronganam.dana.ui.viewmodels.Place
import io.github.ronganam.dana.ui.viewmodels.ScreenContext
import io.github.ronganam.dana.ui.viewmodels.ScreenRef
import io.github.ronganam.dana.ui.viewmodels.ShellSnapshot
import kotlinx.coroutines.launch

/**
 * The phone's main screen: its places (Day, Messages, Library: every other
 * screen) in one bar at the bottom with the docked "Ask Dana" field, and one
 * conversation with Dana (a page over the place folded, the second pane
 * unfolded). Unfolded there are two equal panes: the first stays where you
 * are, the second shows what you picked, also what the Day opened from
 * elsewhere in the app.
 *
 * Each place is a [Destination] (list + stage) built in `destinations/`; this
 * function only wires shared state (routes, shares, messages, Back) and picks
 * the arrangement for the window ([ShellLayout]). State lives in
 * [io.github.ronganam.dana.ui.viewmodels.ShellController], so fold/unfold keeps it.
 */
@Composable
fun DanaShell(viewModel: MainViewModel) {
    val shell = viewModel.shellController
    val place by shell.place.collectAsState()
    val threadOpen by shell.threadOpen.collectAsState()
    val serverStatus by viewModel.serverStatus.collectAsState()
    val overview by viewModel.notificationOverviewController.overview.collectAsState()
    val nowPayload by viewModel.nowController.payload.collectAsState()
    // Messages' badge: the people waiting for an answer (an older server only counts the notifications that need you).
    val counts = overview?.counts
    val onDay = nowPayload?.notifications
    val waiting = counts?.people ?: onDay?.people ?: counts?.needsYou ?: onDay?.needsYou ?: 0
    val places = remember { Place.entries.toList() }
    val snackbar = remember { SnackbarHostState() }
    val scope = rememberCoroutineScope()
    val dropState = remember { DayDropState() }

    // Deep links, notifications and older code still say "chat", "tasks", "calls"…
    val route by viewModel.navigateToRoute.collectAsState()
    LaunchedEffect(route) {
        route?.let {
            shell.openRoute(it)
            viewModel.clearNavigation()
        }
    }
    // The Library's search field searches your things (2+ characters, debounced in the controller).
    LaunchedEffect(shell.searchDraft.text) { viewModel.searchController.setQuery(shell.searchDraft.text) }
    // Text shared from another app lands in the ask bar, thread open.
    val draft by viewModel.chatController.draftText.collectAsState()
    LaunchedEffect(draft) {
        draft?.let {
            shell.askDraft = TextFieldValue(it, TextRange(it.length))
            viewModel.chatController.consumeDraft()
            shell.openThread()
        }
    }
    LaunchedEffect(viewModel) {
        launch {
            viewModel.messages.collect { message ->
                scope.launch {
                    snackbar.currentSnackbarData?.dismiss()
                    snackbar.showSnackbar(message, withDismissAction = true)
                }
            }
        }
        launch {
            viewModel.undoableMessages.collect { m ->
                scope.launch {
                    snackbar.currentSnackbarData?.dismiss()
                    val r = snackbar.showSnackbar(m.text, actionLabel = "Undo", withDismissAction = true, duration = SnackbarDuration.Long)
                    if (r == SnackbarResult.ActionPerformed) m.onUndo() else m.onTimeout()
                }
            }
        }
    }

    BoxWithConstraints(
        Modifier
            .fillMaxSize()
            .background(MaterialTheme.colorScheme.background)
    ) {
        val layout = shellLayoutFor(maxWidth.value)
        val tabletop = rememberTabletopPosture()
        // Opened on the Day with room for both: the Day stays, and it shows beside it.
        val besideDay = layout == ShellLayout.SPLIT && place != Place.DAY && shell.dayReturn != null
        CompositionLocalProvider(
            // What is beside the Day has one pane, as on the cover.
            LocalShellLayout provides if (besideDay) ShellLayout.STACKED else layout,
            LocalDayDrop provides dropState,
            LocalContentColor provides MaterialTheme.colorScheme.onBackground
        ) {
            val day = if (place == Place.DAY || besideDay) rememberDayDestination(viewModel) else null
            val other = when (place) {
                Place.DAY -> null
                Place.MESSAGES -> rememberMessagesDestination(viewModel)
                Place.LIBRARY -> rememberLibraryDestination(viewModel)
            }
            val dest = other ?: day!!
            // What Dana sees with the next message (shown as "On screen · …").
            val live = rememberLiveScreen(viewModel)
            SideEffect {
                shell.setStackedLayout(layout == ShellLayout.STACKED)
                shell.setLive(live)
            }
            // Back in the other places ends on the Day, and from the Day it leaves the app.
            BackHandler(enabled = place != Place.DAY) { shell.go(Place.DAY) }
            BackHandler(enabled = layout == ShellLayout.SPLIT && !besideDay && dest.leave != null && !threadOpen) { dest.leave?.invoke() }
            // The thread has its own Back handler (it must beat the stage's); this one is for what is open under it.
            BackHandler(enabled = (layout == ShellLayout.STACKED || besideDay || place == Place.DAY) && dest.backable && !threadOpen) { dest.onBack() }
            val imeVisible = WindowInsets.ime.getBottom(LocalDensity.current) > 0
            val here = if (besideDay) Place.DAY else place
            val slots = ShellSlots(
                thread = { onClose -> ThreadPane(viewModel, onClose) },
                ask = { AskBar(viewModel) },
                dock = { AskDock(viewModel, it) },
                nav = { ShellNav(here, places, waiting, onPlace = { shell.go(it) }, it) },
                strip = { if (dest.dayView) DayView(viewModel, onNow = { shell.showToday() }, onOpenReminder = { shell.selectReminder(it) }) },
                banner = {
                    ServerStatusBanner(
                        status = serverStatus,
                        onRetry = { viewModel.recheckServer() },
                        onOpenSettings = { viewModel.navigateTo("settings") }
                    )
                },
                snackbar = snackbar,
                snackbarLift = shell.snackbarLift
            )
            // The status bar's icons on the Day's sky, which some tones have dark in a light app.
            val fullPage by shell.fullPage.collectAsState()
            val onSky = fullPage == null && !tabletop.active && day != null && (layout == ShellLayout.SPLIT || (!day.picked && !threadOpen && place == Place.DAY))
            StatusBarIcons(onSky)
            Column(Modifier.fillMaxSize().windowInsetsPadding(WindowInsets.safeDrawing.only(WindowInsetsSides.Horizontal + WindowInsetsSides.Bottom))) {
                // Switching place: the new one fades in and slides 12dp from the side of travel.
                val travel = remember { PlaceTravel(here) }.update(here, places)
                if (tabletop.active) {
                    // Inner screen half-open on a desk: thread + Going on on top, talk button + ask bar below.
                    TabletopFrame(viewModel, tabletop, slots, Modifier.weight(1f).fillMaxWidth().statusBarsPadding())
                } else if (layout == ShellLayout.STACKED) {
                    Box(Modifier.weight(1f).fillMaxWidth().enterOnChange(here, travel)) {
                        StackedFrame(dest, slots, threadOpen, { viewModel.chatController.cancelVoiceRecording(); shell.closeThread() }, showNav = !imeVisible)
                    }
                } else Box(Modifier.weight(1f).fillMaxWidth().enterOnChange(here, travel)) {
                    PaneFrame(if (besideDay) day!! else dest, over = other?.takeIf { besideDay }, slots, threadOpen, { viewModel.chatController.cancelVoiceRecording(); shell.closeThread() }, showNav = !imeVisible)
                }
            }
            DayDragGhost(dropState)
            FullPageLayer(viewModel, snackbar)
        }
    }
}

/**
 * The Morning page over the whole shell (no
 * bottom bar): it rises in over the place, which stays as it was under it;
 * ✕ / Back closes it. Snackbars show over it too.
 */
@Composable
private fun FullPageLayer(viewModel: MainViewModel, snackbar: SnackbarHostState) {
    val shell = viewModel.shellController
    val page by shell.fullPage.collectAsState()
    var shown by remember { mutableStateOf(page) }
    if (page != null) shown = page
    androidx.compose.animation.AnimatedVisibility(
        visible = page != null,
        enter = androidx.compose.animation.fadeIn(androidx.compose.animation.core.tween(io.github.ronganam.dana.ui.theme.Motion.BASE)) +
            androidx.compose.animation.slideInVertically(androidx.compose.animation.core.tween(io.github.ronganam.dana.ui.theme.Motion.SLOW, easing = io.github.ronganam.dana.ui.theme.Motion.Decelerate)) { it / 16 },
        exit = androidx.compose.animation.fadeOut(androidx.compose.animation.core.tween(io.github.ronganam.dana.ui.theme.Motion.FAST))
    ) {
        Box(Modifier.fillMaxSize()) {
            val close = { shell.closeFullPage() }
            when (shown) {
                io.github.ronganam.dana.ui.viewmodels.FullPage.MORNING -> io.github.ronganam.dana.ui.screens.briefing.MorningScreen(
                    viewModel, onClose = close
                )
                null -> Unit
            }
            io.github.ronganam.dana.ui.components.DanaSnackbarHost(
                snackbar,
                Modifier.align(androidx.compose.ui.Alignment.BottomCenter).windowInsetsPadding(WindowInsets.safeDrawing).padding(start = 16.dp, end = 16.dp, bottom = 88.dp)
            )
        }
    }
}

/** The status bar's icons: dark or light as what is under it needs, the Day's sky ([onSky]) or the theme. */
@Composable
private fun StatusBarIcons(onSky: Boolean) {
    val view = androidx.compose.ui.platform.LocalView.current
    val lightTheme = MaterialTheme.colorScheme.background.luminance() > 0.5f
    val darkIcons = if (onSky) heroIsLight() else lightTheme
    SideEffect {
        val window = (view.context as? android.app.Activity)?.window
        if (window != null) androidx.core.view.WindowCompat.getInsetsController(window, view).isAppearanceLightStatusBars = darkIcons
    }
}

/** Which way the last place switch went in the nav's order (+1 towards the end, -1 back). */
private class PlaceTravel(private var last: Place) {
    private var direction = 1
    fun update(place: Place, order: List<Place>): Int {
        if (place != last) {
            direction = if (order.indexOf(place) >= order.indexOf(last)) 1 else -1
            last = place
        }
        return direction
    }
}

/** What the open place shows, as on-screen context ([ScreenContext.forShell]). */
@Composable
private fun rememberLiveScreen(viewModel: MainViewModel): ScreenRef? {
    val shell = viewModel.shellController
    val place by shell.place.collectAsState()
    val nowPick by shell.now.collectAsState()
    val reminderPick by shell.reminder.collectAsState()
    val notifPick by shell.notifItem.collectAsState()
    val library by shell.library.collectAsState()
    val nowPayload by viewModel.nowController.payload.collectAsState()
    val tasks by viewModel.tasksController.tasks.collectAsState()
    val inboxItems by viewModel.notificationsController.items.collectAsState()
    val callId by viewModel.callsController.viewingCallId.collectAsState()
    val calls by viewModel.callsController.calls.collectAsState()
    val personId by viewModel.peopleController.selectedId.collectAsState()
    val people by viewModel.peopleController.people.collectAsState()
    val ideas by viewModel.ideasController.line.collectAsState()
    val ideaPick by viewModel.ideasController.open.collectAsState()
    val placeRef by shell.placeRef.collectAsState()
    val fullPage by shell.fullPage.collectAsState()
    return remember(place, nowPick, reminderPick, notifPick, library, nowPayload, tasks, inboxItems, callId, calls, personId, people, ideas, ideaPick, placeRef, fullPage) {
        val nowItem = nowPick?.let { p -> nowPayload?.items?.firstOrNull { it.id == p.id } }
        val reminder = reminderPick?.let { p -> tasks.firstOrNull { it.id == p.id } }
        // The notification open in Messages' detail.
        val notifApp = notifPick?.let { p ->
            val n = inboxItems.firstOrNull { it.id == p.id }
            ShellSnapshot.NotifPick(
                packageName = n?.packageName.orEmpty(),
                appName = n?.let { io.github.ronganam.dana.ui.screens.notifications.InboxModel.rowText(it).title }.orEmpty(),
                newestId = p.id
            )
        }
        val call = callId?.let { id -> calls.firstOrNull { it.id == id } }
        val person = personId?.let { id -> people.firstOrNull { it.id == id } }
        ScreenContext.forShell(
            ShellSnapshot(
                place = place,
                nowItem = nowItem?.let { ShellSnapshot.NowPick(it.id, it.title, it.ref?.type, it.ref?.id) },
                reminder = reminder?.let { it.id to it.title },
                notifApp = notifApp,
                library = library,
                call = call?.let { it.id to (it.title ?: it.caller) },
                person = person?.let { it.id to it.name },
                fullPage = fullPage,
                // The one that is open, while its page was opened (not merely standing beside the Day).
                idea = ideas.items.firstOrNull { it.id == io.github.ronganam.dana.ui.screens.ideas.IdeaModel.openOne(ideas.items, ideaPick) }?.let { it.id to it.title }?.takeIf {
                    if (place == Place.DAY) nowPick?.id == io.github.ronganam.dana.ui.screens.day.DayPages.IDEAS else place == Place.LIBRARY && library == io.github.ronganam.dana.ui.viewmodels.LibraryItem.IDEAS
                },
                placeRef = placeRef
            )
        )
    }
}
