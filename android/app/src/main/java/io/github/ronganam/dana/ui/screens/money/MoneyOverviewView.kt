package io.github.ronganam.dana.ui.screens.money

import io.github.ronganam.dana.data.money.MoneyFormat
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.filled.KeyboardArrowRight
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import io.github.ronganam.dana.data.money.Insight
import io.github.ronganam.dana.data.money.MoneyBalance
import io.github.ronganam.dana.data.money.MoneyDashText
import io.github.ronganam.dana.data.money.MoneyFormat.Sign
import io.github.ronganam.dana.data.money.MoneyInsights
import io.github.ronganam.dana.data.money.MoneyOverview
import io.github.ronganam.dana.data.money.MoneyTrends
import io.github.ronganam.dana.ui.components.flashOnChange
import io.github.ronganam.dana.ui.screens.money.charts.MoneyPalette
import io.github.ronganam.dana.ui.screens.money.charts.UpSpark
import io.github.ronganam.dana.ui.theme.hues
import io.github.ronganam.dana.ui.viewmodels.MoneyController
import io.github.ronganam.dana.ui.viewmodels.MoneyDashState
import io.github.ronganam.dana.ui.viewmodels.MoneyView
import io.github.ronganam.dana.ui.viewmodels.TxnFilter

// Overview: one headline (the month's net and the line that explains it),
// then sections — Coming up (the month in progress), Where it went (a bar
// list: length encodes the amount) and the insights as rows with one action.
// Nothing is said twice: the lowest balance lives in Coming up, so its
// insight is left out there; the everyday pace lives on Spending.

@Composable
internal fun OverviewView(d: Dash) {
    val money = d.money
    val ovJson by money.overview.collectAsState()
    val ov = ovJson?.let { runCatching { MoneyOverview.parse(it) }.getOrNull() }?.takeIf { it.month == d.month }
    if (ov == null) {
        Skel(40.dp, Modifier.padding(top = 8.dp), width = 0.45f)
        Skel(16.dp, Modifier.padding(top = 10.dp, bottom = 28.dp), width = 0.8f)
        DashSections(d.twoCols, listOf(
            0 to { DashSection("Coming up") { SkelRows(4) } },
            1 to { DashSection("Where it went") { SkelRows(5) } }
        ))
    } else {
        OverviewLoaded(d, ov)
    }
}

@Composable
private fun OverviewLoaded(d: Dash, ov: MoneyOverview) {
    val fc = if (ov.inProgress) ov.forecast else null
    Headline(ov)
    val coming: @Composable () -> Unit = { ComingUp(d) }
    val where: @Composable () -> Unit = { WhereItWentBars(d) }
    val insights: @Composable () -> Unit = { InsightsSection(d, ov, comingUpShown = fc != null) }
    if (d.twoCols) {
        if (fc != null) DashSections(true, listOf(0 to coming, 1 to where, 1 to insights))
        else DashSections(true, listOf(0 to where, 1 to insights))
    } else {
        DashSections(false, listOfNotNull(if (fc != null) 0 to coming else null, 0 to where, 0 to insights))
    }
}

/** The month's net, large, and one supporting line: what came in and went out. */
@Composable
private fun Headline(ov: MoneyOverview) {
    val h = MoneyDashText.headline(ov)
    val value = MoneyFormat.amount(h.value, Sign.PLUS)
    Column(
        Modifier
            .fillMaxWidth()
            .padding(start = 4.dp, top = 4.dp, bottom = 28.dp)
            .semantics(mergeDescendants = true) {}
    ) {
        Amount(
            value,
            MaterialTheme.typography.displaySmall.copy(fontSize = 34.sp, lineHeight = 40.sp, fontWeight = FontWeight.SemiBold, letterSpacing = (-0.5).sp),
            if (h.value < 0) MoneyPalette.bad else Color.Unspecified,
            Modifier.flashOnChange(value, hues.tint(MaterialTheme.colorScheme.primary))
        )
        Text(
            h.line,
            style = MaterialTheme.typography.bodyLarge.copy(fontFeatureSettings = "tnum"),
            color = MaterialTheme.colorScheme.onSurfaceVariant,
            modifier = Modifier.padding(top = 4.dp)
        )
    }
}

