package io.github.ronganam.dana.ui.shell.destinations

import androidx.compose.runtime.Composable
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.remember
import io.github.ronganam.dana.ui.screens.ideas.IdeasActions
import io.github.ronganam.dana.ui.screens.ideas.IdeasUi
import io.github.ronganam.dana.ui.viewmodels.MainViewModel

/**
 * What Dana suggests, for a screen that shows it: the Day's row and page, the Library's page. [keep]: something was
 * done on the page, so it stays open whatever would stand there by itself.
 */
@Composable
internal fun rememberIdeas(viewModel: MainViewModel, keep: () -> Unit = {}): IdeasUi {
    val ic = viewModel.ideasController
    val shown by ic.line.collectAsState()
    val all by ic.all.collectAsState()
    val failed by ic.failed.collectAsState()
    val open by ic.open.collectAsState()
    val after by ic.after.collectAsState()
    val starting by ic.starting.collectAsState()
    val actions = remember(viewModel) {
        IdeasActions(
            shown = { on -> if (on) ic.startPolling() else ic.stopPolling() },
            seen = ic::seen,
            open = { keep(); ic.openIdea(it) },
            choose = { idea, step -> keep(); ic.choose(idea, step) },
            type = { idea, text -> keep(); ic.type(idea, text) },
            doStep = { keep(); ic.doStep(it) },
            later = { idea, until -> keep(); ic.later(idea, until) },
            no = { idea, why -> keep(); ic.no(idea, why) },
            undoNo = { keep(); ic.undoNo() },
            reopen = { keep(); ic.reopen(it) },
            ask = { idea ->
                ic.talk(idea) { session ->
                    viewModel.showConversation(session)
                    viewModel.shellController.openThread()
                }
            },
            lookNow = ic::lookNow,
            looks = { viewModel.shellController.fromDay(item = false) { openPath(viewModel, "/screens/looks/looks") } }
        )
    }
    return IdeasUi(shown, all, failed, open, after, looking = starting || all?.running == true, edit = ic::edit, actions = actions)
}
