package io.github.ronganam.dana.ui.screens.loops

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.imePadding
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.widthIn
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.itemsIndexed
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.remember
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.unit.dp
import io.github.ronganam.dana.data.models.Loop
import io.github.ronganam.dana.ui.components.HueInitials
import io.github.ronganam.dana.ui.components.arrive
import io.github.ronganam.dana.ui.components.circuit.PageHeader
import io.github.ronganam.dana.ui.components.circuit.Segment
import io.github.ronganam.dana.ui.components.circuit.SegmentedTabs
import io.github.ronganam.dana.ui.screens.common.QuietEmptyState
import io.github.ronganam.dana.ui.screens.common.isolatedParts
import io.github.ronganam.dana.ui.screens.now.NowRowLayout
import io.github.ronganam.dana.ui.screens.now.TextAction
import io.github.ronganam.dana.ui.theme.circuitColors
import io.github.ronganam.dana.ui.viewmodels.LoopMath
import io.github.ronganam.dana.ui.viewmodels.LoopView
import io.github.ronganam.dana.ui.viewmodels.MainViewModel

/**
 * Waiting (Messages' Waiting row; server docs/notifications.md → "Open
 * loops"): who waits for the user and for whom they wait, by person
 * ([WaitingPersonCard]), in two views. What was put off, done or dismissed is
 * under the list, each a page of its own with the way back. Opened from a
 * notification it stands at that person ([ShellController.loopFocus][io.github.ronganam.dana.ui.viewmodels.ShellController.loopFocus]).
 */
@Composable
fun LoopsScreen(viewModel: MainViewModel, onBack: (() -> Unit)?) {
    val c = viewModel.loopsController
    val view by c.view.collectAsState()
    val loops by c.loops.collectAsState()
    val counts by c.counts.collectAsState()
    val failed by c.failed.collectAsState()
    val writing by c.writing.collectAsState()
    val acted by c.acted.collectAsState()
    val hidden by viewModel.nowController.hidden.collectAsState()
    val focus by viewModel.shellController.loopFocus.collectAsState()
    LaunchedEffect(focus) { c.open(focus) }
    val handlers = rememberWaitingHandlers(viewModel)
    val list = remember(loops, hidden, acted, view) {
        loops?.filter { it.cardId !in hidden && (view.closed || it.id !in acted) && (view.closed || it.onMe == (view == LoopView.ON_ME)) }
    }
    Column(Modifier.fillMaxSize().imePadding(), horizontalAlignment = Alignment.CenterHorizontally) {
        if (view.closed) PageHeader(view.label, { c.select(LoopView.ON_ME) })
        else {
            PageHeader("Waiting", onBack)
            Box(Modifier.widthIn(max = 640.dp).padding(horizontal = 16.dp, vertical = 4.dp).align(Alignment.Start)) {
                SegmentedTabs(
                    LoopView.OPEN.map { Segment(it.label, it.count(counts)) }, LoopView.OPEN.indexOf(view), { c.select(LoopView.OPEN[it]) }
                )
            }
        }
        when {
            list == null && failed -> QuietEmptyState("Can't reach Dana.", "Who waits shows here once the server answers.", actionLabel = "Try again", onAction = { c.fetch() })
            list == null -> Text("Looking…", style = MaterialTheme.typography.bodyMedium, color = MaterialTheme.colorScheme.onSurfaceVariant, modifier = Modifier.padding(16.dp))
            view.closed -> Closed(list, view) { l -> c.act(l, "restore") }
            else -> {
                val people = remember(list, focus) { WaitingModel.people(list, focus) }
                LazyColumn(
                    Modifier.widthIn(max = 640.dp).fillMaxSize(), contentPadding = PaddingValues(start = 12.dp, end = 12.dp, top = 8.dp, bottom = 32.dp),
                    verticalArrangement = Arrangement.spacedBy(8.dp)
                ) {
                    if (people.isEmpty()) item(key = "empty") {
                        QuietEmptyState(view.empty, if (view == LoopView.ON_ME) "Questions, missed calls and promises come here, and go by themselves when you answer." else "")
                    }
                    itemsIndexed(people, key = { _, p -> p.key }) { i, p -> WaitingPersonCard(p, handlers, writing, lead = i == 0, Modifier.arrive("loops", i)) }
                    item(key = "closed") {
                        Column(Modifier.padding(start = 4.dp, top = 8.dp)) {
                            LoopView.CLOSED.filter { it.count(counts) > 0 }.forEach { v -> TextAction("${v.label} · ${v.count(counts)}", circuitColors.inkSoft) { c.select(v) } }
                        }
                    }
                }
            }
        }
    }
}

/** What was put off or is over: one line each, and the way back. */
@Composable
private fun Closed(list: List<Loop>, view: LoopView, restore: (Loop) -> Unit) {
    if (list.isEmpty()) return QuietEmptyState(view.empty, "")
    LazyColumn(Modifier.widthIn(max = 640.dp).fillMaxSize(), contentPadding = PaddingValues(bottom = 32.dp)) {
        itemsIndexed(list, key = { _, l -> l.id }) { _, l ->
            NowRowLayout(
                l.title, supporting = isolatedParts(LoopMath.meta(l) { WaitingModel.at(it) }), lines = 2,
                leading = { HueInitials(l.who.ifBlank { l.title }, size = 40.dp) },
                trailing = { TextAction("Bring back", circuitColors.accent, spoken = "Bring back ${l.title}") { restore(l) } }
            )
        }
    }
}
