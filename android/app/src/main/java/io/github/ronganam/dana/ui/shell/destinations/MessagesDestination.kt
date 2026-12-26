package io.github.ronganam.dana.ui.shell.destinations

import androidx.compose.runtime.*
import androidx.compose.ui.platform.LocalContext
import androidx.lifecycle.compose.LocalLifecycleOwner
import androidx.lifecycle.Lifecycle
import androidx.lifecycle.LifecycleEventObserver
import io.github.ronganam.dana.data.models.PhoneNotification
import io.github.ronganam.dana.data.notifications.NotificationSettings
import io.github.ronganam.dana.data.notifications.PhoneNotificationActions
import io.github.ronganam.dana.ui.components.rememberCopyText
import io.github.ronganam.dana.ui.screens.notifications.InboxActions
import io.github.ronganam.dana.ui.screens.notifications.InboxDetail
import io.github.ronganam.dana.ui.screens.notifications.InboxListPane
import io.github.ronganam.dana.ui.screens.notifications.InboxModel
import io.github.ronganam.dana.ui.screens.notifications.InboxNothingPicked
import io.github.ronganam.dana.ui.screens.notifications.InboxReplies
import io.github.ronganam.dana.ui.screens.now.DraftHandlers
import io.github.ronganam.dana.ui.screens.notifications.InboxState
import io.github.ronganam.dana.ui.shell.Destination
import io.github.ronganam.dana.ui.shell.LocalShellLayout
import io.github.ronganam.dana.ui.shell.ShellLayout
import io.github.ronganam.dana.ui.viewmodels.MainViewModel
import io.github.ronganam.dana.ui.viewmodels.Place
import io.github.ronganam.dana.ui.viewmodels.ThreadContext

/**
 * Messages, the same product as the web's (`InboxModel`): the list
 * (views, sections of notification rows) and one notification's detail on
 * the stage. Unfolded the first row is picked for you and the next one takes
 * its place when it is done; folded a row drills into the detail with a back
 * arrow. Open loops open on the same stage (they come from your messages and
 * calls). Data: `NotificationsController` (`GET /api/notifications`,
 * `/api/suggestions`, `/apps`); Your choices and the badge's counts:
 * `NotificationOverviewController`.
 */