// ------------------------------------------------------------------ insights

/** Where an insight's link goes: a transaction, a category focused on its view, or the view. */
internal fun follow(money: MoneyController, link: io.github.ronganam.dana.data.money.InsightLink, title: String) {
    if (link.id != null) { money.openTransaction(link.id, title); return }
    if (link.category != null) money.setFilter(money.filter.value.copy(category = link.category, allTime = false))
    val view = when (link.view) {
        "spending" -> MoneyView.SPENDING
        "cashflow", "plan" -> MoneyView.CASHFLOW
        "save" -> MoneyView.SAVE
        "investments" -> MoneyView.INVESTMENTS
        "meals" -> MoneyView.MEALS
        "transactions" -> MoneyView.TRANSACTIONS
        "accounts" -> MoneyView.ACCOUNTS
        else -> MoneyView.OVERVIEW
    }
    money.select(view)
}

@Composable
private fun InsightsSection(d: Dash, ov: MoneyOverview, comingUpShown: Boolean) {
    val money = d.money
    // The lowest balance is Coming up's own first row; its insight would say it again.
    val items = d.parsed("insights") { MoneyInsights.parse(it) }?.filter { !(comingUpShown && it.kind == "low_point") }
    DashSection("Insights") {
        if (ov.uncategorized > 0) {
            Row(Modifier.fillMaxWidth().heightIn(min = 56.dp).padding(vertical = 6.dp), verticalAlignment = Alignment.CenterVertically) {
                Column(Modifier.weight(1f).padding(end = 8.dp)) {
                    Text(
                        "${ov.uncategorized} transaction${if (ov.uncategorized == 1) "" else "s"} without a category",
                        style = MaterialTheme.typography.titleMedium
                    )
                    Meta("Sorting them makes Where it went exact", maxLines = 1)
                }
                TextButton(onClick = { money.openTransactions(TxnFilter(category = "uncategorized")) }) { Text("Sort") }
            }
            Rule()
        }
        when {
            items == null -> SkelRows(4)
            items.isEmpty() && ov.uncategorized == 0 -> Empty("Nothing stands out in ${MoneyDashText.monthLabel(d.month)}.")
            else -> items.forEach { InsightRow(it) { link -> follow(money, link, it.title) } }
        }
    }
}

@Composable
private fun InsightRow(it: Insight, onOpen: (io.github.ronganam.dana.data.money.InsightLink) -> Unit) {
    val link = it.link
    Row(
        Modifier
            .fillMaxWidth()
            .then(if (link != null) Modifier.clickable(role = Role.Button) { onOpen(link) } else Modifier)
            .heightIn(min = 56.dp)
            .padding(vertical = 12.dp),
        verticalAlignment = Alignment.CenterVertically
    ) {
        Column(Modifier.weight(1f).padding(end = 8.dp)) {
            Sentence(it.title, MaterialTheme.typography.titleMedium.copy(lineHeight = 22.sp))
            it.detail?.let { det ->
                Sentence(det, MaterialTheme.typography.bodyMedium, MaterialTheme.colorScheme.onSurfaceVariant, Modifier.padding(top = 2.dp))
            }
        }
        if (link != null) Icon(Icons.AutoMirrored.Filled.KeyboardArrowRight, contentDescription = null, tint = MaterialTheme.colorScheme.onSurfaceVariant)
    }
    Rule()
}

// ------------------------------------------------------------------ where it went

