package io.github.ronganam.dana.ui.shell.destinations

import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.padding
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.remember
import androidx.compose.ui.Modifier
import androidx.compose.ui.unit.dp
import io.github.ronganam.dana.data.sync.LiveRefresh
import io.github.ronganam.dana.ui.components.circuit.LocalPageBack
import io.github.ronganam.dana.ui.screens.jobs.JobHandlers
import io.github.ronganam.dana.ui.screens.jobs.JobPage
import io.github.ronganam.dana.ui.screens.jobs.JobPageUi
import io.github.ronganam.dana.ui.screens.jobs.JobsListPane
import io.github.ronganam.dana.ui.screens.jobs.JobsListUi
import io.github.ronganam.dana.ui.screens.jobs.NewJobPage
import io.github.ronganam.dana.ui.shell.Destination
import io.github.ronganam.dana.ui.shell.LocalShellLayout
import io.github.ronganam.dana.ui.shell.ShellLayout
import io.github.ronganam.dana.ui.theme.circuitColors
import io.github.ronganam.dana.ui.viewmodels.MainViewModel
import io.github.ronganam.dana.ui.viewmodels.Place

/**
 * Jobs (Library → Jobs; server docs/jobs.md, "The Jobs page"): the list in the
 * list pane, a job or a new one in the stage. On the cover the list, and a
 * job over it with a back arrow; unfolded side by side. Opened from Library,
 * Now ("Dana is on it", a job's card), pushes and paths ("jobs",
 * "jobs/<id>": [io.github.ronganam.dana.ui.viewmodels.ShellController.openJob]).
 */
@Composable
fun rememberJobsDestination(viewModel: MainViewModel): Destination {
    val c = viewModel.jobsController
    val shell = viewModel.shellController
    val stacked = LocalShellLayout.current == ShellLayout.STACKED
    val selected by c.selected.collectAsState()
    val newJob by c.newJob.collectAsState()
    val request by shell.jobRequest.collectAsState()

    // A route, a push or Now asked for a job (or the list).
    LaunchedEffect(request?.n) {
        val r = request ?: return@LaunchedEffect
        c.open(r.id, focusAsk = r.focusAsk)
        if (r.id == null) c.closeNew()
        shell.consumeJobRequest(r.n)
    }
    LaunchedEffect(c) { c.refresh() }
    // A push about the server's state: read the list (and the open job) again.
    LaunchedEffect(c) { LiveRefresh.pings.collect { c.refresh() } }
    val page = selected != null || newJob
    DisposableEffect(page) {
        shell.askHidden = page
        onDispose { shell.askHidden = false }
    }
    val back = { if (newJob) c.closeNew() else c.open(null) }

    return Destination(
        place = Place.LIBRARY,
        picked = stacked && page,
        onBack = back,
        list = {
            val list by c.list.collectAsState()
            val failed by c.failed.collectAsState()
            val off by c.off.collectAsState()
            JobsListPane(
                JobsListUi(list, failed, off, selectedId = if (stacked) null else selected),
                onBack = LocalPageBack.current,
                onOpen = { c.open(it) },
                onNew = { c.startNew() },
                onRetry = { c.refresh() },
                onResumeOffers = { c.resumeOffers() },
                onOfferAgain = { c.offerAgain(it) },
            )
        },
        stage = {
            val stageBack = if (stacked) back else null
            when {
                newJob -> {
                    val creating by c.creating.collectAsState()
                    NewJobPage(creating, onBack = stageBack, onCreate = { text, due, done -> c.create(text, due, done) })
                }
                selected != null -> JobStage(viewModel, selected!!, stageBack)
                else -> Text(
                    "Pick a job to see where it stands, or start a new one.",
                    style = MaterialTheme.typography.bodyLarge, color = circuitColors.inkSoft,
                    modifier = Modifier.fillMaxSize().padding(horizontal = 24.dp, vertical = 28.dp)
                )
            }
        },
    )
}

/** The open job's page, wired to the controller. */
@Composable
private fun JobStage(viewModel: MainViewModel, id: String, onBack: (() -> Unit)?) {
    val c = viewModel.jobsController
    val shell = viewModel.shellController
    val job by c.job.collectAsState()
    val failed by c.jobFailed.collectAsState()
    val working by c.working.collectAsState()
    val busy by c.busy.collectAsState()
    val focus by c.askFocus.collectAsState()
    val handlers = remember(id, viewModel) {
        JobHandlers(
            answer = { callId, yes -> c.answer(id, callId, yes) },
            select = { callId, options -> c.select(id, callId, options) },
            tell = { text, done -> c.tell(id, text, done) },
            cancelWait = { w -> c.cancelWait(id, w) },
            undo = { s -> c.undoStep(id, s) },
            openConversation = {
                viewModel.showConversation(c.job.value?.sessionId ?: "job-$id")
                shell.openThread()
            },
            checkNow = { c.checkNow(id) },
            markDone = { c.close(id, stop = false) },
            stop = { c.close(id, stop = true) },
            reopen = { c.reopen(id) },
            delete = { c.delete(id) },
            edit = { title, goal, due, clear -> c.edit(id, title.ifBlank { null }, goal.ifBlank { null }, due, clear) },
            retry = { c.open(id) },
        )
    }
    JobPage(
        JobPageUi(job?.takeIf { it.id == id }, failed, id in working, busy, focus),
        handlers, onBack
    )
}
