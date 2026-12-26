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
import io.github.ronganam.dana.data.models.NowBlock
import io.github.ronganam.dana.data.models.NowItem
import io.github.ronganam.dana.data.models.NowRef
import io.github.ronganam.dana.ui.components.rememberCopyText
import io.github.ronganam.dana.ui.screens.day.DayActions
import io.github.ronganam.dana.ui.screens.day.DayModel
import io.github.ronganam.dana.ui.screens.day.DayPane
import io.github.ronganam.dana.ui.screens.day.DayState
import io.github.ronganam.dana.ui.screens.day.EventSheet
import io.github.ronganam.dana.ui.viewmodels.FullPage
import io.github.ronganam.dana.data.network.ServerConfig
import io.github.ronganam.dana.data.network.text
import io.github.ronganam.dana.data.notifications.PhoneNotificationActions
import io.github.ronganam.dana.push.LiveActivities
import io.github.ronganam.dana.push.ShadeWorker
import io.github.ronganam.dana.ui.screens.now.DraftHandlers
import io.github.ronganam.dana.ui.screens.now.HomeControlsPage
import io.github.ronganam.dana.ui.screens.now.HomeDetailSheet
import io.github.ronganam.dana.ui.screens.now.HomeEditSheet
import io.github.ronganam.dana.ui.screens.now.HomeHandlers
import io.github.ronganam.dana.ui.screens.now.LiveHandlers
import io.github.ronganam.dana.ui.screens.now.NowHandlers
import io.github.ronganam.dana.ui.screens.now.NowLive
import io.github.ronganam.dana.ui.screens.now.NowLiveRow
import io.github.ronganam.dana.ui.screens.now.NowLiveStage
import io.github.ronganam.dana.ui.screens.now.NowModel
import io.github.ronganam.dana.ui.screens.now.NowWebLink
import io.github.ronganam.dana.ui.shell.Destination
import io.github.ronganam.dana.ui.shell.rememberNow
import io.github.ronganam.dana.ui.viewmodels.MainViewModel
import io.github.ronganam.dana.ui.viewmodels.Place
import io.github.ronganam.dana.ui.viewmodels.ThreadContext

/** The Day's pick for the Home controls page ("All controls"). */
internal const val HOME_PICK = "@home"

/** The Day's pick for a waiting run's page. */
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
 * The Day, the place the app opens on (server docs/day.md): the day line
 * ([DayPane]) from `GET /api/now` (`NowController`), with a connected app's
 * held calls (`HeldController`), the live activities and the jobs in its Now
 * block. A card opens in place; only "All" home controls and a waiting run
 * have a page of their own (beside the line unfolded, drilled into on the
 * cover).
 *
 * Client actions are done here: `open` (approval → its thread, notification →
 * its app, review → the review page, Open loops → Messages, a job → its
 * page), "Ask Dana about this" (the conversation with the item attached), and
 * where a thing on the line lives ([openRef]).
 */