/** The month's everyday groups as bars whose length encodes the amount; a tap opens Spending on that group. */
@Composable
private fun WhereItWentBars(d: Dash) {
    val money = d.money
    val t = d.parsed("trends") { MoneyTrends.parse(it) }
    val w = t?.let { MoneyDashText.whereItWent(it.groups) }
    DashSection("Where it went", trailing = if (w != null && w.total > 0) ({ HeadNum(MoneyFormat.whole(w.total, Sign.NONE)) }) else null) {
        when {
            t == null || w == null -> SkelRows(5)
            w.bars.isEmpty() -> Empty("Nothing spent in ${t.label} yet.")
            else -> {
                val open: (String?) -> Unit = { key ->
                    money.setFilter(money.filter.value.copy(category = key, allTime = false))
                    money.select(MoneyView.SPENDING)
                }
                w.bars.forEach { b -> BarRow(b.label, b.total, b.share) { open(b.key) } }
                if (w.restCount > 0) {
                    DashRow(onClick = { open(null) }) {
                        Text(
                            "${w.restCount} more group${if (w.restCount == 1) "" else "s"}",
                            style = MaterialTheme.typography.titleMedium, modifier = Modifier.weight(1f)
                        )
                        Amount(MoneyFormat.whole(w.rest, Sign.NONE), MaterialTheme.typography.bodyLarge, MaterialTheme.colorScheme.onSurfaceVariant)
                    }
                }
                Note("Everyday spending and fixed costs; one-offs left out. Tap a group for its categories.")
            }
        }
    }
}

@Composable
private fun BarRow(label: String, total: Long, share: Float, onClick: () -> Unit) {
    val accent = MaterialTheme.colorScheme.primary
    val amount = MoneyFormat.whole(total, Sign.NONE)
    Column(
        Modifier
            .fillMaxWidth()
            .clickable(role = Role.Button, onClickLabel = "See $label") { onClick() }
            .semantics(mergeDescendants = true) { contentDescription = "$label, $amount" }
            .heightIn(min = 56.dp)
            .padding(vertical = 10.dp)
    ) {
        Row(verticalAlignment = Alignment.CenterVertically) {
            Text(label, style = MaterialTheme.typography.titleMedium, maxLines = 1, modifier = Modifier.weight(1f).padding(end = 8.dp))
            Amount(amount, MaterialTheme.typography.bodyLarge.copy(fontWeight = FontWeight.Medium))
        }
        Box(
            Modifier
                .padding(top = 8.dp)
                .fillMaxWidth(share.coerceIn(0.02f, 1f))
                .height(8.dp)
                .clip(RoundedCornerShape(4.dp))
                .background(accent.copy(alpha = 0.85f))
        )
    }
    Rule()
}

// ------------------------------------------------------------------ coming up

private val KIND_WORDS = mapOf("income" to "Income", "fixed" to "Fixed", "yearly" to "Yearly", "card_bill" to "Card bill")
private val ITEM_KINDS = mapOf("fixed" to "Fixed", "yearly" to "Yearly", "installment" to "Installment", "everyday" to "Everyday")

