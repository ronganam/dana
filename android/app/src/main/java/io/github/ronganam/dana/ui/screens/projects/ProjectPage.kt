package io.github.ronganam.dana.ui.screens.projects

import io.github.ronganam.dana.data.money.MoneyFormat
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import io.github.ronganam.dana.data.projects.BudgetInfo
import io.github.ronganam.dana.data.projects.Entry
import io.github.ronganam.dana.data.projects.KeeperProposal
import io.github.ronganam.dana.data.projects.ProjectItems
import io.github.ronganam.dana.data.projects.ProjectKeeper
import io.github.ronganam.dana.data.projects.ProjectsCore
import io.github.ronganam.dana.data.projects.Section
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.outlined.Notes
import androidx.compose.material.icons.outlined.AttachFile
import androidx.compose.material.icons.outlined.Call
import androidx.compose.material.icons.outlined.Circle
import androidx.compose.material.icons.filled.Add
import androidx.compose.material.icons.filled.CheckCircle
import androidx.compose.material.icons.automirrored.filled.KeyboardArrowRight
import androidx.compose.material.icons.outlined.Edit
import androidx.compose.material.icons.outlined.Link
import androidx.compose.material.icons.outlined.TableRows
import androidx.compose.material3.Icon
import io.github.ronganam.dana.ui.components.ContentTitle
import io.github.ronganam.dana.ui.components.circuit.HeaderAction
import io.github.ronganam.dana.ui.components.circuit.PageHeader
import io.github.ronganam.dana.ui.screens.common.isolatedParts
import io.github.ronganam.dana.ui.components.MenuEntry
import io.github.ronganam.dana.ui.components.OverflowMenu
import io.github.ronganam.dana.ui.viewmodels.ProjectsController
import java.time.LocalDate

/**
 * A project: its hero (date, decisions made), the budget, then sections of
 * joined rows on tonal groups: decisions, notes, from calls, other items,
 * tasks. From ~720dp two columns: the sections on the left, budget / other
 * items / tasks on the right.
 */
@Composable
internal fun ProjectPage(
    c: ProjectsController,
    items: ProjectItems,
    cover: Boolean,
    onOpenCall: (String) -> Unit = {},
    onOpenPerson: (String) -> Unit = {}
) {
    val p = items.project
    val lang = LocalProjectLang.current
    val keeper by c.keeper.collectAsState()
    val compiling by c.compiling.collectAsState()
    val decisions = items.sections.filter { it.isOptions }
    val notes = items.sections.filter { !it.isOptions }
    val loose = items.entries.filter { it.sectionId == null }
    val today = remember { LocalDate.now() }
    val cd = ProjectsCore.countdown(p.targetDate, today, lang)
    val budget = ProjectsCore.budgetInfo(p, items.sections, items.entries)
    val decided = decisions.count { ProjectsCore.sectionState(it, items.entries, lang).decided }
    val decidedText = lang.t("$decided of ${decisions.size} decided", "$decided מתוך ${decisions.size} הוחלטו")

    BoxWithConstraints(Modifier.fillMaxSize()) {
        val w = maxWidth
        val two = w >= 720.dp
        val margin = if (maxWidth >= 600.dp) 28.dp else 18.dp
        Column(Modifier.fillMaxSize().verticalScroll(rememberScrollState()).padding(bottom = 32.dp)) {
            // One header: the back arrow on the cover, the title, Edit project; the date and progress in words under it.
            PageHeader(
                p.title,
                onBack = if (cover) ({ c.leaveProject() }) else null,
                supporting = isolatedParts(listOfNotNull(
                    cd?.let { "${it.date} · ${it.label}" },
                    if (decisions.isNotEmpty()) decidedText else null,
                    if (p.archived) "Archived" else null,
                    p.sharedBy?.let { "Shared by $it" + if (p.access == "read") " · view only" else "" }
                ).joinToString(" · ")).ifEmpty { null },
                actions = if (p.canEdit && p.isOwner) ({ HeaderAction(Icons.Outlined.Edit, "Edit project", onClick = { c.editProject() }) }) else null
            )
            Column(Modifier.padding(horizontal = margin)) {
            if (p.description.isNotBlank()) Text(p.description, style = quietText(17).byContent(),
                color = MaterialTheme.colorScheme.onSurfaceVariant, modifier = Modifier.fillMaxWidth().padding(top = 4.dp))
            if (p.canEdit) Row(Modifier.padding(top = 12.dp), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                ActButton("Add a decision", act = Act.TONAL) { c.newSection("options") }
                ActButton("Add notes") { c.newSection("notes") }
            }
            if (two) Row(horizontalArrangement = Arrangement.spacedBy(28.dp)) {
                Column(Modifier.weight(1f)) {
                    SectionsBlock(c, items, decisions, notes, decidedText)
                    keeper?.takeIf { !it.isEmpty }?.let { FromCallsBlock(c, items, it, compiling, onOpenCall, onOpenPerson) }
                }
                Column(Modifier.width(320.dp)) { AsideBlock(c, items, budget, loose) }
            } else {
                budget?.let { Spacer(Modifier.height(16.dp)); BudgetCard(it) }
                SectionsBlock(c, items, decisions, notes, decidedText)
                keeper?.takeIf { !it.isEmpty }?.let { FromCallsBlock(c, items, it, compiling, onOpenCall, onOpenPerson) }
                AsideBlock(c, items, null, loose)
            }
            }
        }
    }
}