@Composable
fun rememberDayDestination(viewModel: MainViewModel): Destination {
    val shell = viewModel.shellController
    val nc = viewModel.nowController
    val context = LocalContext.current
    val pick by shell.now.collectAsState()
    val payload by nc.payload.collectAsState()
    val hidden by nc.hidden.collectAsState()
    val drafts by nc.drafts.collectAsState()
    val undoing by nc.undoing.collectAsState()
    val loading by nc.loading.collectAsState()
    val failed by nc.failed.collectAsState()
    val updatedAt by nc.updatedAt.collectAsState()
    val liveList by nc.live.collectAsState()
    val now by rememberNow()
    val jobsList by viewModel.jobsController.list.collectAsState()
    val held by viewModel.heldController.calls.collectAsState()
    val heldAnswers by viewModel.heldController.answers.collectAsState()
    val heldPaused by viewModel.heldController.paused.collectAsState()
    val heldRefusals by viewModel.heldController.refusals.collectAsState()

    val line = remember(payload, now) { payload?.let { DayModel.line(it, now.toLocalTime()) } }
    val cards = remember(line, payload, hidden, held) {
        val p = payload
        if (line == null || p == null) null
        else DayModel.cards(line, held, p.items.filter { it.id !in hidden }, p.quiet.filter { it.id !in hidden })
    }
    val live = remember(liveList) { NowLive.rows(liveList) }
    val needs = remember(line, cards, hidden, held, live) {
        if (line == null || cards == null) 0 else DayModel.needs(line, cards, hidden, held, live.filter { it.waiting }.map { it.title }).size
    }
    // A job whose card asks in the queue is not said twice.
    val jobs = remember(jobsList, cards) {
        val asked = cards?.let { it.approvals + it.cards }.orEmpty().mapNotNull { i -> i.ref?.takeIf { it.type == "job" }?.id }.toSet()
        io.github.ronganam.dana.data.jobs.nowJobs(jobsList, asked)
    }
    val someday = remember(line, hidden) { line?.let { DayModel.someday(it, hidden) } }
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

    // An open card that left the queue (done, dismissed), a page whose run got its answer: closed.
    LaunchedEffect(cards, live, pick, home) {
        val cur = pick?.id
        if (cur != null && cards != null) {
            val gone = when {
                cur == HOME_PICK -> home == null
                cur.startsWith(LIVE_PICK) -> live.none { it.id == cur.removePrefix(LIVE_PICK) }
                else -> (cards.cards + cards.rest).none { it.id == cur }
            }
            if (gone) shell.selectNow(null)
        }
    }

    fun openClient(item: NowItem) {
        val n = item.notification
        when {
            // A job's card: its page ("Answer" puts the cursor in its box).
            item.ref?.type == "job" -> shell.fromDay { shell.openJob(item.ref.id) }
            item.ref?.type == "thread" -> {
                viewModel.showConversation(item.ref.id)
                shell.openThread()
            }
            n != null -> if (!PhoneNotificationActions.open(context, n.key, n.packageName)) {
                nc.notice("Couldn't open ${n.app ?: "it"}")
            }
            item.kind == "review" -> viewModel.openReview()
            // "All loops": Open loops, in Messages.
            NowModel.opensLoops(item) -> shell.fromDay(item = false) { shell.openRoute("loops") }
            // An unusual charge: "Ask Dana" about that transaction.
            item.ref?.type == "transaction" -> askAbout(viewModel, item)
            else -> shell.selectNow(item.id)
        }
    }

    fun keepOpen(cardId: String) {
        if (shell.now.value?.id != cardId) shell.selectNow(cardId)
    }

    val copyText = rememberCopyText()
    val handlers = remember(viewModel, copyText) {
        NowHandlers(
            perform = { item, action, isPrimary -> perform(viewModel, item, action, isPrimary, ::openClient) },
            open = { item -> shell.selectNow(item.id.takeIf { it != shell.now.value?.id }) },
            ask = { item -> askAbout(viewModel, item) },
            reply = { item, text ->
                val err = PhoneNotificationActions.reply(context, item.notification?.key, text)
                if (err == null) nc.replied(item, NowModel.writer(item), text) else nc.notice(err)
            },
            copy = { item, text -> copyText(text); openClient(item) },
            choice = { item, key, i -> nc.pickChoice(item.id, key, i) },
            check = { item, key, i -> nc.toggleCheck(item, key, i) },
            fewer = { item -> nc.fewer(item.kind, true) },
            drafts = DraftHandlers(
                edit = nc.replies::edit,
                // The card being written in stays open, also when a refresh puts another one first.
                type = { card, d, text -> keepOpen(card); nc.replies.type(d, text) },
                choose = { card, d, i -> keepOpen(card); nc.replies.choose(d, i) },
                send = nc.replies::send,
                another = nc.replies::another,
                find = { d -> shell.openThread(draftContext(d)) }
            ),
            suggested = nc.suggested::of,
            want = nc.suggested::want,
            details = { item -> item.notification?.let { n -> shell.fromDay { shell.openNotifItem(n.id) } } }
        )
    }
    val liveHandlers = remember(viewModel) {
        LiveHandlers(
            act = { row, action -> nc.actLive(row.id, action); if (shell.now.value?.id == LIVE_PICK + row.id) shell.selectNow(null) },
            open = { row -> openLive(viewModel, row) },
            review = { row -> shell.selectNow(LIVE_PICK + row.id) }
        )
    }
    val state = DayState(
        line = line,
        cards = cards,
        needs = needs,
        someday = someday,
        lede = payload?.lede,
        live = live,
        jobs = jobs,
        home = home,
        drafts = drafts,
        openId = pick?.id,
        undoing = undoing,
        failed = failed,
        loading = loading,
        now = now,
        updatedAt = updatedAt,
        heldAnswers = heldAnswers,
        heldPaused = heldPaused,
        heldRefusals = heldRefusals
    )
    val actions = remember(viewModel) {
        DayActions(
            refresh = { nc.refresh() },
            openBriefing = { edition -> shell.openFullPage(FullPage.MORNING, edition) },
            openRef = { title, ref -> openRef(viewModel, title, ref) },
            undo = { e -> nc.undoEntry(e) },
            answer = { a -> nc.answerEntry(a) },
            openPath = { path -> shell.fromDay(item = false) { openPath(viewModel, path) } },
            openKnow = { know ->
                ShadeWorker.seen(context, know.ids.toTypedArray())
                shell.fromDay(item = false) { openPath(viewModel, know.open) }
            },
            quietAct = { q, a -> nc.actQuiet(q, a) },
            home = homeState.handlers,
            allHome = { shell.selectNow(HOME_PICK) },
            openReminders = { shell.fromDay(item = false) { shell.openRoute("reminders") } },
            openJob = { id -> shell.fromDay { shell.openJob(id) } },
            allJobs = { shell.fromDay(item = false) { shell.openJob(null) } },
            approveHeld = { call, read -> viewModel.heldController.approve(call, read) },
            denyHeld = { call -> viewModel.heldController.deny(call) }
        )
    }

    val event by viewModel.dayController.opened.collectAsState()
    event?.let { EventSheet(it, now.toLocalDate()) { viewModel.dayController.closeEvent() } }

    // The two pages the Day opens; a card opens in place.
    val pickId = pick?.id
    val back = { shell.selectNow(null) }
    val stage: (@Composable () -> Unit)? = when {
        pickId == HOME_PICK -> {
            { HomeControlsPage(home, homeState.handlers, onBack = back) }
        }
        pickId?.startsWith(LIVE_PICK) == true -> live.firstOrNull { it.id == pickId.removePrefix(LIVE_PICK) }?.let { row ->
            { NowLiveStage(row, liveHandlers, onBack = back) }
        }
        else -> null
    }

    return Destination(
        place = Place.DAY,
        picked = stage != null,
        onBack = back,
        list = { DayPane(state, handlers, liveHandlers, actions) },
        stage = stage
    )
}

