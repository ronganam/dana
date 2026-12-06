package io.github.ronganam.dana.ui.screens.money

import androidx.compose.foundation.layout.*
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.*
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.ImeAction
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.text.style.TextDirection
import androidx.compose.ui.unit.dp
import io.github.ronganam.dana.data.money.MoneyAlert
import io.github.ronganam.dana.data.money.MoneyChoice
import io.github.ronganam.dana.data.money.MoneyDashText
import io.github.ronganam.dana.data.money.MoneyFormat
import io.github.ronganam.dana.data.money.MoneyLedger
import io.github.ronganam.dana.data.money.OwnAccount
import io.github.ronganam.dana.data.money.TrackedMoney
import androidx.compose.material3.Button
import androidx.compose.material3.FilterChip
import androidx.compose.material3.TextButton
import io.github.ronganam.dana.ui.screens.money.charts.BalanceChart
import io.github.ronganam.dana.ui.screens.money.charts.ChartLegend
import io.github.ronganam.dana.ui.screens.money.charts.LegendItem
import io.github.ronganam.dana.ui.screens.money.charts.MoneyPalette
import java.time.LocalDate
import kotlin.math.roundToLong

// The Plan sections on Cash flow (server docs/money.md → "Money over time",
// "Choices", "Default watches"): Tracked money (never net worth) with its
// past/future date check and own accounts editor, Your choices (with Take back),
// and Money alerts linking to Watches.

@OptIn(ExperimentalLayoutApi::class)
@Composable
internal fun TrackedMoneySection(d: Dash) {
    val tm = d.parsed("overtime") { TrackedMoney.parse(it) }
    val atPoint by d.dash.trackedAt.collectAsState()
    val atErr by d.dash.trackedAtError.collectAsState()
    val atLoading by d.dash.trackedAtLoading.collectAsState()
    var dateInput by rememberSaveable { mutableStateOf("") }
    var addingOwn by rememberSaveable { mutableStateOf(false) }
    var newLabel by rememberSaveable { mutableStateOf("") }
    var newValue by rememberSaveable { mutableStateOf("") }
    var editingId by rememberSaveable { mutableStateOf<String?>(null) }
    var editValue by rememberSaveable { mutableStateOf("") }

    DashSection("Tracked money") {
        when {
            tm == null -> SkelChart(200.dp)
            tm.balance() == null -> {
                Empty("Add a bank account or an investment account to follow everything you have over time.")
                OwnAccountsEditor(
                    d = d,
                    accounts = tm.own,
                    adding = addingOwn,
                    onToggleAdd = { addingOwn = it; if (!it) { newLabel = ""; newValue = "" } },
                    newLabel = newLabel, onNewLabel = { newLabel = it },
                    newValue = newValue, onNewValue = { newValue = it },
                    editingId = editingId, editValue = editValue,
                    onStartEdit = { editingId = it.id; editValue = (it.value / 100L).toString() },
                    onEditValue = { editValue = it },
                    onCancelEdit = { editingId = null }
                )
            }
            else -> {
                val bal = tm.balance()!!
                val last = tm.projection.lastOrNull()
                val nowTotal = tm.now?.total
                Text(
                    (nowTotal?.let { MoneyFormat.whole(it) } ?: "—") + " now" +
                        (last?.total?.let { " · about ${MoneyFormat.whole(it)} on ${MoneyDashText.shortDate(last.date, d.today)}" } ?: ""),
                    Modifier.padding(top = 10.dp),
                    style = MaterialTheme.typography.bodyMedium.copy(fontFeatureSettings = "tnum")
                )
                tm.now?.let {
                    Text(it.parts(), style = MaterialTheme.typography.bodyMedium, color = MaterialTheme.colorScheme.onSurfaceVariant)
                }
                Box(Modifier.padding(top = 10.dp)) {
                    BalanceChart(
                        b = bal,
                        horizon = 365,
                        height = if (d.narrow) 200.dp else 230.dp,
                        narrow = d.narrow,
                        description = "Tracked money: month by month and ahead",
                        valueLabel = "Tracked",
                        extraTip = { date -> tm.pointOn(date)?.parts() }
                    )
                }
                ChartLegend(buildList {
                    add(LegendItem(MoneyPalette.line, "Tracked", line = true))
                    if (last != null) {
                        add(LegendItem(MoneyPalette.line, "Ahead", dashed = true))
                        add(LegendItem(MoneyPalette.line.copy(alpha = 0.25f), "Likely range"))
                    }
                })
                if (tm.about.isNotBlank()) Note(tm.about)

                // Check a past or future day (`GET /over-time?at=YYYY-MM-DD`).
                SubHead("Check a day")
                val today = remember { LocalDate.now() }
                val presets = remember(today) {
                    listOf(
                        "3 months ago" to today.minusMonths(3).toString(),
                        "6 months ahead" to today.plusMonths(6).toString(),
                        "1 year ahead" to today.plusMonths(11).toString()
                    )
                }
                FlowRow(horizontalArrangement = Arrangement.spacedBy(6.dp), verticalArrangement = Arrangement.spacedBy(6.dp)) {
                    presets.forEach { (label, iso) ->
                        FilterChip(
                            selected = atPoint?.date == iso,
                            onClick = { dateInput = iso; d.dash.loadTrackedAt(iso) },
                            label = { Text(label) }
                        )
                    }
                }
                Row(
                    Modifier.fillMaxWidth().padding(top = 8.dp),
                    verticalAlignment = Alignment.CenterVertically,
                    horizontalArrangement = Arrangement.spacedBy(8.dp)
                ) {
                    InkField(
                        value = dateInput,
                        onValue = { dateInput = it },
                        placeholder = "YYYY-MM-DD",
                        ltr = true,
                        imeAction = ImeAction.Search,
                        onDone = { d.dash.loadTrackedAt(dateInput) },
                        modifier = Modifier.weight(1f)
                    )
                    TextButton(onClick = { d.dash.loadTrackedAt(dateInput) }, enabled = !atLoading && dateInput.isNotBlank()) {
                        Text(if (atLoading) "Checking…" else "Check")
                    }
                }
                atErr?.let {
                    Text(it, style = MaterialTheme.typography.bodyMedium, color = MoneyPalette.bad, modifier = Modifier.padding(top = 6.dp))
                }
                atPoint?.let { p ->
                    Column(Modifier.fillMaxWidth().padding(top = 8.dp)) {
                        val kindWord = when (p.kind) { "future" -> "Projected"; "past" -> "Then"; else -> "Tracked" }
                        val headline = "$kindWord on ${MoneyLedger.longDate(p.date)}: " + (p.total?.let { MoneyFormat.whole(it) } ?: "unknown")
                        Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically) {
                            Text(headline, style = MaterialTheme.typography.bodyMedium.copy(fontWeight = FontWeight.Medium, fontFeatureSettings = "tnum"), modifier = Modifier.weight(1f))
                            TextLink("Clear") { d.dash.clearTrackedAt(); dateInput = "" }
                        }
                        if (p.low != null && p.high != null && p.low != p.high) {
                            Text("Likely ${MoneyFormat.whole(p.low)} – ${MoneyFormat.whole(p.high)}", style = MaterialTheme.typography.bodyMedium, color = MaterialTheme.colorScheme.onSurfaceVariant)
                        }
                        Text(p.parts(), style = MaterialTheme.typography.bodyMedium, color = MaterialTheme.colorScheme.onSurfaceVariant)
                    }
                }

                OwnAccountsEditor(
                    d = d,
                    accounts = tm.own,
                    adding = addingOwn,
                    onToggleAdd = { addingOwn = it; if (!it) { newLabel = ""; newValue = "" } },
                    newLabel = newLabel, onNewLabel = { newLabel = it },
                    newValue = newValue, onNewValue = { newValue = it },
                    editingId = editingId, editValue = editValue,
                    onStartEdit = { editingId = it.id; editValue = (it.value / 100L).toString() },
                    onEditValue = { editValue = it },
                    onCancelEdit = { editingId = null }
                )
            }
        }
    }
}