/** Decisions, then notes: one joined row per section (its glyph, title, state line and meta). */
@Composable
private fun SectionsBlock(c: ProjectsController, items: ProjectItems, decisions: List<Section>, notes: List<Section>, decidedText: String) {
    val canEdit = items.project.canEdit
    PageSection(t("Decisions", "החלטות"), if (decisions.isNotEmpty()) decidedText else null)
    if (decisions.isEmpty()) Text(
        if (canEdit) t("No decisions yet. Add one, or ask Dana to collect the options.", "אין עדיין החלטות. אפשר להוסיף, או לבקש מדנה לאסוף אפשרויות.")
        else t("No decisions.", "אין החלטות."),
        style = MaterialTheme.typography.bodyMedium.byContent(), color = MaterialTheme.colorScheme.onSurfaceVariant
    )
    Joined(decisions) { SectionRow(c, it, items) }
    if (notes.isNotEmpty()) {
        PageSection(t("Notes", "הערות"))
        Joined(notes) { SectionRow(c, it, items) }
    }
}

@Composable
private fun SectionRow(c: ProjectsController, s: Section, items: ProjectItems) {
    val lang = LocalProjectLang.current
    val st = ProjectsCore.sectionState(s, items.entries, lang)
    val mine = items.entries.filter { it.sectionId == s.id }
    val files = mine.sumOf { it.files.size }
    val price = ProjectsCore.priceRange(st)
    // The state in one line: "Chosen: X" / "3 options · 1 shortlisted", then the price range and files.
    val line = listOfNotNull(
        st.line,
        price.ifEmpty { null },
        if (files > 0) ProjectsCore.plural(files, "file") else null
    ).joinToString(" · ")
    Row(
        Modifier.fillMaxWidth().heightIn(min = 64.dp).clickable(role = Role.Button) { c.openSection(s.id) }
            .padding(horizontal = 16.dp, vertical = 10.dp),
        verticalAlignment = Alignment.CenterVertically
    ) {
        Box(Modifier.width(32.dp), contentAlignment = Alignment.Center) {
            if (st.decided) Icon(Icons.Filled.CheckCircle, contentDescription = "Decided", tint = decisionColor("chosen"), modifier = Modifier.size(22.dp))
            else SectionGlyph(s.icon, s.isOptions)
        }
        Spacer(Modifier.width(12.dp))
        ContentTitle(
            s.title, Modifier.weight(1f), supporting = isolatedParts(line),
            titleLines = 2, supportingLines = 2,
            supportingColor = MaterialTheme.colorScheme.onSurfaceVariant
        )
        Icon(Icons.AutoMirrored.Filled.KeyboardArrowRight, contentDescription = null,
            tint = MaterialTheme.colorScheme.onSurfaceVariant, modifier = Modifier.padding(start = 8.dp).size(20.dp))
    }
}

