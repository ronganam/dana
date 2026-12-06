package io.github.ronganam.dana.ui.screens.money

import io.github.ronganam.dana.data.money.MoneyFormat
import androidx.activity.compose.BackHandler
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.ImeAction
import androidx.compose.ui.text.style.TextDirection
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import io.github.ronganam.dana.data.money.MoneyChoice
import io.github.ronganam.dana.data.money.MoneyLedger
import io.github.ronganam.dana.data.money.Txn
import androidx.compose.foundation.clickable
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.filled.KeyboardArrowRight
import androidx.compose.material.icons.filled.ArrowDropDown
import androidx.compose.material.icons.filled.Check
import androidx.compose.material3.Button
import androidx.compose.material3.DropdownMenu
import androidx.compose.material3.DropdownMenuItem
import androidx.compose.material3.FilledTonalButton
import androidx.compose.material3.Icon
import androidx.compose.material3.RadioButton
import androidx.compose.material3.TextButton
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.semantics.selected
import androidx.compose.ui.semantics.semantics
import io.github.ronganam.dana.ui.theme.circuitColors
import io.github.ronganam.dana.ui.viewmodels.MoneyController
import io.github.ronganam.dana.ui.viewmodels.MoneyView
import io.github.ronganam.dana.ui.viewmodels.ThreadContext
import io.github.ronganam.dana.ui.viewmodels.TxnFilter
import java.time.LocalDate

/**
 * A transaction in full (web: the detail pane / sheet): amount, merchant,
 * dates, account, badges and why it shows so, the category (a picker: always
 * for this merchant or only this one), Counts as, One-off and Yearly, the
 * facts, the note (saved on Done) and Ask Dana. Every change is a PATCH with
 * an Undo snackbar.
 */
@Composable
internal fun TxnDetailPane(money: MoneyController, id: String, onClose: () -> Unit, modifier: Modifier = Modifier) {
    val ledger = money.ledger
    val revision by money.revision.collectAsState()
    val state by ledger.detail.collectAsState()
    val picker by ledger.picker.collectAsState()
    LaunchedEffect(id, revision) { ledger.loadDetail(id) }
    val s = state?.takeIf { it.id == id }
    val t = s?.txn
    Column(modifier.fillMaxSize()) {
        PaneTop(if (picker == id) "Category" else "Transaction", onClose = { if (picker == id) ledger.openPicker(null) else onClose() })
        when {
            t == null -> Muted(s?.error ?: "Loading…", Modifier.padding(16.dp))
            picker == id -> CategoryPicker(money, t)
            else -> TxnBody(money, t, s.full, s.error)
        }
    }
}

