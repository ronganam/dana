package io.github.ronganam.dana.ui.shell.destinations

import android.content.Intent
import androidx.compose.runtime.*
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.ui.platform.LocalContext
import androidx.core.net.toUri
import androidx.lifecycle.Lifecycle
import androidx.lifecycle.LifecycleEventObserver
import androidx.lifecycle.compose.LocalLifecycleOwner
import io.github.ronganam.dana.data.models.HomeControls
import io.github.ronganam.dana.data.models.NowAction
import io.github.ronganam.dana.data.models.NowItem
import io.github.ronganam.dana.data.network.ServerConfig
import io.github.ronganam.dana.data.notifications.PhoneNotificationActions
import io.github.ronganam.dana.push.LiveActivities
import io.github.ronganam.dana.ui.screens.now.HomeControlsPage
import io.github.ronganam.dana.ui.screens.now.HomeDetailSheet
import io.github.ronganam.dana.ui.screens.now.HomeEditSheet
import io.github.ronganam.dana.ui.screens.now.HomeHandlers
import io.github.ronganam.dana.ui.screens.now.LiveHandlers
import io.github.ronganam.dana.ui.screens.now.NowDay
import io.github.ronganam.dana.ui.screens.now.NowHandlers
import io.github.ronganam.dana.ui.screens.now.NowItemStage
import io.github.ronganam.dana.ui.screens.now.NowListActions
import io.github.ronganam.dana.ui.screens.now.NowListPane
import io.github.ronganam.dana.ui.screens.now.NowListState
import io.github.ronganam.dana.ui.screens.now.NowLive
import io.github.ronganam.dana.ui.screens.now.NowLiveRow
import io.github.ronganam.dana.ui.screens.now.NowLiveStage
import io.github.ronganam.dana.ui.screens.now.NowModel
import io.github.ronganam.dana.ui.screens.now.NowWebLink
import io.github.ronganam.dana.ui.shell.DaySlot
import io.github.ronganam.dana.ui.shell.Destination
import io.github.ronganam.dana.ui.shell.HeaderAsk
import io.github.ronganam.dana.ui.shell.LocalShellLayout
import io.github.ronganam.dana.ui.shell.ShellLayout
import io.github.ronganam.dana.ui.shell.rememberNow
import io.github.ronganam.dana.ui.shell.rememberVoiceToggle
import io.github.ronganam.dana.ui.viewmodels.MainViewModel
import io.github.ronganam.dana.ui.viewmodels.Place
import io.github.ronganam.dana.ui.viewmodels.ThreadContext

/** Now's pick for the Home controls page ("All controls"). */
internal const val HOME_PICK = "@home"

/** Now's pick for a waiting run's page. */
private const val LIVE_PICK = "live:"

/** The pinned home controls (the taps laid over them) and what their tiles do; the detail and edit sheets come with them. */
class HomeState(val home: HomeControls?, val handlers: HomeHandlers)

/**
 * Home controls for a screen: Now's `home` with what was just saved and the
 * taps laid over it, the handlers for the tiles, and the long-press and
 * Edit sheets (shown from here while open).
 */
@Composable
internal fun rememberHomeState(viewModel: MainViewModel): HomeState {
    val nc = viewModel.nowController
    val hc = viewModel.homeController
    val payload by nc.payload.collectAsState()
    val homeOverrides by hc.overrides.collectAsState()
    val homeSaved by hc.saved.collectAsState()
    val home = remember(payload?.home, homeOverrides, homeSaved) { hc.shown(payload?.home) }
    LaunchedEffect(payload) { hc.payloadArrived() }
    var homeDetail by rememberSaveable { mutableStateOf<String?>(null) }
    var homeEdit by rememberSaveable { mutableStateOf(false) }
    val handlers = remember(viewModel) {
        HomeHandlers(
            toggle = { t -> hc.toggle(t) },
            open = { t -> homeDetail = t.entityId; hc.loadDetail(t.entityId) },
            edit = { homeEdit = true; hc.loadEntities() }
        )
    }
    val detailTile = home?.pinned?.firstOrNull { it.entityId == homeDetail }
    if (detailTile != null) {
        val detail by hc.detail.collectAsState()
        HomeDetailSheet(detailTile, detail?.takeIf { it.entityId == detailTile.entityId }, { hc.toggle(it) }, { t, p -> hc.setBrightness(t, p) }) { homeDetail = null }
    }
    if (homeEdit && home != null) {
        val entities by hc.entities.collectAsState()
        val entitiesFailed by hc.entitiesFailed.collectAsState()
        HomeEditSheet(home, entities, entitiesFailed, { ids -> hc.savePinned(ids) }, { hc.loadEntities() }) { homeEdit = false }
    }
    return HomeState(home, handlers)
}