@Composable
private fun OwnAccountsEditor(
    d: Dash,
    accounts: List<OwnAccount>,
    adding: Boolean,
    onToggleAdd: (Boolean) -> Unit,
    newLabel: String,
    onNewLabel: (String) -> Unit,
    newValue: String,
    onNewValue: (String) -> Unit,
    editingId: String?,
    editValue: String,
    onStartEdit: (OwnAccount) -> Unit,
    onEditValue: (String) -> Unit,
    onCancelEdit: () -> Unit
) {
    Row(Modifier.fillMaxWidth().padding(top = 18.dp, bottom = 4.dp), verticalAlignment = Alignment.CenterVertically) {
        Text("Your own accounts", style = MaterialTheme.typography.titleSmall, modifier = Modifier.weight(1f))
        if (!adding) TextButton(onClick = { onToggleAdd(true) }) { Text("Add") }
    }
    if (accounts.isEmpty() && !adding) {
        Muted("Add accounts Dana can't read (a pension, savings elsewhere) so Tracked money includes them.")
    }
    accounts.forEach { a ->
        if (editingId == a.id) {
            Column(Modifier.fillMaxWidth().padding(vertical = 8.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
                Text(a.label, style = MaterialTheme.typography.bodyMedium.copy(fontWeight = FontWeight.Medium, textDirection = TextDirection.Content))
                InkField(
                    value = editValue,
                    onValue = onEditValue,
                    placeholder = "Current value",
                    keyboard = KeyboardType.Decimal,
                    ltr = true,
                    onDone = {
                        parseMajorToMinor(editValue)?.let { minor ->
                            d.money.ledger.updateOwnAccount(a.id, minor) { onCancelEdit() }
                        }
                    }
                )
                Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    val minor = parseMajorToMinor(editValue)
                    Button(onClick = { if (minor != null) d.money.ledger.updateOwnAccount(a.id, minor) { onCancelEdit() } }, enabled = minor != null) { Text("Save") }
                    TextButton(onClick = onCancelEdit) { Text("Cancel") }
                }
            }
        } else {
            DashRow {
                Column(Modifier.weight(1f).padding(end = 8.dp)) {
                    Name(a.label)
                    val asOf = a.valueAt?.take(10)?.let { "as of ${MoneyDashText.shortDate(it, d.today)}" }.orEmpty()
                    Meta(listOf(MoneyFormat.whole(a.value), asOf).filter { it.isNotEmpty() }.joinToString(" · "))
                }
                io.github.ronganam.dana.ui.components.OverflowMenu(listOf(
                    io.github.ronganam.dana.ui.components.MenuEntry("Update the value") { onStartEdit(a) },
                    io.github.ronganam.dana.ui.components.MenuEntry("Remove") { d.money.ledger.deleteOwnAccount(a.id) }
                ))
            }
        }
    }
    if (adding) {
        Column(Modifier.fillMaxWidth().padding(top = 8.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
            InkField(value = newLabel, onValue = onNewLabel, placeholder = "Name (e.g. Pension)", imeAction = ImeAction.Next)
            InkField(
                value = newValue,
                onValue = onNewValue,
                placeholder = "Current value",
                keyboard = KeyboardType.Decimal,
                ltr = true,
                onDone = {
                    val minor = parseMajorToMinor(newValue)
                    if (newLabel.isNotBlank() && minor != null) d.money.ledger.addOwnAccount(newLabel, minor) { onToggleAdd(false) }
                }
            )
            Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                val minor = parseMajorToMinor(newValue)
                Button(onClick = { if (minor != null) d.money.ledger.addOwnAccount(newLabel, minor) { onToggleAdd(false) } }, enabled = newLabel.isNotBlank() && minor != null) { Text("Add account") }
                TextButton(onClick = { onToggleAdd(false) }) { Text("Cancel") }
            }
        }
    }
}