@Composable
private fun TxnBody(money: MoneyController, t: Txn, full: Boolean, error: String?) {
    val ledger = money.ledger
    val sources by money.sources.collectAsState()
    val accounts = remember(sources) { accountRefs(sources) }
    val account = accounts[t.accountId]
    val company = account?.company?.takeIf { t.accountKind == "card" }
    val tone = MoneyLedger.amountTone(t)
    val time = MoneyLedger.timeOf(t.occurredAt)
    val explain = MoneyLedger.statusExplain(t, company)
    val flow = MoneyLedger.flowChip(t)
    val today = LocalDate.now()
    val acct = account?.name ?: t.accountLabel

    // A calm form: who and how much on top, then tonal groups of rows (Category, Counts as, the facts, the note).
    Column(Modifier.fillMaxSize().verticalScroll(rememberScrollState()).padding(horizontal = 16.dp).padding(bottom = 28.dp)) {
        Column(Modifier.padding(start = 4.dp, end = 4.dp, top = 4.dp, bottom = 8.dp)) {
            Text(
                t.title,
                style = MaterialTheme.typography.titleLarge.copy(fontWeight = FontWeight.Medium, textDirection = TextDirection.Content),
                modifier = Modifier.fillMaxWidth()
            )
            Text(
                MoneyLedger.amountText(t),
                style = MaterialTheme.typography.displaySmall.merge(MoneyNumbers).copy(fontWeight = FontWeight.SemiBold),
                color = toneColor(tone),
                modifier = Modifier.padding(top = 4.dp)
            )
            Text(
                listOf(MoneyLedger.longDate(t.purchaseDate), time, acct).filter { it.isNotEmpty() }.joinToString(" · "),
                style = MaterialTheme.typography.bodyMedium.copy(textDirection = TextDirection.Content),
                color = MaterialTheme.colorScheme.onSurfaceVariant,
                modifier = Modifier.padding(top = 2.dp)
            )
            val states = MoneyLedger.badges(t, company)
            if (states.isNotEmpty()) Text(
                states.joinToString(" · ") { it.text },
                style = MaterialTheme.typography.bodyMedium.copy(fontWeight = FontWeight.Medium),
                color = badgeColor(states.first().type),
                modifier = Modifier.padding(top = 6.dp)
            )
            if (explain.isNotEmpty()) Muted(explain, Modifier.padding(top = 6.dp))
        }
        if (full) ExplanationAndFlag(money, t)

        Kicker("How Dana counts it")
        DashGroup {
            if (flow != null) {
                FormRow("Category", flow)
            } else {
                val src = MoneyLedger.categorySourceLabel(t.categorySource)
                FormRow(
                    "Category",
                    if (t.category != null) t.categoryLabel else "Pick a category",
                    supporting = src.ifEmpty { null },
                    valueColor = if (t.category == null) MaterialTheme.colorScheme.primary else MaterialTheme.colorScheme.onSurface,
                    onClick = { ledger.openPicker(t.id) }
                )
            }
            if (full) Counts(money, t)
        }

        Kicker("Details")
        DashGroup { Facts(money, t, full, company, today) }

        Kicker("Note")
        NoteField(money, t)

        FilledTonalButton(onClick = { money.ask(ThreadContext("transaction", t.id, t.title)) }, modifier = Modifier.padding(top = 24.dp).heightIn(min = 48.dp)) {
            Text("Ask Dana about this")
        }
        error?.let { Muted(it, Modifier.padding(top = 10.dp)) }
    }
}

/**
 * A row of the form: its name, the current value at the end (and a line
 * under the name). A tap opens [onClick] (a picker); with [options] it opens
 * a menu of them instead, the current one checked.
 */
@Composable
private fun FormRow(
    label: String,
    value: String,
    supporting: String? = null,
    valueColor: androidx.compose.ui.graphics.Color = MaterialTheme.colorScheme.onSurface,
    options: List<Pair<String, String>>? = null,
    current: String? = null,
    onPick: (String) -> Unit = {},
    onClick: (() -> Unit)? = null
) {
    var open by remember { mutableStateOf(false) }
    val tap: (() -> Unit)? = when {
        options != null -> ({ open = true })
        else -> onClick
    }
    Box {
        Row(
            Modifier
                .fillMaxWidth()
                .then(if (tap != null) Modifier.clickable(role = Role.Button, onClickLabel = "Change $label", onClick = tap) else Modifier)
                .heightIn(min = 56.dp)
                .padding(vertical = 10.dp),
            verticalAlignment = Alignment.CenterVertically
        ) {
            Column(Modifier.weight(1f).padding(end = 12.dp)) {
                Text(label, style = MaterialTheme.typography.titleMedium)
                supporting?.let { Text(it, style = MaterialTheme.typography.bodyMedium, color = MaterialTheme.colorScheme.onSurfaceVariant, modifier = Modifier.padding(top = 2.dp)) }
            }
            Text(
                value,
                style = MaterialTheme.typography.bodyLarge.copy(textDirection = TextDirection.Content),
                color = valueColor,
                maxLines = 1,
                overflow = TextOverflow.Ellipsis,
                modifier = Modifier.weight(1f, fill = false)
            )
            if (tap != null) Icon(
                if (options != null) Icons.Filled.ArrowDropDown else Icons.AutoMirrored.Filled.KeyboardArrowRight,
                contentDescription = null, tint = MaterialTheme.colorScheme.onSurfaceVariant, modifier = Modifier.padding(start = 4.dp)
            )
        }
        if (options != null) DropdownMenu(
            expanded = open,
            onDismissRequest = { open = false },
            shape = RoundedCornerShape(16.dp),
            containerColor = MaterialTheme.colorScheme.surfaceContainerHigh
        ) {
            options.forEach { (v, l) ->
                DropdownMenuItem(
                    text = { Text(l) },
                    onClick = { open = false; if (v != current) onPick(v) },
                    trailingIcon = if (v == current) ({ Icon(Icons.Filled.Check, contentDescription = "Current", tint = MaterialTheme.colorScheme.primary) }) else null,
                    modifier = Modifier.semantics { selected = v == current }
                )
            }
        }
    }
    Rule()
}