@Composable
fun rememberMessagesDestination(viewModel: MainViewModel): Destination {
    val shell = viewModel.shellController
    val nc = viewModel.notificationsController
    val oc = viewModel.notificationOverviewController
    val context = LocalContext.current
    val view by nc.view.collectAsState()
    val query by nc.query.collectAsState()
    val items by nc.items.collectAsState()
    val snoozed by nc.snoozed.collectAsState()
    val history by nc.history.collectAsState()
    val counts by nc.counts.collectAsState()
    val suggestions by nc.suggestions.collectAsState()
    val busy by nc.busySuggestionIds.collectAsState()
    val loadedOnce by nc.loadedOnce.collectAsState()
    val failed by nc.failed.collectAsState()
    val loading by nc.loading.collectAsState()
    val access by nc.accessGranted.collectAsState()
    val apps by nc.apps.collectAsState()
    val loose by nc.loose.collectAsState()
    val around by nc.around.collectAsState()
    val choices by oc.choices.collectAsState()
    val pick by shell.notifItem.collectAsState()
    val loopsOpen by shell.notifLoopsOpen.collectAsState()
    val suggestionPick by shell.notifSuggestion.collectAsState()
    val addons by viewModel.addons.collectAsState()
    val loopCounts by viewModel.loopsController.counts.collectAsState()

    LaunchedEffect(addons) {
        if ("phone" in addons) viewModel.loopsController.fetch()
    }
    LaunchedEffect(Unit) { nc.fetchApps() }
    LaunchedEffect(view) { if (view == InboxModel.View.CHOICES) oc.fetchChoices() }

    // Fresh while on screen: sync + fetch on resume and every 20 s.
    val lifecycle = LocalLifecycleOwner.current.lifecycle
    DisposableEffect(lifecycle) {
        val obs = LifecycleEventObserver { _, e ->
            when (e) {
                Lifecycle.Event.ON_RESUME -> nc.startPolling()
                Lifecycle.Event.ON_PAUSE -> nc.stopPolling()
                else -> Unit
            }
        }
        lifecycle.addObserver(obs)
        if (lifecycle.currentState.isAtLeast(Lifecycle.State.RESUMED)) nc.startPolling()
        onDispose { lifecycle.removeObserver(obs); nc.stopPolling() }
    }

    val state = InboxState(
        view, query, items, snoozed, history, counts, suggestions, busy, loadedOnce, failed, access, choices,
        if ("phone" in addons) loopCounts else null
    )
    val order = state.order
    val all = items + snoozed + history
    val picked = pick?.let { p -> all.firstOrNull { it.id == p.id } ?: loose[p.id] }

    LaunchedEffect(picked?.id) { picked?.id?.let(nc::loadAround) }
    // Opened from elsewhere (search, Money) and in no list: load it.
    LaunchedEffect(pick?.id, picked == null, loadedOnce) {
        val id = pick?.id ?: return@LaunchedEffect
        if (picked == null && loadedOnce && pick?.auto == false) nc.loadOne(id)
    }
    val copyText = rememberCopyText()
    val actions = remember(viewModel, addons, copyText) {
        fun ask(n: PhoneNotification) = shell.openThread(ThreadContext("notification", n.id, InboxModel.rowText(n).title))
        InboxActions(
            refresh = { nc.fetch(); oc.fetch(); if ("phone" in addons) viewModel.loopsController.fetch() },
            setView = { v -> nc.setView(v); shell.selectNotifItem(null) },
            setQuery = nc::setQuery,
            open = { n -> shell.selectNotifItem(n.id) },
            done = nc::done,
            snooze = nc::snoozeOne,
            wake = { n -> nc.wake(listOf(n)); oc.notice("Back in Messages") },
            restore = { n -> nc.restore(listOf(n)); oc.notice("Back in Messages") },
            clearAll = nc::clearAllSuggested,
            openOnPhone = { n ->
                if (!PhoneNotificationActions.open(context, n.key, n.packageName)) oc.notice("Couldn't open ${InboxModel.appName(n)}")
            },
            reply = { n, text ->
                val err = PhoneNotificationActions.reply(context, n.key, text)
                if (err == null) nc.replied(n, text) else oc.notice(err)
            },
            copyAndOpen = { n, text ->
                copyText(text)
                if (!PhoneNotificationActions.open(context, n.key, n.packageName)) oc.notice("Copied. Couldn't open ${InboxModel.appName(n)}")
            },
            press = { n, title ->
                val err = PhoneNotificationActions.press(context, n.key, title)
                if (err == null) nc.fetch() else oc.notice(err)
            },
            askDana = ::ask,
            setRule = { n, action -> nc.setRule(n.packageName, InboxModel.appName(n), action) },
            stopCapturing = { n -> nc.stopCapturing(n.packageName); shell.selectNotifItem(null) },
            acceptSuggestion = { s -> nc.acceptSuggestion(s) },
            acceptEdited = { s, edits -> nc.acceptSuggestion(s, edits) },
            openSuggestion = { s -> shell.selectNotifSuggestion(s.id) },
            openSuggestionSource = { s ->
                if (s.fromNotification) shell.selectNotifItem(s.sourceId)
                else io.github.ronganam.dana.CallDebriefActivity.open(context, s.sourceId)
            },
            dismissSuggestions = nc::dismissSuggestions,
            askSuggestion = { s -> shell.openThread(ThreadContext("suggestion", s.id, s.title)) },
            allowAccess = { NotificationSettings.openAccessSettings(context) },
            openLoops = if ("phone" in addons) ({ shell.selectNotifLoops(true) }) else null,
            answerOffer = { s, yes -> oc.answer(s, yes) },
            letThrough = { q -> oc.letThrough(q) },
            setAlertKind = { a, st -> oc.setAlertKind(a, st) }
        )
    }

    // The same suggested replies and typed words as on the Day.
    val now = viewModel.nowController
    val replies = remember(viewModel) {
        InboxReplies(
            DraftHandlers(
                edit = now.replies::edit,
                type = { _, d, text -> now.replies.type(d, text) },
                choose = { _, d, i -> now.replies.choose(d, i) },
                send = now.replies::send,
                another = now.replies::another,
                find = { d -> shell.openThread(draftContext(d)) }
            ),
            now.suggested::of, now.suggested::want
        )
    }

    val userPicked = pick != null && pick?.auto == false
    // The open suggestion (pending, from the Inbox's list).
    val openSuggestion = suggestionPick?.let { id -> suggestions.firstOrNull { it.id == id } }
    // Added or dismissed (here or elsewhere): close it.
    LaunchedEffect(suggestionPick, openSuggestion == null, loadedOnce) {
        if (suggestionPick != null && openSuggestion == null && loadedOnce) shell.selectNotifSuggestion(null)
    }
    return Destination(
        place = Place.MESSAGES,
        picked = loopsOpen || openSuggestion != null || (userPicked && picked != null),
        onBack = { shell.clearPick(Place.MESSAGES) },
        list = {
            // Only inside the pane does the layout say whether the stage is beside the list.
            val wide = LocalShellLayout.current != ShellLayout.STACKED
            InboxAutoPick(viewModel, order.map { it.id }, wide, loopsOpen || openSuggestion != null)
            InboxListPane(
                state, if (wide && !loopsOpen && openSuggestion == null) pick?.id else null,
                selectedSuggestion = if (wide) openSuggestion?.id else null,
                loading = loading, actions = actions,
                loopsOpen = wide && loopsOpen
            )
        },
        stage = {
            val wide = LocalShellLayout.current != ShellLayout.STACKED
            val n = picked
            when {
                loopsOpen -> io.github.ronganam.dana.ui.screens.loops.LoopsScreen(viewModel, onBack = if (wide) null else ({ shell.clearPick(Place.MESSAGES) }))
                openSuggestion != null -> io.github.ronganam.dana.ui.screens.notifications.SuggestionDetail(
                    openSuggestion,
                    busy = openSuggestion.id in busy,
                    appOf = state::appOf,
                    onBack = if (wide) null else ({ shell.selectNotifSuggestion(null) }),
                    actions = actions
                )
                n != null -> InboxDetail(
                    n,
                    // The view it belongs to decides its actions (a snoozed one: Wake now).
                    when {
                        n.status == "dismissed" || n.status == "archived" -> InboxModel.View.DISMISSED
                        n.snoozedUntil != null && n.status != "active" || snoozed.any { it.id == n.id } -> InboxModel.View.SNOOZED
                        else -> InboxModel.View.INBOX
                    },
                    rule = apps.firstOrNull { it.packageName == n.packageName }?.rule,
                    suggestions = suggestions,
                    busySuggestions = busy,
                    onBack = if (wide) null else ({ shell.clearPick(Place.MESSAGES) }),
                    actions = actions,
                    around = around[n.id],
                    replies = replies
                )
                else -> InboxNothingPicked(view, empty = loadedOnce && order.isEmpty())
            }
        }
    )
}

