package io.github.ronganam.dana.ui.screens.projects

import io.github.ronganam.dana.ui.components.arrive
import io.github.ronganam.dana.data.money.MoneyFormat
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.remember
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.foundation.shape.RoundedCornerShape
import io.github.ronganam.dana.ui.theme.hues
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.semantics.selected
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.unit.dp
import io.github.ronganam.dana.data.projects.Project
import io.github.ronganam.dana.data.projects.ProjectsCore
import io.github.ronganam.dana.data.projects.Section
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.Add
import io.github.ronganam.dana.ui.components.ContentTitle
import io.github.ronganam.dana.ui.components.circuit.HeaderAction
import io.github.ronganam.dana.ui.components.circuit.LocalPageBack
import io.github.ronganam.dana.ui.components.circuit.PageHeader
import io.github.ronganam.dana.ui.screens.common.isolatedParts
import io.github.ronganam.dana.ui.viewmodels.ProjectsController
import java.time.LocalDate

/**
 * The project list. [tree] (unfolded side pane): the open project is marked and
 * its overview and sections hang under it, so the side pane is also the way
 * around a project. Without it (cover screen) a tap opens the project.
 */
@Composable
internal fun ProjectList(c: ProjectsController, tree: Boolean) {
    val list by c.list.collectAsState()
    val error by c.listError.collectAsState()
    val showArchived by c.showArchived.collectAsState()
    val openId by c.projectId.collectAsState()
    val items by c.items.collectAsState()
    val sectionId by c.sectionId.collectAsState()
    val today = remember { LocalDate.now() }
    val all = list?.let(ProjectsCore::orderProjects).orEmpty()
    val archived = all.count { it.archived }
    val shown = all.filter { showArchived || !it.archived || it.id == openId }

    Column(Modifier.fillMaxSize().verticalScroll(rememberScrollState()).padding(bottom = 24.dp)) {
        PageHeader(
            "Projects",
            onBack = LocalPageBack.current,
            supporting = when {
                list == null && error == null -> "Loading…"
                else -> ProjectsCore.plural(all.size - archived, "project") + if (archived > 0) " · $archived archived" else ""
            },
            actions = { HeaderAction(Icons.Filled.Add, "New project", onClick = { c.newProject() }) }
        )
        Column(Modifier.padding(horizontal = 16.dp)) {
            error?.let {
                Text(it, style = MaterialTheme.typography.bodyMedium, color = MaterialTheme.colorScheme.error,
                    modifier = Modifier.padding(vertical = 8.dp))
                ActButton("Try again") { c.refresh() }
            }
            if (list != null && all.isEmpty()) {
                Column(Modifier.padding(vertical = 24.dp)) {
                    Text("Keep a project in one place.", style = MaterialTheme.typography.titleLarge)
                    Text(
                        "A wedding, a trip, a flat hunt: decisions with their options side by side, notes, links and the files people send.",
                        style = MaterialTheme.typography.bodyMedium, color = MaterialTheme.colorScheme.onSurfaceVariant,
                        modifier = Modifier.padding(top = 6.dp, bottom = 14.dp)
                    )
                    ActButton("New project", act = Act.FILLED) { c.newProject() }
                }
            }
            Spacer(Modifier.height(8.dp))
            val picked = hues.tint(MaterialTheme.colorScheme.primary)
            Joined(shown, tint = { p -> if (tree && p.id == openId && sectionId == null) picked else null }) { p ->
                val i = shown.indexOf(p)
                val open = tree && p.id == openId
                Column(Modifier.arrive("projects", i)) {
                    ProjectRow(p, today, selected = open && sectionId == null) { c.openProject(p.id); c.openSection(null) }
                    if (open) {
                        val its = items?.takeIf { it.project.id == p.id }
                        its?.sections?.forEach { s ->
                            SectionRow(s, ProjectsCore.sectionState(s, its.entries, ProjectsCore.langOf(its.project, its.sections)).line,
                                selected = s.id == sectionId) { c.openSection(s.id) }
                        }
                        if (!its?.sections.isNullOrEmpty()) Spacer(Modifier.height(6.dp))
                    }
                }
            }
            if (archived > 0) {
                ActButton(
                    (if (showArchived) "Hide" else "Show") + " archived ($archived)",
                    modifier = Modifier.padding(top = 8.dp)
                ) { c.toggleArchived() }
            }
        }
    }
}

@Composable
private fun ProjectRow(p: Project, today: LocalDate, selected: Boolean, modifier: Modifier = Modifier, onClick: () -> Unit) {
    val budget = ProjectsCore.budgetInfo(p)
    val muted = MaterialTheme.colorScheme.onSurfaceVariant
    // The row keeps the interface's geometry; a Hebrew title and its line share the text column's right edge.
    Row(
        modifier.fillMaxWidth().heightIn(min = 64.dp)
            .clickable(role = Role.Tab, onClick = onClick).semantics { this.selected = selected }
            .padding(horizontal = 16.dp, vertical = 10.dp),
        verticalAlignment = Alignment.CenterVertically
    ) {
        ProjectTile(p.icon, p.color)
        val line = listOfNotNull(
            ProjectsCore.projectLine(p, today).ifBlank { null },
            budget?.let {
                if (it.budget != null) "${MoneyFormat.thousands(it.committed)} of ${MoneyFormat.thousands(it.budget)}"
                else "${MoneyFormat.thousands(it.committed)} committed"
            },
            if (p.archived) "archived" else null,
            p.sharedBy?.let { "shared by $it" + if (p.access == "read") " · view only" else "" }
        ).joinToString(" · ")
        ContentTitle(
            p.title, Modifier.weight(1f).padding(horizontal = 12.dp),
            supporting = isolatedParts(line).ifEmpty { null }, titleLines = 2, supportingLines = 2,
            titleColor = if (p.archived) muted else MaterialTheme.colorScheme.onSurface,
            supportingColor = muted
        )
        if (p.decisions > 0) DecidedRing(p.decided, p.decisions)
    }
}

@Composable
private fun SectionRow(s: Section, line: String, selected: Boolean, onClick: () -> Unit) {
    val accent = MaterialTheme.colorScheme.primary
    Row(
        Modifier.fillMaxWidth().heightIn(min = 48.dp).padding(horizontal = 8.dp)
            .clip(RoundedCornerShape(12.dp))
            .then(if (selected) Modifier.background(hues.tint(accent)) else Modifier)
            .clickable(role = Role.Tab, onClick = onClick)
            .semantics { this.selected = selected }
            .padding(start = 48.dp, end = 8.dp, top = 6.dp, bottom = 6.dp),
        verticalAlignment = Alignment.CenterVertically
    ) {
        Box(Modifier.width(28.dp)) { SectionGlyph(s.icon, s.isOptions, size = 18.dp) }
        ContentTitle(
            s.title, Modifier.weight(1f), supporting = line,
            titleStyle = MaterialTheme.typography.bodyLarge,
            titleColor = if (selected) hues.text(accent) else MaterialTheme.colorScheme.onSurface,
            supportingColor = MaterialTheme.colorScheme.onSurfaceVariant
        )
    }
}