/** Where a charge may come from (calls, notifications, project entries), why it stands out, and the user's choice. */
@Composable
private fun ExplanationAndFlag(money: MoneyController, t: Txn) {
    val x = t.extras ?: return
    val ex = x.explanation
    val flag = x.flag
    val choice = x.choice
    if (ex != null) {
        Kicker("Where it may come from")
        DashGroup {
            Text(
                ex.text,
                style = MaterialTheme.typography.bodyLarge.copy(textDirection = TextDirection.Content),
                color = MaterialTheme.colorScheme.onSurface,
                modifier = Modifier.padding(vertical = 14.dp)
            )
            if (ex.matches.isNotEmpty()) Rule()
            ex.matches.forEach { m ->
                val refType = m.refType
                val refId = m.refId
                Row(Modifier.fillMaxWidth().heightIn(min = 56.dp).padding(vertical = 8.dp), verticalAlignment = Alignment.CenterVertically) {
                    io.github.ronganam.dana.ui.components.ContentTitle(
                        m.line(), Modifier.weight(1f),
                        supporting = m.detail.ifBlank { null },
                        titleStyle = MaterialTheme.typography.titleSmall,
                        titleLines = 2, supportingLines = 3,
                        supportingColor = MaterialTheme.colorScheme.onSurfaceVariant
                    )
                    if (refType != null && refType in setOf("call", "notification", "entry") && !refId.isNullOrBlank()) {
                        TextButton(onClick = { money.openEvidence(refType, refId, m.title) }) { Text("Open") }
                    }
                }
                Rule()
            }
        }
    }
    if (flag != null || choice != null) {
        Kicker("Flagged")
        val active = flag != null && ex == null && choice == null
        DashGroup(color = if (active) circuitColors.warmSurface else androidx.compose.ui.graphics.Color.Unspecified) {
            if (flag != null) {
                Text(
                    flag.text + if (ex != null) " — explained, so Dana doesn't flag it" else "",
                    style = MaterialTheme.typography.bodyLarge.copy(textDirection = TextDirection.Content),
                    color = if (active) circuitColors.warm else MaterialTheme.colorScheme.onSurfaceVariant,
                    modifier = Modifier.padding(top = 14.dp, bottom = if (choice != null) 6.dp else 4.dp)
                )
            }
            if (choice != null) {
                Row(Modifier.fillMaxWidth().heightIn(min = 56.dp).padding(bottom = 6.dp), verticalAlignment = Alignment.CenterVertically) {
                    Text(
                        "You said: ${choice.choiceLabel}" + if (choice.scope == "merchant") " (every charge from them)" else "",
                        style = MaterialTheme.typography.bodyLarge,
                        modifier = Modifier.weight(1f)
                    )
                    TextButton(onClick = { money.ledger.removeChoice(choice.id) }) { Text("Take back") }
                }
            } else {
                Text("What was it?", style = MaterialTheme.typography.bodyMedium, color = MaterialTheme.colorScheme.onSurfaceVariant)
                // The answers as radio rows: each a full-width 48dp target, none chosen yet.
                Column(Modifier.padding(top = 4.dp, bottom = 8.dp)) {
                    MoneyChoice.CHOICES.forEach { (value, label) ->
                        Row(
                            Modifier.fillMaxWidth().heightIn(min = 48.dp)
                                .clickable(role = Role.RadioButton) { money.ledger.setChoice(t.id, value) },
                            verticalAlignment = Alignment.CenterVertically
                        ) {
                            RadioButton(selected = false, onClick = null)
                            Text(label, style = MaterialTheme.typography.bodyLarge, modifier = Modifier.padding(start = 12.dp))
                        }
                    }
                }
            }
        }
    }
}