/**
 * "From calls" (server docs/knowledge.md → "The project keeper"): paid line
 * (budget / paid / remaining), pending proposals (Apply; Dismiss in ⋯), people,
 * calls (5 then "All N calls"), and "Read the calls again".
 */
@OptIn(ExperimentalLayoutApi::class)
@Composable
private fun FromCallsBlock(
    c: ProjectsController,
    items: ProjectItems,
    keeper: ProjectKeeper,
    compiling: Boolean,
    onOpenCall: (String) -> Unit,
    onOpenPerson: (String) -> Unit
) {
    val canEdit = items.project.canEdit
    var showAllCalls by rememberSaveable(items.project.id) { mutableStateOf(false) }

    PageSection(t("From calls", "משיחות"), if (keeper.calls.isNotEmpty()) keeper.calls.size.toString() else null)

    val kb = keeper.budget
    if (kb != null && (keeper.payments.isNotEmpty() || kb.paid > 0.0)) {
        val parts = buildList {
            add("${t("Paid", "שולם")} ${MoneyFormat.major(kb.paid)}")
            kb.budget?.let { add("${t("of", "מתוך")} ${MoneyFormat.major(it)}") }
            kb.remaining?.let { add("${t("remaining", "נשאר")} ${MoneyFormat.major(it)}") }
            if (kb.leftToPay > 0.0) add("${t("left to pay on chosen", "נותר לשלם על מה שנבחר")} ${MoneyFormat.major(kb.leftToPay)}")
        }.joinToString(" · ")
        Text(parts, style = MaterialTheme.typography.bodyLarge.copy(fontWeight = FontWeight.Medium), modifier = Modifier.padding(bottom = 10.dp))
    }

    if (keeper.proposals.isNotEmpty()) {
        Joined(keeper.proposals, Modifier.padding(bottom = 12.dp)) { prop ->
            ProposalItemRow(prop, canEdit, onApply = { c.applyProposal(prop) }, onDismiss = { c.dismissProposal(prop) },
                onOpenCall = prop.callId?.let { id -> { onOpenCall(id) } },
                onOpenEntry = prop.entryId?.let { id -> { c.openEntry(id) } })
        }
    }

    if (keeper.people.isNotEmpty()) {
        FlowRow(
            Modifier.fillMaxWidth().padding(bottom = 8.dp),
            horizontalArrangement = Arrangement.spacedBy(8.dp)
        ) {
            keeper.people.take(12).forEach { person ->
                val text = "${person.name} · ${person.calls}"
                val id = person.personId
                if (id != null) androidx.compose.material3.AssistChip(
                    onClick = { onOpenPerson(id) },
                    label = { Text(text, style = MaterialTheme.typography.labelLarge.byContent()) }
                ) else Text(text, style = MaterialTheme.typography.bodyMedium.byContent(),
                    color = MaterialTheme.colorScheme.onSurfaceVariant, modifier = Modifier.padding(vertical = 14.dp))
            }
        }
    }

    if (keeper.calls.isNotEmpty()) {
        val shown = if (showAllCalls) keeper.calls.take(200) else keeper.calls.take(5)
        Joined(shown) { call ->
            val heading = listOf(call.contact, call.title).filter { it.isNotBlank() }.joinToString(" · ")
            val sub = listOfNotNull(
                call.at?.take(10)?.takeIf { it.isNotBlank() },
                call.amounts.takeIf { it.isNotEmpty() }?.joinToString(" · "),
                call.summary.takeIf { it.isNotBlank() }?.let { ProjectsCore.preview(it, 110) }
            ).joinToString(" · ")
            Row(
                Modifier.fillMaxWidth().heightIn(min = 56.dp).clickable(role = Role.Button) { onOpenCall(call.id) }
                    .padding(horizontal = 16.dp, vertical = 10.dp),
                verticalAlignment = Alignment.CenterVertically
            ) {
                Box(Modifier.width(32.dp), contentAlignment = Alignment.Center) {
                    Icon(Icons.Outlined.Call, contentDescription = null, tint = MaterialTheme.colorScheme.onSurfaceVariant, modifier = Modifier.size(20.dp))
                }
                Spacer(Modifier.width(12.dp))
                ContentTitle(heading, Modifier.weight(1f), supporting = sub.ifBlank { null }, titleLines = 2, supportingLines = 2,
                    supportingColor = MaterialTheme.colorScheme.onSurfaceVariant)
            }
        }
        Row(Modifier.fillMaxWidth().padding(top = 4.dp), verticalAlignment = Alignment.CenterVertically) {
            if (keeper.calls.size > 5 && !showAllCalls) {
                ActButton(t("All ${keeper.calls.size} calls", "כל ${keeper.calls.size} השיחות")) { showAllCalls = true }
            }
            Spacer(Modifier.weight(1f))
            if (canEdit) ActButton(
                if (compiling) t("Reading…", "קורא…") else t("Read the calls again", "לקרוא שוב את השיחות"),
                enabled = !compiling
            ) { c.compileCalls() }
        }
    }
}

