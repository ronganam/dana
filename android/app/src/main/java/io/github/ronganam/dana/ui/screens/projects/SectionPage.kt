package io.github.ronganam.dana.ui.screens.projects

import androidx.compose.material3.SegmentedButton
import io.github.ronganam.dana.data.money.MoneyFormat
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.BasicTextField
import androidx.compose.foundation.text.KeyboardActions
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.*
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.alpha
import androidx.compose.ui.draw.clip
import androidx.compose.ui.draw.drawBehind
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.graphics.SolidColor
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.text.input.ImeAction
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import io.github.ronganam.dana.data.projects.Column as Col
import io.github.ronganam.dana.data.projects.Entry
import io.github.ronganam.dana.data.projects.ProjectItems
import io.github.ronganam.dana.data.projects.ProjectsCore
import io.github.ronganam.dana.data.projects.Section
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.outlined.Edit
import io.github.ronganam.dana.ui.components.circuit.HeaderAction
import io.github.ronganam.dana.ui.components.circuit.PageHeader
import io.github.ronganam.dana.ui.screens.common.isolatedParts
import io.github.ronganam.dana.ui.viewmodels.ProjectsController

/**
 * A section: its summary, then its options compared (a table: option names in a
 * sticky first column, the section's columns across, sideways scroll when they
 * don't fit) or as cards, or its notes; an add box at the end.
 */
@Composable
internal fun SectionPage(c: ProjectsController, items: ProjectItems, s: Section, cover: Boolean) {
    val lang = LocalProjectLang.current
    val viewPick by c.view.collectAsState()
    val openEntry by c.entryId.collectAsState()
    val mine = remember(items, s.id) { ProjectsCore.orderOptions(items.entries.filter { it.sectionId == s.id }) }
    val canEdit = items.project.canEdit
    BoxWithConstraints(Modifier.fillMaxSize()) {
        val w = maxWidth
        val narrow = w < 600.dp
        val mode = when {
            !s.isOptions -> "list"
            viewPick != null -> viewPick!!
            // The cover shows cards; unfolded the table, also beside an open entry (it scrolls sideways).
            cover || mine.size < 2 -> "cards"
            else -> "compare"
        }
        val gutter = if (narrow) 18.dp else 24.dp
        Column(Modifier.fillMaxSize().verticalScroll(rememberScrollState()).padding(bottom = 32.dp)) {
            // One header: back to the project on the cover, the section's title, Edit section; what it is under it in words.
            PageHeader(
                s.title,
                onBack = if (cover) ({ c.openSection(null) }) else null,
                supporting = isolatedParts(
                    (if (cover) "" else items.project.title + " · ") +
                        (if (s.isOptions) "Decision" else "Notes") + " · " +
                        ProjectsCore.sectionState(s, items.entries, lang).line
                ),
                actions = if (canEdit) ({ HeaderAction(Icons.Outlined.Edit, "Edit section", onClick = { c.editSection() }) }) else null
            )
            Column(Modifier.padding(horizontal = gutter)) {
                if (s.isOptions && mine.isNotEmpty()) androidx.compose.material3.SingleChoiceSegmentedButtonRow(Modifier.padding(top = 8.dp)) {
                    listOf("cards" to "List", "compare" to "Compare").forEachIndexed { i, (key, label) ->
                        SegmentedButton(
                            selected = mode == key, onClick = { c.setView(key) },
                            shape = androidx.compose.material3.SegmentedButtonDefaults.itemShape(i, 2)
                        ) { Text(label) }
                    }
                }
                Summary(c, s, canEdit)
            }
            when {
                mine.isEmpty() -> Text(
                    if (s.isOptions) t("No options yet. Add the first one below, or ask Dana to collect them.", "אין עדיין אפשרויות. אפשר להוסיף כאן למטה, או לבקש מדנה לאסוף אותן.")
                    else t("Nothing here yet.", "עדיין ריק."),
                    style = quietText(18).byContent(), color = MaterialTheme.colorScheme.onSurfaceVariant,
                    modifier = Modifier.padding(horizontal = gutter, vertical = 16.dp)
                )
                mode == "compare" -> {
                    CompareTable(s, mine, openEntry, gutter, w) { c.openEntry(it) }
                    if (s.columns.isEmpty() && canEdit) Row(Modifier.padding(horizontal = gutter, vertical = 8.dp), verticalAlignment = Alignment.CenterVertically) {
                        Text(t("Add columns (price, phone…) to compare the options.", "כדי להשוות, הוסיפו עמודות (מחיר, טלפון…)."),
                            style = MaterialTheme.typography.bodyMedium.byContent(), color = MaterialTheme.colorScheme.onSurfaceVariant, modifier = Modifier.weight(1f))
                        ActButton(t("Edit section", "עריכה"), act = Act.TEXT) { c.editSection() }
                    }
                }
                mode == "cards" -> OptionCards(s, mine, openEntry, gutter, w) { c.openEntry(it) }
                else -> Joined(mine, Modifier.padding(horizontal = gutter)) { e -> ItemRow(e) { c.openEntry(e.id) } }
            }
            if (canEdit) AddBox(Modifier.padding(horizontal = gutter, vertical = 16.dp),
                if (s.isOptions) t("Add an option…", "אפשרות חדשה…") else t("Add a note…", "הערה חדשה…")) { c.addEntry(it) }
        }
    }
}