@Composable
private fun ComingUp(d: Dash) {
    val b = d.parsed("balance") { MoneyBalance.parse(it) }
    val open by d.dash.openBills.collectAsState()
    DashSection("Coming up", trailing = { Hint("Next 45 days") }) {
        val fc = b?.forecast
        when {
            b == null -> SkelRows(4)
            fc == null -> Empty("Add a bank account to see what's coming.")
            else -> {
                val up = MoneyDashText.upcoming(fc, 45)
                val last = up.series.lastOrNull()
                val low = fc.soonLow
                // The balance now, with the lowest point ahead and where it lands, once.
                val line = listOfNotNull(
                    low?.takeIf { it.balance < fc.balance }?.let { "lowest ${MoneyFormat.whole(it.balance)} on ${MoneyDashText.shortDate(it.date, d.today)}" },
                    last?.let { "about ${MoneyFormat.whole(it.balance)} by ${MoneyDashText.shortDate(it.date, d.today)}" }
                ).joinToString(" · ").replaceFirstChar { it.uppercaseChar() }
                Row(Modifier.fillMaxWidth().heightIn(min = 56.dp).padding(top = 12.dp, bottom = 4.dp), verticalAlignment = Alignment.CenterVertically) {
                    Column(Modifier.weight(1f).padding(end = 8.dp)) {
                        Text("Bank balance now", style = MaterialTheme.typography.titleMedium)
                        if (line.isNotEmpty()) Meta(line, color = if ((low?.balance ?: 0) < 0) MoneyPalette.bad else Color.Unspecified)
                    }
                    Amount(MoneyFormat.amount(fc.balance), MaterialTheme.typography.bodyLarge.copy(fontWeight = FontWeight.SemiBold))
                }
                if (up.series.size >= 2) Box(Modifier.padding(bottom = 8.dp)) { UpSpark(fc, up.series) }
                Rule()
                if (up.events.isEmpty()) Empty("Nothing expected in the next 45 days.")
                up.events.forEach { u ->
                    val e = u.event
                    val bill = e.kind == "card_bill"
                    val key = MoneyDashState.billKey(e.date, e.accountId, e.label)
                    val isOpen = bill && key in open
                    val name = if (bill) d.accountName(e.accountId).ifEmpty { e.label } else e.label
                    val meta = listOf(
                        MoneyDashText.dayLabel(e.date, d.today),
                        KIND_WORDS[e.kind] ?: e.kind,
                        if (bill) u.range else ""
                    ).filter { it.isNotEmpty() }.joinToString(" · ")
                    DashRow(onClick = if (bill) ({ d.dash.toggleBill(key) }) else null) {
                        Column(Modifier.weight(1f).padding(end = 10.dp)) {
                            Name(name)
                            Meta(meta, maxLines = 1)
                        }
                        Amount(
                            (if (e.estimated) "about " else "") +
                                MoneyFormat.amount(e.amount, if (e.amount > 0) Sign.PLUS else Sign.MINUS, cents = !e.estimated),
                            MaterialTheme.typography.bodyLarge.copy(fontWeight = FontWeight.Medium),
                            if (e.amount > 0) MoneyPalette.good else Color.Unspecified
                        )
                        if (bill) Box(Modifier.padding(start = 10.dp)) { Chevron(isOpen) }
                    }
                    if (isOpen) BillParts(u)
                }
            }
        }
    }
}

@Composable
private fun BillParts(u: MoneyDashText.Upcoming) {
    Column(Modifier.fillMaxWidth().padding(vertical = 10.dp)) {
        u.parts.forEach { p ->
            Row(Modifier.fillMaxWidth().padding(vertical = 4.dp)) {
                Text(p.label, style = MaterialTheme.typography.bodyMedium, color = MaterialTheme.colorScheme.onSurfaceVariant, modifier = Modifier.weight(1f))
                Amount(MoneyFormat.amount(p.amount, Sign.NONE, cents = p.key != "everyday"), MaterialTheme.typography.bodyMedium)
            }
        }
        if (u.event.items.isNotEmpty()) {
            Text("On this bill", style = MaterialTheme.typography.titleSmall, modifier = Modifier.padding(top = 10.dp, bottom = 2.dp))
            u.event.items.forEach { it ->
                Row(Modifier.fillMaxWidth().padding(vertical = 4.dp), verticalAlignment = Alignment.CenterVertically) {
                    Column(Modifier.weight(1f).padding(end = 8.dp)) {
                        Name(it.label, style = MaterialTheme.typography.bodyMedium)
                        ITEM_KINDS[it.kind]?.let { k -> Meta(k, maxLines = 1) }
                    }
                    Amount(MoneyFormat.amount(it.amount, Sign.NONE), MaterialTheme.typography.bodyMedium)
                }
            }
        }
        if (u.event.estimated) Note("The everyday part is an estimate from your usual card spending.")
    }
    Rule()
}