@Composable
private fun ProposalItemRow(
    prop: KeeperProposal,
    canEdit: Boolean,
    onApply: () -> Unit,
    onDismiss: () -> Unit,
    onOpenCall: (() -> Unit)?,
    onOpenEntry: (() -> Unit)?
) {
    Row(
        Modifier.fillMaxWidth().heightIn(min = 56.dp).padding(start = 16.dp, end = 4.dp, top = 8.dp, bottom = 8.dp),
        verticalAlignment = Alignment.CenterVertically
    ) {
        Box(Modifier.width(32.dp), contentAlignment = Alignment.Center) {
            Icon(if (prop.change == "new_option") Icons.Filled.Add else Icons.Outlined.Edit, contentDescription = null,
                tint = MaterialTheme.colorScheme.primary, modifier = Modifier.size(20.dp))
        }
        Spacer(Modifier.width(12.dp))
        ContentTitle(
            prop.title, Modifier.weight(1f),
            supporting = prop.evidence.takeIf { it.isNotBlank() }?.let { ProjectsCore.preview(it, 110) },
            titleLines = 2, supportingLines = 2, supportingColor = MaterialTheme.colorScheme.onSurfaceVariant
        )
        if (canEdit) {
            Spacer(Modifier.width(8.dp))
            ActButton(t("Apply", "החל"), act = Act.TONAL, onClick = onApply)
            val more = buildList {
                add(MenuEntry(t("Dismiss", "לא רלוונטי"), onDismiss))
                onOpenEntry?.let { add(MenuEntry(t("Open option", "פתיחת האפשרות"), it)) }
                onOpenCall?.let { add(MenuEntry(t("Open call", "פתיחת השיחה"), it)) }
            }
            OverflowMenu(more, label = t("More", "עוד"))
        }
    }
}

@Composable
private fun AsideBlock(c: ProjectsController, items: ProjectItems, budget: BudgetInfo?, loose: List<Entry>) {
    budget?.let { Spacer(Modifier.height(20.dp)); BudgetCard(it) }
    if (loose.isNotEmpty()) {
        PageSection(t("Other items", "פריטים נוספים"), loose.size.toString())
        Joined(loose) { ItemRow(it) { c.openEntry(it.id) } }
    }
    if (items.tasks.isNotEmpty()) {
        PageSection(t("Tasks", "משימות"), items.tasks.size.toString())
        Joined(items.tasks) { task ->
            Row(Modifier.fillMaxWidth().heightIn(min = 56.dp).padding(horizontal = 16.dp, vertical = 8.dp), verticalAlignment = Alignment.CenterVertically) {
                Box(Modifier.width(32.dp), contentAlignment = Alignment.Center) {
                    Icon(
                        if (task.done) Icons.Filled.CheckCircle else Icons.Outlined.Circle,
                        contentDescription = if (task.done) "Done" else "Open",
                        tint = if (task.done) decisionColor("chosen") else MaterialTheme.colorScheme.onSurfaceVariant,
                        modifier = Modifier.size(20.dp)
                    )
                }
                Spacer(Modifier.width(12.dp))
                ContentTitle(task.title, Modifier.weight(1f), titleLines = 2,
                    titleColor = if (task.done) MaterialTheme.colorScheme.onSurfaceVariant else MaterialTheme.colorScheme.onSurface)
            }
        }
    }
}

