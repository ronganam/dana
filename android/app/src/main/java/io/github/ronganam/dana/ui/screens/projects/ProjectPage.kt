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
import androidx.compose.material.icons.outlined.Edit
import androidx.compose.material.icons.outlined.Link
import androidx.compose.material.icons.outlined.TableRows
import androidx.compose.material3.Icon
import io.github.ronganam.dana.ui.components.ContentTitle
import io.github.ronganam.dana.ui.components.circuit.HeaderAction
import io.github.ronganam.dana.ui.components.circuit.PageHeader
import io.github.ronganam.dana.ui.screens.common.isolatedParts
import io.github.ronganam.dana.ui.components.ActionPill
import io.github.ronganam.dana.ui.components.InkButton
import io.github.ronganam.dana.ui.components.MenuEntry
import io.github.ronganam.dana.ui.components.MetaLabel
import io.github.ronganam.dana.ui.components.OverflowMenu
import io.github.ronganam.dana.ui.components.Rule
import io.github.ronganam.dana.ui.viewmodels.ProjectsController
import java.time.LocalDate

/**
 * A project: its hero (date, decisions made), the budget, the decision and
 * notes section cards, other items and tasks. From ~720dp two columns: the
 * sections on the left, budget / other items / tasks on the right.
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
            if (p.canEdit) Row(Modifier.padding(top = 14.dp), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                InkButton("Add a decision") { c.newSection("options") }
                InkButton("Add notes") { c.newSection("notes") }
            }
            Spacer(Modifier.height(20.dp))
            if (two) Row(horizontalArrangement = Arrangement.spacedBy(28.dp)) {
                Column(Modifier.weight(1f)) {
                    SectionsBlock(c, items, decisions, notes, decidedText, columns = if (w >= 1000.dp) 3 else 2)
                    keeper?.takeIf { !it.isEmpty }?.let { FromCallsBlock(c, items, it, compiling, onOpenCall, onOpenPerson) }
                }
                Column(Modifier.width(300.dp)) { AsideBlock(c, items, budget, loose) }
            } else {
                budget?.let { BudgetCard(it); Spacer(Modifier.height(20.dp)) }
                SectionsBlock(c, items, decisions, notes, decidedText, columns = if (w >= 500.dp) 2 else 1)
                keeper?.takeIf { !it.isEmpty }?.let { FromCallsBlock(c, items, it, compiling, onOpenCall, onOpenPerson) }
                AsideBlock(c, items, null, loose)
            }
            }
        }
    }
}

@Composable
private fun Heading(title: String, meta: String?) {
    Row(Modifier.fillMaxWidth().padding(top = 8.dp, bottom = 10.dp), verticalAlignment = Alignment.Bottom) {
        Text(title, style = MaterialTheme.typography.headlineSmall, modifier = Modifier.weight(1f))
        meta?.let { Kicker(it) }
    }
}

@Composable
private fun SectionsBlock(c: ProjectsController, items: ProjectItems, decisions: List<Section>, notes: List<Section>, decidedText: String, columns: Int) {
    val canEdit = items.project.canEdit
    Heading(t("Decisions", "החלטות"), if (decisions.isNotEmpty()) decidedText else null)
    if (decisions.isEmpty()) Text(
        if (canEdit) t("No decisions yet. Add one, or ask Dana to collect the options.", "אין עדיין החלטות. אפשר להוסיף, או לבקש מדנה לאסוף אפשרויות.")
        else t("No decisions.", "אין החלטות."),
        style = MaterialTheme.typography.bodyMedium.byContent(), color = MaterialTheme.colorScheme.onSurfaceVariant,
        modifier = Modifier.padding(bottom = 12.dp)
    )
    CardGrid(decisions, columns) { SectionCard(c, it, items) }
    if (notes.isNotEmpty()) {
        Spacer(Modifier.height(12.dp))
        Heading(t("Notes", "הערות"), null)
        CardGrid(notes, columns) { SectionCard(c, it, items) }
    }
    Spacer(Modifier.height(12.dp))
}

@Composable
private fun <T> CardGrid(list: List<T>, columns: Int, card: @Composable (T) -> Unit) {
    list.chunked(columns).forEach { row ->
        Row(Modifier.fillMaxWidth().padding(bottom = 12.dp).height(IntrinsicSize.Min), horizontalArrangement = Arrangement.spacedBy(12.dp)) {
            row.forEach { Box(Modifier.weight(1f).fillMaxHeight()) { card(it) } }
            repeat(columns - row.size) { Spacer(Modifier.weight(1f)) }
        }
    }
}

@Composable
private fun SectionCard(c: ProjectsController, s: Section, items: ProjectItems) {
    val lang = LocalProjectLang.current
    val st = ProjectsCore.sectionState(s, items.entries, lang)
    val mine = ProjectsCore.orderOptions(items.entries.filter { it.sectionId == s.id })
    val files = mine.sumOf { it.files.size }
    val price = ProjectsCore.priceRange(st)
    Boxed(Modifier.fillMaxSize(), accent = st.decided, onClick = { c.openSection(s.id) }) {
        Row(verticalAlignment = Alignment.CenterVertically) {
            SectionGlyph(s.icon, s.isOptions, modifier = Modifier.padding(end = 8.dp))
            Text(s.title, style = MaterialTheme.typography.titleMedium.byContent(), maxLines = 2, overflow = TextOverflow.Ellipsis,
                modifier = Modifier.weight(1f))
            if (st.decided) Text("✓", color = decisionColor("chosen"), style = MaterialTheme.typography.titleMedium)
        }
        Text(st.line, style = MaterialTheme.typography.bodyMedium.byContent(), color = MaterialTheme.colorScheme.onSurfaceVariant,
            maxLines = 2, overflow = TextOverflow.Ellipsis, modifier = Modifier.padding(top = 4.dp))
        if (s.isOptions && mine.isNotEmpty()) {
            Column(Modifier.padding(top = 8.dp), verticalArrangement = Arrangement.spacedBy(2.dp)) {
                mine.take(4).forEach { e ->
                    Text(
                        (if (e.decision == "chosen") "✓ " else "· ") + e.title,
                        style = MaterialTheme.typography.bodySmall.byContent(),
                        color = decisionColor(e.decision).copy(alpha = if (e.decision == "rejected") 0.5f else 1f),
                        maxLines = 1, overflow = TextOverflow.Ellipsis
                    )
                }
                if (mine.size > 4) Text("+${mine.size - 4}", style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
            }
        } else if (mine.isNotEmpty()) {
            Text(mine.take(3).joinToString(" · ") { it.title }, style = MaterialTheme.typography.bodySmall.byContent(),
                color = MaterialTheme.colorScheme.onSurfaceVariant, maxLines = 2, overflow = TextOverflow.Ellipsis, modifier = Modifier.padding(top = 8.dp))
        }
        Spacer(Modifier.weight(1f))
        val meta = listOfNotNull(
            price.ifEmpty { null },
            if (files > 0) ProjectsCore.plural(files, "file") else null,
            if (s.summary.isNotBlank()) t("Summary", "סיכום") else null
        )
        if (meta.isNotEmpty()) Kicker(meta.joinToString(" · "), Modifier.padding(top = 10.dp))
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

    Row(Modifier.fillMaxWidth().padding(top = 12.dp, bottom = 10.dp), verticalAlignment = Alignment.CenterVertically) {
        Text(t("From calls", "משיחות"), style = MaterialTheme.typography.headlineSmall, modifier = Modifier.weight(1f))
        if (keeper.calls.isNotEmpty()) Kicker(keeper.calls.size.toString(), Modifier.padding(end = 10.dp))
        if (canEdit && keeper.calls.isNotEmpty()) {
            InkButton(
                if (compiling) t("Reading…", "קורא…") else t("Read the calls again", "לקרוא שוב את השיחות"),
                enabled = !compiling
            ) { c.compileCalls() }
        }
    }

    val kb = keeper.budget
    if (kb != null && (keeper.payments.isNotEmpty() || kb.paid > 0.0)) {
        val parts = buildList {
            add("${t("Paid", "שולם")} ${MoneyFormat.major(kb.paid)}")
            kb.budget?.let { add("${t("of", "מתוך")} ${MoneyFormat.major(it)}") }
            kb.remaining?.let { add("${t("remaining", "נשאר")} ${MoneyFormat.major(it)}") }
            if (kb.leftToPay > 0.0) add("${t("left to pay on chosen", "נותר לשלם על מה שנבחר")} ${MoneyFormat.major(kb.leftToPay)}")
        }.joinToString(" · ")
        Boxed(Modifier.fillMaxWidth().padding(bottom = 12.dp)) {
            Text(parts, style = MaterialTheme.typography.bodyMedium.copy(fontWeight = FontWeight.Medium))
        }
    }

    if (keeper.proposals.isNotEmpty()) {
        Rule()
        keeper.proposals.forEach { prop ->
            ProposalItemRow(prop, canEdit, onApply = { c.applyProposal(prop) }, onDismiss = { c.dismissProposal(prop) },
                onOpenCall = prop.callId?.let { id -> { onOpenCall(id) } },
                onOpenEntry = prop.entryId?.let { id -> { c.openEntry(id) } })
        }
        Spacer(Modifier.height(10.dp))
    }

    if (keeper.people.isNotEmpty()) {
        FlowRow(
            Modifier.fillMaxWidth().padding(bottom = 10.dp),
            horizontalArrangement = Arrangement.spacedBy(10.dp),
            verticalArrangement = Arrangement.spacedBy(4.dp)
        ) {
            keeper.people.take(12).forEach { person ->
                val text = "${person.name} (${person.calls})"
                Text(
                    text,
                    style = MaterialTheme.typography.bodySmall.byContent(),
                    color = if (person.personId != null) MaterialTheme.colorScheme.primary else MaterialTheme.colorScheme.onSurfaceVariant,
                    modifier = if (person.personId != null) Modifier.clickable { onOpenPerson(person.personId) } else Modifier
                )
            }
        }
    }

    if (keeper.calls.isNotEmpty()) {
        Rule()
        val shown = if (showAllCalls) keeper.calls.take(200) else keeper.calls.take(5)
        shown.forEach { call ->
            val heading = listOf(call.contact, call.title).filter { it.isNotBlank() }.joinToString(" · ")
            val sub = listOfNotNull(
                call.at?.take(10)?.takeIf { it.isNotBlank() },
                call.amounts.takeIf { it.isNotEmpty() }?.joinToString(" · ")
            ).joinToString(" · ")
            Row(
                Modifier.fillMaxWidth().clickable(role = Role.Button) { onOpenCall(call.id) }.padding(vertical = 10.dp),
                verticalAlignment = Alignment.Top
            ) {
                Text("📞", modifier = Modifier.width(26.dp))
                Column(Modifier.weight(1f)) {
                    Text(heading, style = MaterialTheme.typography.bodyLarge.byContent(), maxLines = 2, overflow = TextOverflow.Ellipsis)
                    if (sub.isNotBlank()) Text(sub, style = MaterialTheme.typography.bodySmall.byContent(),
                        color = MaterialTheme.colorScheme.onSurfaceVariant, maxLines = 2, overflow = TextOverflow.Ellipsis)
                    if (call.summary.isNotBlank()) Text(
                        ProjectsCore.preview(call.summary, 110),
                        style = MaterialTheme.typography.bodySmall.byContent(),
                        color = MaterialTheme.colorScheme.onSurfaceVariant,
                        maxLines = 2, overflow = TextOverflow.Ellipsis, modifier = Modifier.padding(top = 2.dp)
                    )
                }
            }
            Rule()
        }
        if (keeper.calls.size > 5 && !showAllCalls) {
            InkButton(
                t("All ${keeper.calls.size} calls", "כל ${keeper.calls.size} השיחות"),
                modifier = Modifier.padding(top = 10.dp)
            ) { showAllCalls = true }
        }
    }
    Spacer(Modifier.height(16.dp))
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
        Modifier.fillMaxWidth().padding(vertical = 10.dp),
        verticalAlignment = Alignment.CenterVertically
    ) {
        Text(if (prop.change == "new_option") "+" else "✎", color = MaterialTheme.colorScheme.primary, modifier = Modifier.width(24.dp))
        Column(Modifier.weight(1f)) {
            Text(prop.title, style = MaterialTheme.typography.bodyLarge.byContent(), maxLines = 2, overflow = TextOverflow.Ellipsis)
            if (prop.evidence.isNotBlank()) Text(
                ProjectsCore.preview(prop.evidence, 110),
                style = MaterialTheme.typography.bodySmall.byContent(),
                color = MaterialTheme.colorScheme.onSurfaceVariant,
                maxLines = 2, overflow = TextOverflow.Ellipsis
            )
        }
        if (canEdit) {
            Spacer(Modifier.width(8.dp))
            ActionPill(t("Apply", "החל"), onClick = onApply)
            val more = buildList {
                add(MenuEntry(t("Dismiss", "לא רלוונטי"), onDismiss))
                onOpenEntry?.let { add(MenuEntry(t("Open option", "פתיחת האפשרות"), it)) }
                onOpenCall?.let { add(MenuEntry(t("Open call", "פתיחת השיחה"), it)) }
            }
            OverflowMenu(more, label = t("More", "עוד"))
        }
    }
    Rule()
}

@Composable
private fun AsideBlock(c: ProjectsController, items: ProjectItems, budget: BudgetInfo?, loose: List<Entry>) {
    budget?.let { BudgetCard(it); Spacer(Modifier.height(20.dp)) }
    if (loose.isNotEmpty()) {
        Heading(t("Other items", "פריטים נוספים"), loose.size.toString())
        Rule()
        loose.forEach { ItemRow(it) { c.openEntry(it.id) } }
        Spacer(Modifier.height(16.dp))
    }
    if (items.tasks.isNotEmpty()) {
        Heading(t("Tasks", "משימות"), items.tasks.size.toString())
        Rule()
        items.tasks.forEach { task ->
            Row(Modifier.fillMaxWidth().padding(vertical = 10.dp), verticalAlignment = Alignment.CenterVertically) {
                Text(if (task.done) "✓" else "○", color = if (task.done) decisionColor("chosen") else MaterialTheme.colorScheme.onSurfaceVariant,
                    modifier = Modifier.width(24.dp))
                Text(task.title, style = MaterialTheme.typography.bodyMedium.byContent(),
                    color = if (task.done) MaterialTheme.colorScheme.onSurfaceVariant else MaterialTheme.colorScheme.onSurface)
            }
            Rule()
        }
    }
}

@Composable
internal fun BudgetCard(b: BudgetInfo) {
    Boxed(Modifier.fillMaxWidth()) {
        MetaLabel(t("Committed", "סגור"))
        Row(verticalAlignment = Alignment.Bottom, modifier = Modifier.padding(top = 2.dp)) {
            Text(MoneyFormat.major(b.committed), style = MaterialTheme.typography.headlineMedium.copy(textDirection = androidx.compose.ui.text.style.TextDirection.Ltr))
            b.budget?.let {
                Text(" " + t("of", "מתוך") + " " + MoneyFormat.major(it), style = MaterialTheme.typography.bodyMedium,
                    color = MaterialTheme.colorScheme.onSurfaceVariant, modifier = Modifier.padding(start = 6.dp, bottom = 5.dp))
            }
        }
        if (b.budget != null && b.pct != null && b.left != null) {
            Bar(b.pct, over = b.left < 0, modifier = Modifier.padding(vertical = 8.dp))
            Text(
                if (b.left >= 0) t("Left:", "נשאר:") + " " + MoneyFormat.major(b.left) else t("Over budget:", "חריגה:") + " " + MoneyFormat.major(-b.left),
                style = MaterialTheme.typography.bodySmall,
                color = if (b.left < 0) MaterialTheme.colorScheme.error else MaterialTheme.colorScheme.onSurfaceVariant
            )
        }
    }
}

/** A loose item or a note: icon glyph, title, link host or a preview, files count. */
@Composable
internal fun ItemRow(e: Entry, onClick: () -> Unit) {
    val sub = e.url?.let { ProjectsCore.host(ProjectsCore.safeUrl(it).ifEmpty { it }) } ?: ProjectsCore.preview(e.summary ?: e.body, 90)
    Row(
        Modifier.fillMaxWidth().clickable(role = Role.Button, onClick = onClick).padding(vertical = 10.dp),
        verticalAlignment = Alignment.CenterVertically
    ) {
        Icon(
            when {
                e.url != null -> Icons.Outlined.Link
                e.kind == "record" -> Icons.Outlined.TableRows
                else -> Icons.AutoMirrored.Outlined.Notes
            },
            contentDescription = null, tint = MaterialTheme.colorScheme.onSurfaceVariant,
            modifier = Modifier.padding(end = 8.dp).size(18.dp)
        )
        ContentTitle(
            e.title.ifBlank { "Untitled" }, Modifier.weight(1f),
            supporting = sub.ifBlank { null },
            titleStyle = MaterialTheme.typography.bodyLarge, titleLines = 2,
            supportingColor = MaterialTheme.colorScheme.onSurfaceVariant
        )
        if (e.files.isNotEmpty()) Row(verticalAlignment = Alignment.CenterVertically, modifier = Modifier.padding(start = 8.dp)) {
            Icon(Icons.Outlined.AttachFile, contentDescription = "Files", tint = MaterialTheme.colorScheme.onSurfaceVariant, modifier = Modifier.size(16.dp))
            MetaLabel("${e.files.size}")
        }
    }
    Rule()
}