/**
 * Unfolded the first row is in the detail; when the open one leaves the view
 * (done, snoozed) the next row takes its place. Folded, back to the list.
 */
@Composable
private fun InboxAutoPick(viewModel: MainViewModel, ids: List<String>, wide: Boolean, loopsOpen: Boolean) {
    val shell = viewModel.shellController
    val pick by shell.notifItem.collectAsState()
    var lastOrder by remember { mutableStateOf<List<String>>(emptyList()) }
    LaunchedEffect(ids, wide, loopsOpen) {
        val cur = pick
        if (!loopsOpen && cur != null && cur.id !in ids && cur.id in lastOrder) {
            val i = lastOrder.indexOf(cur.id)
            val next = lastOrder.drop(i + 1).firstOrNull { it in ids } ?: lastOrder.take(i).lastOrNull { it in ids }
            if (wide && next != null) shell.selectNotifItem(next, auto = true) else shell.clearPick(Place.MESSAGES)
        } else if (wide && !loopsOpen && (cur == null || (cur.auto && cur.id !in ids)) && ids.isNotEmpty()) {
            shell.selectNotifItem(ids.first(), auto = true)
        } else if (!wide && cur?.auto == true) {
            shell.selectNotifItem(null)
        }
        lastOrder = ids
    }
}
