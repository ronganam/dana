package io.github.ronganam.dana.ui.shell.destinations

import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.padding
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.unit.dp
import io.github.ronganam.dana.ui.theme.circuitColors
import io.github.ronganam.dana.data.watches.WatchRun
import io.github.ronganam.dana.ui.screens.watching.NewWatchPage
import io.github.ronganam.dana.ui.screens.watching.WatchDetailPage
import io.github.ronganam.dana.ui.screens.watching.WatchingList
import io.github.ronganam.dana.ui.shell.Destination
import io.github.ronganam.dana.ui.shell.HeaderAsk
import io.github.ronganam.dana.ui.shell.LocalShellLayout
import io.github.ronganam.dana.ui.shell.ShellLayout
import io.github.ronganam.dana.ui.viewmodels.MainViewModel
import io.github.ronganam.dana.ui.viewmodels.Place

/**
 * Watching (server docs/watches.md; docs/phone.md, "Watching"): the list
 * ([WatchingList]: sections, a switch per watch, a field to make one in
 * words), one watch ([WatchDetailPage]) and a new one ([NewWatchPage]).
 * Folded the list drills into a watch; unfolded the stage beside the list
 * shows the open watch, the new one, or one line saying what opens there.
 * Visible, [io.github.ronganam.dana.ui.viewmodels.WatchingController]
 * follows the engine's live stream and the runs' live activities.
 */
@Composable
fun rememberWatchingDestination(viewModel: MainViewModel): Destination {
    val c = viewModel.watchingController
    val shell = viewModel.shellController
    val selected by c.selected.collectAsState()
    val newWatch by c.newWatch.collectAsState()

    DisposableEffect(c) {
        c.start()
        onDispose { c.stop() }
    }
    val page = selected != null || newWatch != null
    DisposableEffect(page) {
        shell.askHidden = page
        onDispose { shell.askHidden = false }
    }
    val openRun: (WatchRun) -> Unit = { run ->
        viewModel.showConversation(run.sessionId)
        shell.openThread()
    }
    val back = { if (newWatch != null) c.closeNew() else c.open(null) }

    return Destination(
        place = Place.WATCHING,
        picked = page,
        onBack = back,
        list = {
            WatchingList(
                controller = c,
                selectedId = selected,
                onOpen = { c.open(it) },
                onOpenRun = openRun,
                headerAsk = if (LocalShellLayout.current == ShellLayout.STACKED) ({ HeaderAsk(viewModel, conversation = true) }) else null,
            )
        },
        stage = {
            val id = selected
            val stacked = LocalShellLayout.current == ShellLayout.STACKED
            when {
                newWatch != null -> NewWatchPage(c, showBack = stacked, onBack = back)
                id != null -> WatchDetailPage(c, id, showBack = stacked, onBack = back, onOpenRun = openRun)
                else -> Box(Modifier.fillMaxSize().padding(24.dp), contentAlignment = Alignment.Center) {
                    Text(
                        "Pick a watch to see what it does and what it did.",
                        style = MaterialTheme.typography.bodyLarge, color = circuitColors.inkSoft
                    )
                }
            }
        },
        // Its header has the buttons (PlaceHeader's trailing slot).
        askSlot = false,
        // A row carries a switch beside its line in words: unfolded landscape gives the list a little more room.
        listWidth = if (io.github.ronganam.dana.ui.adaptive.windowWidthDp() >= 1000) 400.dp else null,
    )
}