/**
 * Now: the greeting, the ask field, what needs a decision (`NowController`,
 * from `GET /api/now`, with a connected app's held calls (`HeldController`)
 * and the live activities waiting for an OK first),
 * Home, the rest of today, what is going on (the live activities) and the
 * quieter sections. A row opens its item's page: beside the list unfolded
 * (the stage appears only while something is open, so the list has the
 * whole width otherwise), drilled into on the cover. "All controls" opens
 * the Home controls page the same way. Folded, Ask Dana and the
 * conversation sit in the header; unfolded the rail has them.
 *
 * The rows swipe: towards the start = dismiss, towards the end = the card's
 * own snooze (both server actions, so both answer with Undo).
 *
 * Client actions are done here: `open` (approval → its thread, notification →
 * its app, review → the review screen, Open loops → the Loops screen, else the page), `reply` (the
 * reply box on the item's page), "Ask Dana about this" (a context chat).
 */
@Composable
fun rememberNowDestination(viewModel: MainViewModel): Destination {
    val shell = viewModel.shellController
    val nc = viewModel.nowController
    val context = LocalContext.current
    val pick by shell.now.collectAsState()
    val payload by nc.payload.collectAsState()
    val hidden by nc.hidden.collectAsState()
    val drafts by nc.drafts.collectAsState()
    val loading by nc.loading.collectAsState()
    val failed by nc.failed.collectAsState()
    val updatedAt by nc.updatedAt.collectAsState()
    val liveList by nc.live.collectAsState()
    val hiddenCards by nc.hiddenCards.collectAsState()
    val tasks by viewModel.tasksController.tasks.collectAsState()
    val isRecording by viewModel.chatController.isRecording.collectAsState()
    val heard by viewModel.chatController.heard.collectAsState()
    val isCallActive by viewModel.callController.isCallActive.collectAsState()
    val now by rememberNow()
    val briefing by viewModel.reviewController.briefing.collectAsState()
    LaunchedEffect(Unit) { viewModel.reviewController.fetchBriefing() }
    val jobsList by viewModel.jobsController.list.collectAsState()
    val jobs = remember(jobsList) { io.github.ronganam.dana.data.jobs.nowJobs(jobsList) }
    val held by viewModel.heldController.calls.collectAsState()
    val heldAnswers by viewModel.heldController.answers.collectAsState()
    val heldPaused by viewModel.heldController.paused.collectAsState()
    val heldRefusals by viewModel.heldController.refusals.collectAsState()

    val items = remember(payload, hidden) { payload?.items.orEmpty().filter { it.id !in hidden } }
    val quiet = remember(payload, hidden) { payload?.quiet.orEmpty().filter { it.id !in hidden } }
    val quietTotal = (payload?.quietTotal ?: 0) - (payload?.quiet.orEmpty().size - quiet.size)
    val live = remember(liveList) { NowLive.rows(liveList) }
    val done = remember(tasks, now.toLocalDate()) { NowDay.doneToday(tasks, now.toLocalDate()) }
    val homeState = rememberHomeState(viewModel)
    val home = homeState.home

    // Fresh while on screen: on open / resume and every 60 s, stopped in the background (plus pushes and actions, see MainViewModel).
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

    // An opened item that left the queue (done, dismissed, a run that got its answer) closes.
    LaunchedEffect(items, live, pick, home) {
        val cur = pick?.id ?: return@LaunchedEffect
        if (payload == null) return@LaunchedEffect
        val gone = when {
            cur == HOME_PICK -> home == null
            cur.startsWith(LIVE_PICK) -> live.none { it.id == cur.removePrefix(LIVE_PICK) }
            else -> items.none { it.id == cur }
        }
        if (gone) shell.selectNow(null)
    }

    fun openClient(item: NowItem) {
        val n = item.notification
        when {
            // A job's card: its page ("Answer" puts the cursor in its box).
            item.ref?.type == "job" -> shell.openJob(item.ref.id)
            item.ref?.type == "thread" -> {
                viewModel.showConversation(item.ref.id)
                shell.openThread()
            }
            n != null -> if (!PhoneNotificationActions.open(context, n.key, n.packageName)) {
                nc.notice("Couldn't open ${n.app ?: "it"}")
            }
            item.kind == "review" -> viewModel.openReview()
            // "All loops": the Loops screen.
            NowModel.opensLoops(item) -> shell.openRoute("loops")
            // An unusual charge: "Ask Dana" about that transaction.
            item.ref?.type == "transaction" -> askAbout(viewModel, item)
            else -> shell.selectNow(item.id)
        }
    }

    val handlers = remember(viewModel) {
        NowHandlers(
            perform = { item, action, isPrimary -> perform(viewModel, item, action, isPrimary, ::openClient) },
            open = { item -> shell.selectNow(item.id) },
            ask = { item -> askAbout(viewModel, item) },
            reply = { item, text ->
                val err = PhoneNotificationActions.reply(context, item.notification?.key, text)
                if (err == null) nc.replied(item, item.source.split(" · ").takeIf { it.size >= 3 }?.get(1)) else nc.notice(err)
            },
            choice = { item, key, i -> nc.pickChoice(item.id, key, i) },
            check = { item, key, i -> nc.toggleCheck(item, key, i) },
            schedule = { item, slot -> schedule(viewModel, item, slot) },
            fewer = { item -> nc.fewer(item.kind, true) }
        )
    }
    val liveHandlers = remember(viewModel) {
        LiveHandlers(
            act = { row, action -> nc.actLive(row.id, action); if (shell.now.value?.id == LIVE_PICK + row.id) shell.selectNow(null) },
            open = { row -> openLive(viewModel, row) },
            review = { row -> shell.selectNow(LIVE_PICK + row.id) }
        )
    }

    val talk = rememberVoiceToggle(viewModel, opensThread = true)
    val listState = NowListState(
        payload = payload,
        items = items,
        live = live,
        quiet = quiet,
        quietTotal = quietTotal.coerceAtLeast(quiet.size),
        drafts = drafts,
        openId = pick?.id,
        loading = loading,
        failed = failed,
        now = now,
        updatedAt = updatedAt,
        done = done,
        hidden = hiddenCards,
        home = home,
        briefing = briefing,
        jobs = jobs,
        held = held,
        heldAnswers = heldAnswers,
        heldPaused = heldPaused,
        heldRefusals = heldRefusals
    )
    val listActions = remember(viewModel, talk) {
        NowListActions(
            refresh = { nc.refresh(); viewModel.dayController.refreshIfStale(); viewModel.tasksController.fetchTasks(); viewModel.reviewController.fetchBriefing() },
            openBriefing = { shell.openFullPage(io.github.ronganam.dana.ui.viewmodels.FullPage.MORNING) },
            quietAct = { q -> q.primary?.let { nc.actQuiet(q, it) } },
            openDay = { e -> e.taskId?.let { shell.openReminder(it) } },
            openDone = { d -> shell.openReminder(d.taskId) },
            home = homeState.handlers,
            allHome = { shell.selectNow(HOME_PICK) },
            restoreHidden = { h -> nc.restoreHidden(h) },
            showAllOf = { f -> nc.fewer(f.kind, false) },
            openSetup = { shell.openRoute("setup") },
            ask = { shell.openThread(); shell.askFocus++ },
            talk = talk,
            openJob = { id -> shell.openJob(id) },
            allJobs = { shell.openJob(null) },
            approveHeld = { call, read -> viewModel.heldController.approve(call, read) },
            denyHeld = { call -> viewModel.heldController.deny(call) }
        )
    }

    // The open item's page, if any: the stage exists only while something is open.
    val pickId = pick?.id
    val back = { shell.selectNow(null) }
    val stage: (@Composable () -> Unit)? = when {
        pickId == null -> null
        pickId == HOME_PICK -> {
            { HomeControlsPage(home, homeState.handlers, onBack = back) }
        }
        pickId.startsWith(LIVE_PICK) -> live.firstOrNull { it.id == pickId.removePrefix(LIVE_PICK) }?.let { row ->
            { NowLiveStage(row, liveHandlers, onBack = back) }
        }
        else -> items.firstOrNull { it.id == pickId }?.let { item ->
            { NowItemStage(item, drafts[item.id], handlers, onBack = back) }
        }
    }

    return Destination(
        place = Place.NOW,
        picked = stage != null,
        onBack = back,
        // Folded, Ask Dana and the conversation button sit in Now's own header (they scroll with it); unfolded the rail and the pane have them.
        list = {
            val layout = LocalShellLayout.current
            val folded = layout == ShellLayout.STACKED
            NowListPane(
                listState, handlers, liveHandlers, listActions,
                headerAsk = if (folded) ({ HeaderAsk(viewModel, conversation = true) }) else null,
                markOpen = layout == ShellLayout.SPLIT,
                listening = isRecording || isCallActive,
                heard = heard
            )
        },
        stage = stage,
        conversation = true,
        askSlot = false
    )
}