/** What an answer is about, for a conversation where Dana looks for what it misses. */
internal fun draftContext(d: NowBlock.Draft): ThreadContext =
    if (d.loopId.isBlank()) ThreadContext("notification", d.notificationId, d.to) else ThreadContext("loop", d.loopId, d.to)

/** Something on the day line tapped: where it lives; Back returns to the Day ([ShellController.fromDay][io.github.ronganam.dana.ui.viewmodels.ShellController.fromDay]). */
private fun openRef(viewModel: MainViewModel, title: String, ref: NowRef) {
    val shell = viewModel.shellController
    when (ref.type) {
        "task" -> shell.fromDay { shell.openReminder(ref.id) }
        "call" -> shell.fromDay { viewModel.openCall(ref.id) }
        "watch" -> shell.fromDay {
            shell.openRoute("watching")
            viewModel.watchingController.open(ref.id)
        }
        "shopping" -> shell.fromDay(item = false) { shell.openRoute("shopping") }
        "transaction" -> shell.openThread(ThreadContext("transaction", ref.id, title))
        "event" -> viewModel.dayController.openEvent(ref.id, title)
        "action" -> shell.fromDay(item = false) { shell.openRoute("actions") }
    }
}

/** Run [action]: server actions go to the controller, client ones are done here. */
private fun perform(viewModel: MainViewModel, item: NowItem, action: NowAction, isPrimary: Boolean, openClient: (NowItem) -> Unit) {
    val shell = viewModel.shellController
    // A job's card (server docs/jobs.md, "Now"): "Open job" opens it, "Answer" opens it with the cursor in its box;
    // its approve / deny go to the server like any card's.
    if (item.kind == "job" && item.ref?.type == "job" && (action.client || action.action == "answer")) {
        shell.fromDay { shell.openJob(item.ref.id, focusAsk = action.action != "open") }
        return
    }
    if (!action.client) {
        if (shell.now.value?.id == item.id) shell.selectNow(null)
        viewModel.nowController.act(item, action, isPrimary)
        return
    }
    when (action.action) {
        "open" -> openClient(item)
        // Something Dana told that leads somewhere: opened, it is handled.
        "go" -> {
            viewModel.nowController.act(item, NowAction("done", action.label), isPrimary = false)
            action.args.text("path")?.let { path -> shell.fromDay(item = false) { openPath(viewModel, path) } }
        }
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

/** A live row tapped: its conversation (a watch's run), a screen of the app, or the web page it names. */
internal fun openLive(viewModel: MainViewModel, row: NowLiveRow) =
    viewModel.shellController.fromDay(item = row.open.trim('/').startsWith("jobs/")) { openPath(viewModel, row.open) }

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