@Composable
private fun Summary(c: ProjectsController, s: Section, canEdit: Boolean) {
    val draft by c.summaryDraft.collectAsState()
    var open by rememberSaveable(s.id) { mutableStateOf(false) }
    Column(Modifier.padding(top = 18.dp, bottom = 18.dp)) {
        val d = draft
        when {
            d != null -> Boxed(Modifier.fillMaxWidth()) {
                SubHead(t("Summary", "סיכום"), color = MaterialTheme.colorScheme.onSurface)
                InkField(d, { c.setSummaryDraft(it) }, Modifier.fillMaxWidth().heightIn(min = 160.dp).padding(top = 8.dp),
                    placeholder = t("TL;DR, a comparison table, the recommendation…", "תקציר, טבלת השוואה, המלצה…"), singleLine = false)
                Row(Modifier.align(Alignment.End).padding(top = 10.dp), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    ActButton(t("Cancel", "ביטול"), act = Act.TEXT) { c.cancelSummary() }
                    ActButton(t("Save", "שמירה"), act = Act.FILLED) { c.saveSummary() }
                }
            }
            s.summary.isBlank() -> if (canEdit) Row(verticalAlignment = Alignment.CenterVertically) {
                Text(
                    t("No summary yet. Dana can compare the options and write one.", "אין עדיין סיכום. דנה יכולה להשוות ולכתוב אחד."),
                    style = MaterialTheme.typography.bodyMedium.byContent(), color = MaterialTheme.colorScheme.onSurfaceVariant, modifier = Modifier.weight(1f)
                )
                ActButton(t("Write one", "לכתוב אחד"), act = Act.TEXT) { c.editSummary() }
            }
            else -> {
                val long = s.summary.length > 700
                Boxed(Modifier.fillMaxWidth()) {
                    Row(verticalAlignment = Alignment.CenterVertically) {
                        SubHead(t("Summary", "סיכום"), Modifier.weight(1f), color = MaterialTheme.colorScheme.onSurface)
                        if (canEdit) ActButton(t("Edit", "עריכה"), act = Act.TEXT) { c.editSummary() }
                    }
                    Box(if (long && !open) Modifier.heightIn(max = 260.dp).clip(RoundedCornerShape(0.dp)) else Modifier) {
                        MarkdownBody(s.summary, Modifier.fillMaxWidth())
                    }
                    if (long) ActButton(if (open) t("Show less", "פחות") else t("Show all", "הצג הכול"), act = Act.TEXT) { open = !open }
                }
            }
        }
    }
}