/** Counts as (not on card bills) and the One-off / Yearly marks (only for spending): rows that open a menu. */
@Composable
private fun Counts(money: MoneyController, t: Txn) {
    val ledger = money.ledger
    if (t.flow != "card_bill") {
        val choices = MoneyLedger.flowChoices(t)
        FormRow(
            "Counts as",
            choices.firstOrNull { it.first == t.flow }?.second ?: "Not set",
            options = choices, current = t.flow,
            onPick = { ledger.setFlow(t, it) }
        )
    }
    if (t.spending || t.kind != null) {
        val x = t.extras
        val marks = listOf("auto" to "Automatic", "yes" to "Yes", "no" to "No")
        val one = MoneyLedger.markState(x?.oneOff)
        val yearly = MoneyLedger.markState(x?.yearly)
        FormRow(
            "One-off", marks.first { it.first == one }.second,
            supporting = "Left out of everyday spending and the forecast",
            options = marks, current = one, onPick = { ledger.setMark(t, "one_off", it) }
        )
        FormRow(
            "Yearly", marks.first { it.first == yearly }.second,
            supporting = "Counted a twelfth a month in fixed costs",
            options = marks, current = yearly, onPick = { ledger.setMark(t, "yearly", it) }
        )
        MoneyLedger.kindText(t.kind).takeIf { it.isNotBlank() }?.let { Muted(it, Modifier.padding(vertical = 12.dp)) }
    }
}

@Composable
private fun Facts(money: MoneyController, t: Txn, full: Boolean, company: String?, today: LocalDate) {
    val x = t.extras
    val time = MoneyLedger.timeOf(t.occurredAt)
    Column {
        if (t.description.isNotEmpty() && t.description != t.merchant) Fact("As the bank wrote it", t.description)
        else if (full) Fact("Description", t.description.ifEmpty { "—" })
        t.memo?.let { Fact("Memo", it) }
        Fact("Bought", MoneyLedger.longDate(t.purchaseDate) + if (time.isNotEmpty()) ", $time" else "")
        if (t.chargeDate != null && t.chargeDate != t.purchaseDate) Fact("Charged", MoneyLedger.longDate(t.chargeDate))
        x?.installment?.let { i ->
            Fact("Installments", "Payment ${i.number} of ${i.total}" + (i.purchaseAmount?.let { " · ${MoneyFormat.amount(it, sign = MoneyFormat.Sign.NONE)} in all" } ?: ""))
        }
        x?.foreign?.takeIf { !MoneyFormat.isUsers(it.currency) }?.let { f -> Fact("Paid in", "${MoneyFormat.foreign(f.amount, f.currency)} → ${MoneyFormat.amount(t.amount, sign = MoneyFormat.Sign.NONE)}") }
        x?.bankCategory?.let { Fact("${company ?: "Card"}'s category", it) }
        x?.sameMerchant?.let { sm ->
            if (sm.count > 1) {
                Fact("History", "${sm.count} charges, ${MoneyFormat.amount(kotlin.math.abs(sm.total), sign = MoneyFormat.Sign.NONE)} since ${MoneyLedger.shortDate(sm.firstDate, today)}") {
                    TextLink("See them") {
                        money.openTransactions(TxnFilter(q = t.merchant, allTime = true))
                        money.closeDetail()
                    }
                }
            } else if (sm.count == 1) Fact("History", "The first charge from this merchant")
        }
        x?.mealCycle?.let { mc ->
            val range = if (mc.start != null && mc.end != null) "${MoneyLedger.shortDate(mc.start, today)} – ${MoneyLedger.shortDate(mc.end, today)}" else ""
            val places = mc.places.take(3).joinToString(", ") + if (mc.places.size > 3) ", …" else ""
            Fact("Meal card", "What the budget did not cover${if (range.isNotEmpty()) ", $range" else ""}: ${mc.places.size} ${if (mc.places.size == 1) "meal" else "meals"} ($places)",
                if (money.hasAccount("meal")) ({ TextLink("Open") { money.select(MoneyView.MEALS) } }) else null)
        }
    }
}

