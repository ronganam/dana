package io.github.ronganam.dana.ui.shell.destinations

import androidx.compose.runtime.*
import androidx.compose.ui.platform.LocalContext
import androidx.lifecycle.compose.LocalLifecycleOwner
import androidx.lifecycle.Lifecycle
import androidx.lifecycle.LifecycleEventObserver
import io.github.ronganam.dana.data.models.OverviewApp
import io.github.ronganam.dana.data.notifications.NotificationSettings
import io.github.ronganam.dana.data.notifications.PhoneNotificationActions
import io.github.ronganam.dana.ui.screens.notifications.AppDetail
import io.github.ronganam.dana.ui.screens.notifications.ChoicesPage
import io.github.ronganam.dana.ui.screens.notifications.InboxOpen
import io.github.ronganam.dana.ui.screens.notifications.NoAppPicked
import io.github.ronganam.dana.ui.screens.notifications.NotificationsActions
import io.github.ronganam.dana.ui.screens.notifications.NotificationsListPane
import io.github.ronganam.dana.ui.shell.Destination
import io.github.ronganam.dana.ui.shell.HeaderAsk
import io.github.ronganam.dana.ui.shell.LocalShellLayout
import io.github.ronganam.dana.ui.shell.ShellLayout
import io.github.ronganam.dana.ui.viewmodels.MainViewModel
import io.github.ronganam.dana.ui.viewmodels.OverviewMath
import io.github.ronganam.dana.ui.viewmodels.Place

/**
 * The Inbox: notifications per app (`NotificationOverviewController`, from
 * `GET /api/notifications/overview`): the apps as the list, the open app on
 * the stage (unfolded: the first app is picked for you; on the cover a tap
 * drills down with a back arrow). Your choices and Open loops open on the
 * same stage (Open loops live here, not in More: they come from your
 * messages and calls).
 */