/** A hairline text field in the app's style. */
@Composable
internal fun InkField(
    value: String,
    onChange: (String) -> Unit,
    modifier: Modifier = Modifier,
    placeholder: String = "",
    singleLine: Boolean = true,
    keyboard: KeyboardOptions = KeyboardOptions.Default,
    onDone: (() -> Unit)? = null
) {
    val shape = RoundedCornerShape(12.dp)
    val style = MaterialTheme.typography.bodyLarge.copy(color = MaterialTheme.colorScheme.onSurface).byContent()
    // A tonal field (no border); the words take their own direction.
    BasicTextField(
        value, onChange,
        modifier = modifier.clip(shape)
            .background(MaterialTheme.colorScheme.surfaceContainerHigh).padding(horizontal = 12.dp, vertical = 10.dp),
        textStyle = style,
        singleLine = singleLine,
        cursorBrush = SolidColor(MaterialTheme.colorScheme.primary),
        keyboardOptions = if (onDone != null) keyboard.copy(imeAction = ImeAction.Done) else keyboard,
        keyboardActions = KeyboardActions(onDone = { onDone?.invoke() }),
        decorationBox = { inner ->
            Box {
                if (value.isEmpty()) Text(placeholder, style = style, color = MaterialTheme.colorScheme.onSurfaceVariant.copy(alpha = 0.6f))
                // The field fills its box, so typed Hebrew starts at the right.
                androidx.compose.foundation.layout.Box(Modifier.fillMaxWidth(), propagateMinConstraints = true) { inner() }
            }
        }
    )
}

@Composable
private fun AddBox(modifier: Modifier, placeholder: String, onAdd: (String) -> Unit) {
    var text by rememberSaveable { mutableStateOf("") }
    val add = { if (text.isNotBlank()) { onAdd(text); text = "" } }
    Row(modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically) {
        InkField(text, { text = it.take(120) }, Modifier.weight(1f).heightIn(min = 48.dp), placeholder = placeholder, onDone = add)
        ActButton(t("Add", "הוספה"), act = if (text.isBlank()) Act.TEXT else Act.FILLED,
            modifier = Modifier.padding(start = 8.dp).heightIn(min = 48.dp)) { add() }
    }
}

// ── Compare table ──

private val ROW_H = 64.dp
private val HEAD_H = 44.dp

private fun colWidth(col: Col): Dp = when (col.type) {
    "money", "number" -> 120.dp
    "checkbox" -> 96.dp
    "rating" -> 112.dp
    "date" -> 112.dp
    "phone", "url", "select" -> 140.dp
    else -> 170.dp
}

/** One compared column: a section column, or the Files / Notes columns at the end. */
private sealed class Cmp(val width: Dp) {
    class Value(val col: Col) : Cmp(colWidth(col))
    object Files : Cmp(84.dp)
    object Notes : Cmp(220.dp)
}