/** Run [action]: server actions go to the controller, client ones are done here. */
private fun perform(viewModel: MainViewModel, item: NowItem, action: NowAction, isPrimary: Boolean, openClient: (NowItem) -> Unit) {
    val shell = viewModel.shellController
    // A job's card (server docs/jobs.md, "Now"): "Open job" opens it, "Answer" opens it with the cursor in its box;
    // its approve / deny go to the server like any card's.
    if (item.kind == "job" && item.ref?.type == "job" && (action.client || action.action == "answer")) {
        shell.openJob(item.ref.id, focusAsk = action.action != "open")
        return
    }
    if (!action.client) {
        if (shell.now.value?.id == item.id) shell.selectNow(null)
        viewModel.nowController.act(item, action, isPrimary)
        return
    }
    when (action.action) {
        "open" -> openClient(item)
        // Reply happens in the reply box of the open row; without one (gone from the shade) open the app.
        "reply" -> if (PhoneNotificationActions.replyButton(item.notification?.key) != null) shell.selectNow(item.id) else openClient(item)
        else -> {
            // A fix the phone has no screen for (reconnect an addon, a web screen, a link): the web app does it.
            val ctx = viewModel.getApplication<android.app.Application>()
            val target = NowWebLink.target(ServerConfig.load(ctx).url, action)
            val opened = target != null && runCatching {
                ctx.startActivity(Intent(Intent.ACTION_VIEW, target.toUri()).addCategory(Intent.CATEGORY_BROWSABLE)
                    .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK))
            }.isSuccess
            if (!opened) shell.selectNow(item.id)
        }
    }
}

