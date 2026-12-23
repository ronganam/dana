package io.github.ronganam.dana.ui.screens.jobs

import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.outlined.Add
import androidx.compose.material3.Button
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.unit.dp
import io.github.ronganam.dana.data.jobs.JobsList
import io.github.ronganam.dana.data.jobs.jobsKicker
import io.github.ronganam.dana.data.jobs.offersView
import io.github.ronganam.dana.ui.components.arrive
import io.github.ronganam.dana.ui.components.circuit.GroupedSection
import io.github.ronganam.dana.ui.components.circuit.PageHeader
import io.github.ronganam.dana.ui.components.circuit.SectionHeader
import io.github.ronganam.dana.ui.components.content
import io.github.ronganam.dana.ui.screens.common.EmptyNote
import io.github.ronganam.dana.ui.screens.common.LoadingLine
import io.github.ronganam.dana.ui.theme.circuitColors

/** What the Jobs list draws (from [io.github.ronganam.dana.ui.viewmodels.JobsController], or a fixture in the debug preview). */
class JobsListUi(
    val list: JobsList?,
    val failed: Boolean,
    /** Jobs are off for this account (403). */
    val off: Boolean,
    /** The open job's row is marked (the stage beside the list). */
    val selectedId: String?,
)

/** The empty list's sentence (docs/jobs.md, "The Jobs page"). */
const val JOBS_EMPTY = "Ask Dana to take care of something that takes a few days, like getting a repair done or a refund back."

/**
 * The Jobs list (Library → Jobs): its page header (back to Library, "4 active · 2
 * need you"), the one filled "New job", the active jobs (needing you first,
 * as the server orders them), "Closed" (title, outcome, when) and, when there
 * is something to change, "Tasks Dana offered to take" (paused, or the tasks
 * the user said no to, each with "Offer again"). Loading is
 * a thin line, a failure one sentence with Try again, an empty list the
 * sentence that says what a job is.
 */
@Composable
fun JobsListPane(
    ui: JobsListUi,
    onBack: (() -> Unit)?,
    onOpen: (String) -> Unit,
    onNew: () -> Unit,
    onRetry: () -> Unit,
    onResumeOffers: () -> Unit = {},
    onOfferAgain: (String) -> Unit = {},
    modifier: Modifier = Modifier,
) {
    val c = circuitColors
    val list = ui.list
    Column(modifier.fillMaxSize()) {
        PageHeader(
            "Jobs",
            onBack = onBack,
            supporting = when {
                list != null -> jobsKicker(list)
                ui.off -> "Off on your Dana"
                ui.failed -> "Couldn't reach Dana"
                else -> "Loading…"
            }
        )
        if (list == null && !ui.failed && !ui.off) LoadingLine()
        Column(
            Modifier.weight(1f).fillMaxWidth().verticalScroll(rememberScrollState())
                .padding(start = 16.dp, end = 16.dp, top = 8.dp, bottom = 32.dp)
        ) {
            when {
                list == null && ui.off -> EmptyNote(
                    "Jobs are off on your Dana.",
                    supporting = "An admin turns them on under Add-ons."
                )
                list == null && ui.failed -> EmptyNote(
                    "Couldn't load your jobs. Check the connection, then try again.",
                    actionLabel = "Try again", error = true, onAction = onRetry
                )
                list != null -> {
                    Button(
                        onClick = onNew,
                        colors = ButtonDefaults.buttonColors(containerColor = c.accentFilled, contentColor = c.onAccentFilled),
                        modifier = Modifier.heightIn(min = 48.dp)
                    ) {
                        Icon(Icons.Outlined.Add, contentDescription = null, modifier = Modifier.size(20.dp))
                        Spacer(Modifier.width(8.dp))
                        Text("New job", style = MaterialTheme.typography.labelLarge)
                    }
                    if (list.jobs.isEmpty() && list.closed.isEmpty()) Text(
                        JOBS_EMPTY,
                        style = MaterialTheme.typography.bodyLarge, color = c.inkSoft,
                        modifier = Modifier.padding(top = 20.dp, start = 4.dp, end = 4.dp)
                    )
                    var index = 0
                    if (list.jobs.isNotEmpty()) {
                        SectionHeader("Active", Modifier.padding(top = 24.dp), meta = list.jobs.size.toString())
                        GroupedSection {
                            list.jobs.forEach { j ->
                                val i = index++
                                item(key = "a" + j.id, modifier = Modifier.arrive("jobs", i)) { JobRow(j, selected = j.id == ui.selectedId) { onOpen(j.id) } }
                            }
                        }
                    }
                    if (list.closed.isNotEmpty()) {
                        SectionHeader("Closed", Modifier.padding(top = 24.dp), meta = list.closed.size.toString())
                        GroupedSection {
                            list.closed.forEach { j ->
                                val i = index++
                                item(key = "c" + j.id, modifier = Modifier.arrive("jobs", i)) { JobRow(j, selected = j.id == ui.selectedId) { onOpen(j.id) } }
                            }
                        }
                    }
                    offersView(list.offers)?.let { o ->
                        SectionHeader("Tasks Dana offered to take", Modifier.padding(top = 24.dp))
                        GroupedSection {
                            o.pauseNote?.let { note -> item(key = "offers-paused") { OfferRow(note, onResumeOffers) } }
                            o.declined.forEach { d -> item(key = "o" + d.id) { OfferRow(d.title) { onOfferAgain(d.id) } } }
                        }
                    }
                    Spacer(Modifier.height(8.dp))
                }
            }
        }
    }
}

/** One line of the offers part: what is so, and "Offer again". */
@Composable
private fun OfferRow(text: String, onAgain: () -> Unit) {
    Row(Modifier.fillMaxWidth().heightIn(min = 64.dp).padding(start = 16.dp, end = 4.dp, top = 8.dp, bottom = 8.dp), verticalAlignment = Alignment.CenterVertically) {
        Text(text, style = MaterialTheme.typography.bodyLarge.content(), color = circuitColors.ink, modifier = Modifier.weight(1f))
        TextButton(onClick = onAgain, modifier = Modifier.heightIn(min = 48.dp)) { Text("Offer again") }
    }
}