@Composable
private fun CompareTable(s: Section, options: List<Entry>, openId: String?, gutter: Dp, width: Dp, onOpen: (String) -> Unit) {
    val lang = LocalProjectLang.current
    val best = remember(s, options) { ProjectsCore.bestIds(s, options) }
    val cols = s.columns.map { Cmp.Value(it) } + Cmp.Files + Cmp.Notes
    val nameW = if (width < 600.dp) 150.dp else 200.dp
    val natural = cols.fold(0.dp) { a, c -> a + c.width }
    val room = width - gutter * 2 - nameW
    // When everything fits, the columns share the width; otherwise they keep their size and scroll.
    val stretch = if (natural < room) room / natural else 1f
    val line = MaterialTheme.colorScheme.outlineVariant
    val accent = MaterialTheme.colorScheme.primary
    val chosenTint = decisionColor("chosen").copy(alpha = 0.08f)
    val canvas = MaterialTheme.colorScheme.background
    val ruled = Modifier.drawBehind {
        val w = 1.dp.toPx()
        drawLine(line, Offset(0f, size.height - w / 2), Offset(size.width, size.height - w / 2), w)
    }
    @Composable
    fun rowBg(e: Entry): Modifier = Modifier
        .then(if (e.decision == "chosen") Modifier.background(chosenTint) else Modifier)
        .then(if (e.id == openId) Modifier.background(accent.copy(alpha = 0.08f)) else Modifier)

    Row(Modifier.fillMaxWidth().padding(horizontal = gutter)) {
        // Sticky names
        Column(Modifier.width(nameW).background(canvas)) {
            Box(Modifier.height(HEAD_H).fillMaxWidth().then(ruled), contentAlignment = Alignment.BottomStart) {
                SubHead(lang.t("Option", "אפשרות"), Modifier.padding(bottom = 8.dp))
            }
            options.forEach { e ->
                Column(
                    Modifier.height(ROW_H).fillMaxWidth().then(rowBg(e)).then(ruled)
                        .drawBehind { if (e.decision == "chosen" || e.id == openId) drawLine(accent, Offset(1.5.dp.toPx(), 0f), Offset(1.5.dp.toPx(), size.height), 3.dp.toPx()) }
                        .clickable(role = Role.Button) { onOpen(e.id) }
                        .alpha(if (e.decision == "rejected") 0.45f else 1f)
                        .padding(start = 10.dp, end = 8.dp),
                    verticalArrangement = Arrangement.Center
                ) {
                    Text(e.title, style = MaterialTheme.typography.bodyLarge.copy(fontSize = 15.sp).byContent(), maxLines = 1, overflow = TextOverflow.Ellipsis)
                    DecisionPill(e.decision, Modifier.padding(top = 3.dp))
                }
            }
        }
        Box(Modifier.weight(1f).horizontalScroll(rememberScrollState())) {
            Column {
                Row(Modifier.height(HEAD_H).then(ruled)) {
                    cols.forEach { c ->
                        Row(Modifier.width(c.width * stretch).fillMaxHeight().padding(horizontal = 10.dp, vertical = 8.dp),
                            verticalAlignment = Alignment.Bottom) {
                            val label = when (c) {
                                is Cmp.Value -> c.col.name
                                Cmp.Files -> lang.t("Files", "קבצים")
                                Cmp.Notes -> lang.t("Notes", "הערות")
                            }
                            Kicker(label + if (c is Cmp.Value && c.col.role == "price") " ${MoneyFormat.symbol}" else "")
                        }
                    }
                }
                options.forEach { e ->
                    Row(
                        Modifier.height(ROW_H).then(rowBg(e)).then(ruled).clickable { onOpen(e.id) }
                            .alpha(if (e.decision == "rejected") 0.45f else 1f)
                    ) {
                        cols.forEach { c ->
                            Column(Modifier.width(c.width * stretch).fillMaxHeight().padding(horizontal = 10.dp), verticalArrangement = Arrangement.Center) {
                                when (c) {
                                    is Cmp.Value -> {
                                        val isBest = best[c.col.key]?.contains(e.id) == true
                                        ValueText(ProjectsCore.shown(c.col, ProjectsCore.valueOf(e, c.col), lang), best = isBest, maxLines = 2)
                                        if (isBest) Text(
                                            (if (ProjectsCore.bestWay(c.col) == "low") lang.t("Lowest", "הכי זול") else lang.t("Best", "הכי טוב")),
                                            style = MaterialTheme.typography.labelSmall, color = accent
                                        )
                                    }
                                    Cmp.Files -> Text(
                                        if (e.files.isEmpty()) "—" else ProjectsCore.plural(e.files.size, "file"),
                                        style = MaterialTheme.typography.bodyMedium, color = MaterialTheme.colorScheme.onSurfaceVariant
                                    )
                                    Cmp.Notes -> Text(
                                        ProjectsCore.preview(e.body, 110).ifEmpty { "—" },
                                        style = MaterialTheme.typography.bodyMedium.byContent(), color = MaterialTheme.colorScheme.onSurfaceVariant,
                                        maxLines = 2, overflow = TextOverflow.Ellipsis
                                    )
                                }
                            }
                        }
                    }
                }
            }
        }
    }
}