private fun schedule(viewModel: MainViewModel, item: NowItem, slot: DaySlot) {
    viewModel.nowController.schedule(item, NowModel.slotKey(slot))
}

/** A live row tapped: its conversation (a watch's run), a screen of the app, or the web page it names. */
internal fun openLive(viewModel: MainViewModel, row: NowLiveRow) = openPath(viewModel, row.open)

/**
 * Go where a Dana path ([LiveActivities.openTarget]: a live activity's or an
 * answer's `open`) leads: a conversation, a screen of the app, or the web page.
 */
internal fun openPath(viewModel: MainViewModel, open: String) {
    val shell = viewModel.shellController
    val ctx = viewModel.getApplication<android.app.Application>()
    when (val target = LiveActivities.openTarget(open, ServerConfig.load(ctx).url)) {
        is LiveActivities.Open.Session -> {
            viewModel.showConversation(target.id)
            shell.openThread()
        }
        is LiveActivities.Open.Screen -> shell.openRoute(target.route)
        is LiveActivities.Open.Web -> runCatching {
            ctx.startActivity(Intent(Intent.ACTION_VIEW, target.url.toUri()).addCategory(Intent.CATEGORY_BROWSABLE).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK))
        }
        LiveActivities.Open.Home -> Unit
    }
}

/** "Ask Dana about this": the conversation with the item attached (approvals: their own thread). */
private fun askAbout(viewModel: MainViewModel, item: NowItem) {
    val shell = viewModel.shellController
    val ref = item.ref
    when {
        ref?.type == "thread" -> {
            viewModel.showConversation(ref.id)
            shell.openThread()
        }
        item.id.startsWith("sug:") -> shell.openThread(ThreadContext("suggestion", item.id.removePrefix("sug:"), item.title))
        ref != null && ref.type in setOf("call", "notification", "task", "review", "person", "transaction") -> shell.openThread(ThreadContext(ref.type, ref.id, item.title))
        // A job: its own conversation.
        ref?.type == "job" -> {
            viewModel.showConversation("job-${ref.id}")
            shell.openThread()
        }
        else -> {
            // No context kind for it (a check): start the question in the ask bar.
            val text = "About “${item.title}”: "
            shell.askDraft = androidx.compose.ui.text.input.TextFieldValue(text, androidx.compose.ui.text.TextRange(text.length))
            shell.openThread()
        }
    }
}