/** The budget: what is committed (tabular), of the budget, a bar and what is left, on one tonal group. */
@Composable
internal fun BudgetCard(b: BudgetInfo) {
    Boxed(Modifier.fillMaxWidth()) {
        Text(t("Committed", "סגור"), style = MaterialTheme.typography.bodyMedium, color = MaterialTheme.colorScheme.onSurfaceVariant)
        Row(verticalAlignment = Alignment.Bottom, modifier = Modifier.padding(top = 2.dp)) {
            Text(MoneyFormat.major(b.committed), style = MaterialTheme.typography.headlineMedium.copy(
                textDirection = androidx.compose.ui.text.style.TextDirection.Ltr, fontFeatureSettings = "tnum"))
            b.budget?.let {
                Text(t("of", "מתוך") + " " + MoneyFormat.major(it), style = MaterialTheme.typography.bodyMedium,
                    color = MaterialTheme.colorScheme.onSurfaceVariant, modifier = Modifier.padding(start = 6.dp, bottom = 5.dp))
            }
        }
        if (b.budget != null && b.pct != null && b.left != null) {
            Bar(b.pct, over = b.left < 0, modifier = Modifier.padding(vertical = 8.dp))
            Text(
                if (b.left >= 0) t("Left:", "נשאר:") + " " + MoneyFormat.major(b.left) else t("Over budget:", "חריגה:") + " " + MoneyFormat.major(-b.left),
                style = MaterialTheme.typography.bodyMedium,
                color = if (b.left < 0) MaterialTheme.colorScheme.error else MaterialTheme.colorScheme.onSurfaceVariant
            )
        }
    }
}

/** A loose item or a note, as a joined row: its kind's glyph, title, link host or a preview, files count. */
@Composable
internal fun ItemRow(e: Entry, onClick: () -> Unit) {
    val sub = e.url?.let { ProjectsCore.host(ProjectsCore.safeUrl(it).ifEmpty { it }) } ?: ProjectsCore.preview(e.summary ?: e.body, 90)
    Row(
        Modifier.fillMaxWidth().heightIn(min = 56.dp).clickable(role = Role.Button, onClick = onClick)
            .padding(horizontal = 16.dp, vertical = 8.dp),
        verticalAlignment = Alignment.CenterVertically
    ) {
        Box(Modifier.width(32.dp), contentAlignment = Alignment.Center) {
            Icon(
                when {
                    e.url != null -> Icons.Outlined.Link
                    e.kind == "record" -> Icons.Outlined.TableRows
                    else -> Icons.AutoMirrored.Outlined.Notes
                },
                contentDescription = null, tint = MaterialTheme.colorScheme.onSurfaceVariant, modifier = Modifier.size(20.dp)
            )
        }
        Spacer(Modifier.width(12.dp))
        ContentTitle(
            e.title.ifBlank { "Untitled" }, Modifier.weight(1f),
            supporting = sub.ifBlank { null }, titleLines = 2,
            supportingColor = MaterialTheme.colorScheme.onSurfaceVariant
        )
        if (e.files.isNotEmpty()) Row(verticalAlignment = Alignment.CenterVertically, modifier = Modifier.padding(start = 8.dp)) {
            Icon(Icons.Outlined.AttachFile, contentDescription = "Files", tint = MaterialTheme.colorScheme.onSurfaceVariant, modifier = Modifier.size(16.dp))
            Text("${e.files.size}", style = MaterialTheme.typography.bodyMedium, color = MaterialTheme.colorScheme.onSurfaceVariant)
        }
    }
}