// ── Options as a list ──

/**
 * The options as joined rows of a tonal group: the title in its own direction,
 * the decision in words at the end, then up to three of its values (best ones
 * in the accent). The chosen option sits on the accent's tint; a rejected one
 * is dimmed.
 */
@Composable
private fun OptionCards(s: Section, options: List<Entry>, openId: String?, gutter: Dp, width: Dp, onOpen: (String) -> Unit) {
    val lang = LocalProjectLang.current
    val best = remember(s, options) { ProjectsCore.bestIds(s, options) }
    val chosen = io.github.ronganam.dana.ui.theme.hues.tint(MaterialTheme.colorScheme.primary)
    Joined(
        options,
        Modifier.padding(horizontal = gutter).widthIn(max = maxOf(width - gutter * 2, 0.dp).coerceAtMost(760.dp)),
        tint = { e -> if (e.decision == "chosen" || e.id == openId) chosen else null }
    ) { e ->
        Column(
            Modifier.fillMaxWidth().heightIn(min = 56.dp).clickable(role = Role.Button) { onOpen(e.id) }
                .alpha(if (e.decision == "rejected") 0.55f else 1f)
                .padding(horizontal = 16.dp, vertical = 12.dp)
        ) {
            Row(verticalAlignment = Alignment.CenterVertically) {
                io.github.ronganam.dana.ui.components.ContentTitle(e.title, Modifier.weight(1f), titleLines = 2)
                DecisionPill(e.decision, Modifier.padding(start = 8.dp))
            }
            // The values it has (key values first, as the columns are ordered); empty ones stay in the entry.
            val shownCols = s.columns.filter { !ProjectsCore.isEmpty(ProjectsCore.valueOf(e, it)) }.take(3)
            if (shownCols.isNotEmpty()) Column(Modifier.padding(top = 6.dp), verticalArrangement = Arrangement.spacedBy(2.dp)) {
                shownCols.forEach { col ->
                    val isBest = best[col.key]?.contains(e.id) == true
                    Row(verticalAlignment = Alignment.CenterVertically) {
                        Kicker(col.name, Modifier.weight(0.42f).padding(end = 8.dp))
                        Row(Modifier.weight(0.58f), verticalAlignment = Alignment.CenterVertically) {
                            ValueText(ProjectsCore.shown(col, ProjectsCore.valueOf(e, col), lang), best = isBest, maxLines = 1,
                                modifier = Modifier.weight(1f, fill = false))
                            if (isBest) Text(
                                " · " + (if (ProjectsCore.bestWay(col) == "low") lang.t("lowest", "הכי זול") else lang.t("best", "הכי טוב")),
                                style = MaterialTheme.typography.bodyMedium, color = MaterialTheme.colorScheme.primary, maxLines = 1
                            )
                        }
                    }
                }
            } else if (e.body.isNotBlank()) Text(ProjectsCore.preview(e.body), style = MaterialTheme.typography.bodyMedium.byContent(),
                color = MaterialTheme.colorScheme.onSurfaceVariant, maxLines = 2, modifier = Modifier.padding(top = 4.dp))
            if (e.files.isNotEmpty()) Kicker(
                if (lang == io.github.ronganam.dana.data.projects.Lang.HE) ProjectsCore.heCount(e.files.size, "קובץ אחד", "קבצים") else ProjectsCore.plural(e.files.size, "file"),
                Modifier.padding(top = 4.dp)
            )
        }
    }
}