@Composable
fun rememberNotificationsDestination(viewModel: MainViewModel): Destination {
    val shell = viewModel.shellController
    val oc = viewModel.notificationOverviewController
    val context = LocalContext.current
    val overview by oc.overview.collectAsState()
    val loading by oc.loading.collectAsState()
    val failed by oc.failed.collectAsState()
    val access by oc.accessGranted.collectAsState()
    val appItems by oc.appItems.collectAsState()
    val choices by oc.choices.collectAsState()
    val pick by shell.notifApp.collectAsState()
    val choicesOpen by shell.notifChoicesOpen.collectAsState()
    val loopsOpen by shell.notifLoopsOpen.collectAsState()
    val quietOpen by shell.quietAppsOpen.collectAsState()
    val addons by viewModel.addons.collectAsState()
    val loopCounts by viewModel.loopsController.counts.collectAsState()
    val wide = LocalShellLayout.current != ShellLayout.STACKED

    LaunchedEffect(addons) {
        if ("phone" in addons) viewModel.loopsController.fetch()
    }

    // Fresh while on screen: sync + fetch on resume and every 20 s.
    val lifecycle = LocalLifecycleOwner.current.lifecycle
    DisposableEffect(lifecycle) {
        val obs = LifecycleEventObserver { _, e ->
            when (e) {
                Lifecycle.Event.ON_RESUME -> oc.startPolling()
                Lifecycle.Event.ON_PAUSE -> oc.stopPolling()
                else -> Unit
            }
        }
        lifecycle.addObserver(obs)
        if (lifecycle.currentState.isAtLeast(Lifecycle.State.RESUMED)) oc.startPolling()
        onDispose { lifecycle.removeObserver(obs); oc.stopPolling() }
    }

    // The open app as last seen: after "Clear all" (or a rule that hides it) the page stays, empty.
    var lastSeen by remember { mutableStateOf<OverviewApp?>(null) }
    val live = overview?.let { o -> (o.apps + o.quietApps).firstOrNull { it.packageName == pick?.id } }
    if (live != null && live != lastSeen) lastSeen = live
    val shown = live ?: lastSeen?.takeIf { it.packageName == pick?.id }?.copy(count = 0, needsYou = 0, noise = 0)

    // Unfolded: keep an app on the stage (the first one) unless the owner picked one or opened Your choices.
    LaunchedEffect(wide, overview, pick, choicesOpen, loopsOpen) {
        if (choicesOpen || loopsOpen) return@LaunchedEffect
        val o = overview ?: return@LaunchedEffect
        val cur = pick
        val first = o.apps.firstOrNull()?.packageName
        if (wide && (cur == null || (cur.auto && (o.apps + o.quietApps).none { it.packageName == cur.id }))) {
            if (first != null && first != cur?.id) shell.selectNotifApp(first, auto = true)
        }
    }
    // Its waiting notifications: on opening, and whenever its count changes.
    LaunchedEffect(pick?.id, live?.count, live?.needsYou) {
        pick?.id?.let { oc.fetchApp(it) }
    }
    LaunchedEffect(choicesOpen) {
        if (choicesOpen) oc.fetchChoices()
    }

    val actions = remember(viewModel, addons) {
        NotificationsActions(
            refresh = {
                oc.syncAndFetch()
                shell.notifApp.value?.id?.let(oc::fetchApp)
                if (shell.notifChoicesOpen.value) oc.fetchChoices()
                if ("phone" in addons) viewModel.loopsController.fetch()
            },
            openApp = { a -> shell.selectNotifApp(a.packageName) },
            clearNoise = { oc.clearNoise() },
            clearApp = { a -> oc.clearApp(a) },
            answer = { s, yes -> oc.answer(s, yes) },
            toggleQuietApps = { shell.toggleQuietApps() },
            setRule = { a, r ->
                oc.setRule(a, r)
                // Keep the page right even when the new rule drops the app from the overview.
                lastSeen = lastSeen?.takeIf { it.packageName == a.packageName }?.let { OverviewMath.ruled(it, r) }
            },
            clearOne = { n -> oc.clearOne(n) },
            snooze = { n -> oc.snoozeOne(n) },
            open = { n ->
                if (!PhoneNotificationActions.open(context, n.key, n.packageName)) oc.notice("Couldn't open ${n.appName}")
            },
            reply = { n, text ->
                val err = PhoneNotificationActions.reply(context, n.key, text)
                if (err == null) oc.replied(n) else oc.notice(err)
            },
            press = { n, title ->
                val err = PhoneNotificationActions.press(context, n.key, title)
                if (err == null) oc.syncAndFetch() else oc.notice(err)
            },
            allowAccess = { NotificationSettings.openAccessSettings(context) },
            openChoices = { shell.selectNotifChoices(true) },
            openLoops = if ("phone" in addons) ({ shell.selectNotifLoops(true) }) else null,
            letThrough = { q -> oc.letThrough(q) },
            setAlertKind = { a, state -> oc.setAlertKind(a, state) },
            stopCapturing = { a ->
                viewModel.notificationsController.stopCapturing(a.packageName)
                shell.selectNotifApp(null)
                oc.syncAndFetch()
            }
        )
    }

    val userPicked = pick != null && pick?.auto == false
    return Destination(
        place = Place.INBOX,
        picked = choicesOpen || loopsOpen || (userPicked && shown != null),
        onBack = { shell.clearPick(Place.INBOX) },
        list = {
            NotificationsListPane(
                overview, pick?.id, wide, loading, failed, access, quietOpen, actions,
                headerAsk = if (!wide) ({ HeaderAsk(viewModel, conversation = true) }) else null,
                loops = if ("phone" in addons) loopCounts else null,
                open = when {
                    loopsOpen -> InboxOpen.LOOPS
                    choicesOpen -> InboxOpen.CHOICES
                    else -> InboxOpen.NONE
                }
            )
        },
        askSlot = false,
        stage = {
            val app = shown
            when {
                loopsOpen -> io.github.ronganam.dana.ui.screens.loops.LoopsScreen(viewModel, onBack = if (wide) null else ({ shell.clearPick(Place.INBOX) }))
                choicesOpen -> ChoicesPage(choices, onBack = if (wide) null else ({ shell.clearPick(Place.INBOX) }), actions)
                app != null -> AppDetail(app, appItems[app.packageName], onBack = if (wide) null else ({ shell.selectNotifApp(null) }), actions)
                else -> NoAppPicked(allClear = overview?.apps?.isEmpty() == true)
            }
        }
    )
}