/** Parse a user-typed major-unit amount ("250000" or "250,000.50") to minor units (agorot). */
internal fun parseMajorToMinor(raw: String): Long? {
    val clean = raw.trim().replace(",", "").replace(" ", "")
    if (clean.isEmpty()) return null
    val d = clean.toDoubleOrNull() ?: return null
    if (!d.isFinite() || d < 0) return null
    return (d * 100.0).roundToLong()
}

@Composable
internal fun YourChoicesSection(d: Dash) {
    val choices = d.parsed("choices") { MoneyChoice.parseList(it) }
    DashSection("Your choices") {
        when {
            choices == null -> SkelRows(2)
            choices.isEmpty() -> Empty("When Dana flags a charge, tell it what it was: your answers stay here, and you can take them back.")
            else -> choices.forEach { c ->
                val open = if (c.scope == "charge" && c.ref.isNotBlank()) ({ d.money.openTransaction(c.ref, c.label) }) else null
                DashRow(onClick = open) {
                    Column(Modifier.weight(1f).padding(end = 10.dp)) {
                        Name(c.label)
                        Meta(c.choiceLabel + if (c.scope == "merchant") " · every charge from them" else "")
                    }
                    TextButton(onClick = { d.money.ledger.removeChoice(c.id) }) { Text("Take back") }
                }
            }
        }
    }
}

@Composable
internal fun MoneyAlertsSection(d: Dash) {
    val alerts = d.parsed("alerts") { MoneyAlert.parseList(it) }
    DashSection("Money alerts", trailing = { TextButton(onClick = { d.money.openWatch(null) }) { Text("Watches") } }) {
        when {
            alerts == null -> SkelRows(3)
            else -> {
                val made = alerts.filter { it.watchId != null }
                if (made.isEmpty()) Empty("Money alerts are watches: turn on Watches to get them.")
                else {
                    made.forEach { a ->
                        DashRow(onClick = { d.money.openWatch(a.watchId) }) {
                            Name(a.label, Modifier.weight(1f))
                            Text("›", style = MaterialTheme.typography.titleMedium, color = MaterialTheme.colorScheme.onSurfaceVariant)
                        }
                    }
                    Note("Each is a watch: pause it or change what it waits for on the Watches page.")
                }
            }
        }
    }
}

/** A small heading inside a group ("Check a day"). */
@Composable
internal fun SubHead(text: String) = Text(text, style = MaterialTheme.typography.titleSmall, color = MaterialTheme.colorScheme.onSurface, modifier = Modifier.padding(top = 16.dp, bottom = 6.dp))