@Composable
private fun Fact(label: String, value: String, action: (@Composable () -> Unit)? = null) {
    Row(Modifier.fillMaxWidth().heightIn(min = 56.dp).padding(vertical = 10.dp), verticalAlignment = Alignment.CenterVertically) {
        Column(Modifier.weight(1f)) {
            Text(label, style = MaterialTheme.typography.bodyMedium, color = MaterialTheme.colorScheme.onSurfaceVariant)
            // Its own direction, so a Hebrew value keeps to the start of its column, as on the web.
            Text(value, style = MaterialTheme.typography.bodyLarge.copy(textDirection = TextDirection.Content), modifier = Modifier.fillMaxWidth().padding(top = 2.dp))
        }
        action?.invoke()
    }
    Rule()
}

@Composable
private fun NoteField(money: MoneyController, t: Txn) {
    val ledger = money.ledger
    val drafts by ledger.noteDrafts.collectAsState()
    val draft = drafts[t.id]
    val note = draft ?: t.note ?: ""
    val dirty = draft != null && draft != (t.note ?: "")
    InkField(
        value = note,
        onValue = { ledger.setNoteDraft(t.id, it) },
        placeholder = "Add a note — who it was with, what it was for",
        singleLine = false,
        minHeight = 64.dp,
        imeAction = ImeAction.Default
    )
    if (dirty) Row(Modifier.padding(top = 8.dp), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
        Button(onClick = { ledger.saveNote(t.id) }) { Text("Save note") }
        TextButton(onClick = { ledger.setNoteDraft(t.id, null) }) { Text("Cancel") }
    }
}

/** The category picker: always for this merchant (default) or only this one, search, the groups. */
@Composable
private fun CategoryPicker(money: MoneyController, t: Txn) {
    val ledger = money.ledger
    val forMerchant by ledger.forMerchant.collectAsState()
    val q by ledger.panelQuery.collectAsState()
    val categories by money.categories.collectAsState()
    val taxonomy = remember(categories) { MoneyLedger.taxonomy(categories) }
    BackHandler { ledger.openPicker(null) }
    Column(Modifier.fillMaxSize()) {
        Column(Modifier.padding(horizontal = 16.dp)) {
            Text(t.title, style = MaterialTheme.typography.titleMedium.copy(textDirection = TextDirection.Content), maxLines = 1, overflow = TextOverflow.Ellipsis, modifier = Modifier.fillMaxWidth())
            Text("${MoneyFormat.amount(t.amount)} · ${MoneyLedger.shortDate(t.purchaseDate)}", style = MaterialTheme.typography.bodyMedium.merge(MoneyNumbers), color = MaterialTheme.colorScheme.onSurfaceVariant, modifier = Modifier.padding(bottom = 12.dp))
            Segments(listOf("merchant" to "Always for this merchant", "one" to "Only this one"), if (forMerchant) "merchant" else "one") {
                ledger.setForMerchant(it == "merchant")
            }
            Muted(
                if (forMerchant) "Its other charges change too (unless you set them by hand), and new ones get it as they arrive." else "Only this transaction changes.",
                Modifier.padding(top = 6.dp, bottom = 10.dp)
            )
            InkField(q, { ledger.setPanelQuery(it) }, "Search — English or עברית")
        }
        Spacer(Modifier.height(8.dp))
        Column(Modifier.weight(1f).verticalScroll(rememberScrollState())) {
            CategoryList(taxonomy, q, income = t.amount > 0, current = t.category, groupsPickable = false) { key ->
                ledger.setCategory(t, key, MoneyLedger.categoryLabel(taxonomy, key), forMerchant)
            }
            Spacer(Modifier.height(24.dp))
        }
    }
}
