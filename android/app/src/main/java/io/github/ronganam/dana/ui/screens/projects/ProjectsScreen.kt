package io.github.ronganam.dana.ui.screens.projects

import androidx.activity.compose.BackHandler
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.*
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.unit.dp
import io.github.ronganam.dana.data.projects.ProjectsCore
import io.github.ronganam.dana.ui.adaptive.sidePaneWidth
import io.github.ronganam.dana.ui.components.circuit.PageHeader
import io.github.ronganam.dana.ui.shell.edgeRule
import io.github.ronganam.dana.ui.viewmodels.MainViewModel
import io.github.ronganam.dana.ui.viewmodels.ProjectsController

/**
 * What is open in Projects: the project page or a section page, with the open
 * entry beside it when the stage is ≥ 760dp wide, else over it. [cover] = the
 * cover screen (one level at a time, a back arrow in each level's header; the shell's Back pops too).
 */
@Composable
fun ProjectsStage(viewModel: MainViewModel, cover: Boolean) {
    val c = viewModel.projectsController
    val projectId by c.projectId.collectAsState()
    val items by c.items.collectAsState()
    val error by c.itemsError.collectAsState()
    val sectionId by c.sectionId.collectAsState()
    val entryId by c.entryId.collectAsState()
    val list by c.list.collectAsState()
    val its = items?.takeIf { it.project.id == projectId }
    when {
        projectId == null -> NothingOpen(c, list?.isEmpty() == true)
        its == null -> Column {
            PageHeader(list?.firstOrNull { it.id == projectId }?.title ?: "Project", onBack = if (cover) ({ c.leaveProject() }) else null)
            if (error == null) io.github.ronganam.dana.ui.screens.common.LoadingLine()
            else io.github.ronganam.dana.ui.screens.common.EmptyNote(error!!, error = true, actionLabel = "Try again", onAction = { c.refresh() })
        }
        else -> ProjectScope(ProjectsCore.langOf(its.project, its.sections)) {
            BackHandler(enabled = !cover && entryId != null) { c.closeEntry() }
            BoxWithConstraints(Modifier.fillMaxSize()) {
                val s = its.sections.firstOrNull { it.id == sectionId }
                val e = its.entries.firstOrNull { it.id == entryId }
                val beside = !cover && maxWidth >= 760.dp
                val paneW = if (maxWidth >= 1000.dp) 400.dp else 370.dp
                val main: @Composable () -> Unit = {
                    if (s != null) SectionPage(c, its, s, cover)
                    else ProjectPage(c, its, cover, onOpenCall = viewModel::openCall, onOpenPerson = viewModel::openPerson)
                }
                when {
                    e == null -> main()
                    beside -> Row(Modifier.fillMaxSize()) {
                        Box(Modifier.weight(1f).fillMaxHeight()) { main() }
                        Box(
                            Modifier.width(paneW).fillMaxHeight()
                                .background(MaterialTheme.colorScheme.surfaceContainerLow).edgeRule(start = true)
                        ) { EntryPane(c, its, e, viewModel.serverConfig.url, viewModel.serverConfig.token, overPage = false) }
                    }
                    else -> EntryPane(c, its, e, viewModel.serverConfig.url, viewModel.serverConfig.token)
                }
            }
        }
    }
}

@Composable
private fun NothingOpen(c: ProjectsController, empty: Boolean) {
    // One sentence and one action (the list beside it has the projects).
    if (empty) io.github.ronganam.dana.ui.screens.common.EmptyNote(
        "Keep a project in one place.",
        supporting = "A wedding, a trip, a flat hunt: decisions, notes, links and files.",
        actionLabel = "New project", onAction = { c.newProject() }
    ) else io.github.ronganam.dana.ui.screens.common.EmptyNote("Pick a project.")
}
