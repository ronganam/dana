package io.github.ronganam.dana.debug

import android.os.Bundle
import androidx.activity.ComponentActivity
import androidx.activity.compose.setContent
import androidx.activity.enableEdgeToEdge
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.safeDrawingPadding
import androidx.compose.material3.MaterialTheme
import androidx.compose.ui.Modifier
import io.github.ronganam.dana.data.jobs.JobsApi
import io.github.ronganam.dana.data.jobs.nowJobs
import io.github.ronganam.dana.data.network.ApiJson
import io.github.ronganam.dana.data.network.NowApi
import io.github.ronganam.dana.ui.screens.jobs.JobHandlers
import io.github.ronganam.dana.ui.screens.jobs.JobPage
import io.github.ronganam.dana.ui.screens.jobs.JobPageUi
import io.github.ronganam.dana.ui.screens.jobs.JobsListPane
import io.github.ronganam.dana.ui.screens.jobs.JobsListUi
import io.github.ronganam.dana.ui.screens.jobs.NewJobPage
import io.github.ronganam.dana.ui.screens.now.LiveHandlers
import io.github.ronganam.dana.ui.screens.now.NowHandlers
import io.github.ronganam.dana.ui.screens.now.NowListActions
import io.github.ronganam.dana.ui.screens.now.NowListPane
import io.github.ronganam.dana.ui.screens.now.NowListState
import io.github.ronganam.dana.ui.theme.DanaTheme
import kotlinx.serialization.json.jsonObject
import java.time.LocalDateTime

/**
 * Debug builds only: the jobs fixture (`jobs_web.json`, copied into the debug
 * assets at build time) drawn as the app draws it, without a server. Extras:
 * `screen` `list` (default) | `job` (the approval) | `choice` (the job with
 * the selection pending) | `now` (Now with the job's card and "Dana is on
 * it") | `new`; `theme` `light` (dark by default).
 *
 * `adb shell am start -n io.github.ronganam.dana/.debug.JobsPreviewActivity --es screen job --es theme light`
 */
class JobsPreviewActivity : ComponentActivity() {
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        val fixture = ApiJson.parseToJsonElement(assets.open("jobs_web.json").bufferedReader().use { it.readText() }).jsonObject
        val list = JobsApi.parseList(fixture["list"])
        val job = JobsApi.parseJob(fixture["job"])!!
        val choice = job.copy(card = list.jobs.first { it.id == "16" }, pending = JobsApi.parsePending(fixture["job_selection_pending"]))
        val now = NowApi.parse("""{"items":[${fixture["now_card"]}]}""")
        val light = intent.getStringExtra("theme") == "light"
        val screen = intent.getStringExtra("screen") ?: "list"
        val handlers = JobHandlers(
            answer = { _, _ -> }, select = { _, _ -> }, tell = { _, done -> done(true) }, cancelWait = {}, undo = {},
            openConversation = {}, checkNow = {}, markDone = {}, stop = {}, reopen = {}, delete = {}, edit = { _, _, _, _ -> }, retry = {}
        )
        enableEdgeToEdge()
        setContent {
            DanaTheme(darkTheme = !light) {
                Box(Modifier.fillMaxSize().background(MaterialTheme.colorScheme.background).safeDrawingPadding()) {
                    when (screen) {
                        "job" -> JobPage(JobPageUi(job, failed = false, working = false, busy = false), handlers, onBack = {})
                        "choice" -> JobPage(JobPageUi(choice, failed = false, working = false, busy = false), handlers, onBack = {})
                        "new" -> NewJobPage(creating = false, onBack = {}, onCreate = { _, _, done -> done(true) }, autoFocus = false)
                        "now" -> NowListPane(
                            NowListState(
                                payload = now, items = now.items, live = emptyList(), quiet = emptyList(), quietTotal = 0, drafts = emptyMap(),
                                openId = null, loading = false, failed = false, now = LocalDateTime.now(), updatedAt = System.currentTimeMillis(),
                                done = emptyList(), jobs = nowJobs(list)
                            ),
                            NowHandlers(perform = { _, _, _ -> }, open = {}, ask = {}, reply = { _, _ -> }, choice = { _, _, _ -> }, check = { _, _, _ -> }, schedule = { _, _ -> }),
                            LiveHandlers(act = { _, _ -> }, open = {}),
                            NowListActions(refresh = {}, quietAct = {}, openDay = {}, openDone = {})
                        )
                        else -> JobsListPane(JobsListUi(list, failed = false, off = false, selectedId = null), onBack = {}, onOpen = {}, onNew = {}, onRetry = {})
                    }
                }
            }
        }
    }
}
