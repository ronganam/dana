package io.github.ronganam.dana.ui.screens.money

import io.github.ronganam.dana.ui.components.skeleton
import io.github.ronganam.dana.data.money.MoneyFormat
import androidx.activity.compose.BackHandler
import androidx.compose.foundation.ExperimentalFoundationApi
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.LazyListScope
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.lazy.rememberLazyListState
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.alpha
import androidx.compose.ui.draw.clip
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.ImeAction
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.text.style.TextDirection
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import io.github.ronganam.dana.data.money.MoneyLedger
import io.github.ronganam.dana.data.money.MoneyText
import io.github.ronganam.dana.data.money.TaxGroup
import io.github.ronganam.dana.data.money.Txn
import io.github.ronganam.dana.data.money.TxnDay
import androidx.compose.foundation.lazy.itemsIndexed
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.ArrowDropDown
import androidx.compose.material.icons.filled.Check
import androidx.compose.material.icons.filled.Close
import androidx.compose.material3.Button
import androidx.compose.material3.FilterChip
import androidx.compose.material3.Icon
import androidx.compose.material3.TextButton
import androidx.compose.ui.graphics.compositeOver
import androidx.compose.ui.semantics.heading
import androidx.compose.ui.semantics.selected
import io.github.ronganam.dana.ui.components.circuit.groupItemShape
import io.github.ronganam.dana.ui.screens.common.QuietEmptyState
import io.github.ronganam.dana.ui.viewmodels.FilterPanel
import io.github.ronganam.dana.ui.viewmodels.MoneyController
import io.github.ronganam.dana.ui.viewmodels.MoneyDetail
import io.github.ronganam.dana.ui.viewmodels.MoneySource
import io.github.ronganam.dana.ui.viewmodels.TxnFilter
import kotlinx.coroutines.delay
import java.time.LocalDate

/** An account the list and the filters can name: id → "Cal ••8763", its card company. */
internal data class AccountRef(val id: String, val kind: String, val name: String, val company: String)

internal fun accountRefs(sources: List<MoneySource>?): Map<String, AccountRef> =
    sources.orEmpty().flatMap { s ->
        s.accounts.map { a -> AccountRef(a.id, a.kind, MoneyLedger.accountName(a.kind, a.number, a.label, s.companyName), s.companyName) }
    }.associateBy { it.id }

/**
 * Transactions (web: the Transactions view): search, the filter chips bound
 * to [MoneyController.filter], the rows by purchase day under sticky headers
 * carrying the day's spending, cursor paging near the end. From 600dp of
 * width the rows spread into columns (merchant · category · account · amount).
 */
@OptIn(ExperimentalFoundationApi::class)
@Composable
internal fun TransactionsView(money: MoneyController, modifier: Modifier = Modifier) {
    val ledger = money.ledger
    val filter by money.filter.collectAsState()
    val month by money.month.collectAsState()
    val revision by money.revision.collectAsState()
    val list by ledger.txns.collectAsState()
    val sources by money.sources.collectAsState()
    val categories by money.categories.collectAsState()
    val detail by money.detail.collectAsState()
    val panel by ledger.panel.collectAsState()
    val taxonomy = remember(categories) { MoneyLedger.taxonomy(categories) }
    val accounts = remember(sources) { accountRefs(sources) }
    val openId = (detail as? MoneyDetail.Transaction)?.id
    val today = LocalDate.now()

    LaunchedEffect(filter, month, revision) { ledger.loadTxns(filter, month) }

    val shown = remember(list.rows, filter.category) {
        if (filter.category == "uncategorized") list.rows.filter { MoneyLedger.needsCategory(it) } else list.rows
    }
    val days = remember(shown) { MoneyLedger.groupByDay(shown) }
    val state = rememberLazyListState()
    // Page on: the end is near.
    val nearEnd by remember { derivedStateOf { state.layoutInfo.visibleItemsInfo.lastOrNull()?.let { it.index >= state.layoutInfo.totalItemsCount - 6 } == true } }
    LaunchedEffect(nearEnd, list.next, list.loading) { if (nearEnd && list.next != null && !list.loading) ledger.more(filter, month) }
    if (panel != null) BackHandler { ledger.openPanel(null) }

    BoxWithConstraints(modifier.fillMaxSize()) {
        val columns = maxWidth >= 600.dp
        val where = if (filter.allTime) "" else " in ${MoneyText.monthLabel(month)}"
        val filtered = !filter.copy(allTime = false).isEmpty
        LazyColumn(state = state, modifier = Modifier.fillMaxSize(), contentPadding = PaddingValues(bottom = 24.dp)) {
            item(key = "tools") { TxnTools(money, filter, month, taxonomy, accounts, panel) }
            when {
                !list.loaded && list.error == null -> item(key = "loading") { Skeleton() }
                list.error != null && list.rows.isEmpty() -> item(key = "error") {
                    Column(Modifier.padding(16.dp)) {
                        Text(list.error ?: "", style = MaterialTheme.typography.bodyMedium)
                        TextLink("Try again") { ledger.loadTxns(filter, month) }
                    }
                }
                shown.isEmpty() && list.next == null -> item(key = "empty") {
                    Column {
                        QuietEmptyState(
                            title = if (filtered) "Nothing matches$where." else "Nothing$where yet.",
                            message = if (filtered) "Try fewer filters." else "New transactions show up here after the next sync."
                        )
                        Row(Modifier.padding(horizontal = 28.dp), horizontalArrangement = Arrangement.spacedBy(16.dp)) {
                            if (filtered) TextLink("Clear filters") { money.setFilter(TxnFilter(allTime = filter.allTime)) }
                            if (filtered && !filter.allTime) TextLink("Search all time") { money.setFilter(filter.copy(allTime = true)) }
                        }
                    }
                }
                else -> dayRows(days, columns, openId, accounts, today, showAccount = accounts.size > 1) { t -> money.openTransaction(t.id, t.title) }
            }
            if (list.loaded) item(key = "end") {
                Box(Modifier.fillMaxWidth().padding(vertical = 18.dp), contentAlignment = Alignment.Center) {
                    when {
                        list.next != null -> if (list.loading) Muted("Loading…") else TextLink("Show more") { ledger.more(filter, month) }
                        list.rows.size > 8 -> Muted("That's everything$where.")
                    }
                }
            }
        }
    }
}

@OptIn(ExperimentalFoundationApi::class)
private fun LazyListScope.dayRows(
    days: List<TxnDay>,
    columns: Boolean,
    openId: String?,
    accounts: Map<String, AccountRef>,
    today: LocalDate,
    showAccount: Boolean,
    onOpen: (Txn) -> Unit
) {
    // Each day is a section: its name and totals, then its rows joined in one tonal group.
    days.forEach { d ->
        stickyHeader(key = "day_${d.date}") { DayHeader(d, today) }
        itemsIndexed(d.items, key = { _, t -> t.id }) { i, t ->
            Box(Modifier.padding(horizontal = 16.dp).padding(bottom = if (i < d.items.size - 1) 2.dp else 0.dp)) {
                TxnRow(t, accounts[t.accountId], columns, showAccount, selected = t.id == openId, shape = groupItemShape(i, d.items.size)) { onOpen(t) }
            }
        }
    }
}

@Composable
private fun DayHeader(d: TxnDay, today: LocalDate) {
    Row(
        Modifier.fillMaxWidth().background(MaterialTheme.colorScheme.background)
            .padding(start = 20.dp, end = 32.dp, top = 20.dp, bottom = 8.dp)
            .semantics(mergeDescendants = true) { heading() },
        verticalAlignment = Alignment.CenterVertically
    ) {
        Text(
            MoneyLedger.dayLabel(d.date, today),
            style = MaterialTheme.typography.titleMedium.copy(fontWeight = FontWeight.SemiBold),
            modifier = Modifier.weight(1f)
        )
        val numbers = MaterialTheme.typography.bodyMedium.merge(MoneyNumbers)
        if (d.income > 0) Text(MoneyFormat.amount(d.income, sign = MoneyFormat.Sign.PLUS), style = numbers, color = toneColor("in"))
        if (d.income > 0 && d.spent != 0L) Spacer(Modifier.width(12.dp))
        when {
            d.spent > 0 -> Text(MoneyFormat.amount(d.spent, sign = MoneyFormat.Sign.NONE) + " spent", style = numbers, color = MaterialTheme.colorScheme.onSurfaceVariant)
            d.spent < 0 -> Text(MoneyFormat.amount(-d.spent, sign = MoneyFormat.Sign.PLUS), style = numbers, color = toneColor("in"))
        }
    }
}

/**
 * One transaction, a joined row of its day: the merchant in its own direction,
 * the category as the supporting line (with a state in words when it has one:
 * pending, 2/4, a refund), the amount tabular at the end — sage for money in,
 * ink for money out, muted when it isn't counted. No chip on every row.
 */
@Composable
private fun TxnRow(t: Txn, account: AccountRef?, columns: Boolean, showAccount: Boolean, selected: Boolean, shape: androidx.compose.ui.graphics.Shape, onClick: () -> Unit) {
    val tone = MoneyLedger.amountTone(t)
    val states = MoneyLedger.badges(t, account?.company?.takeIf { t.accountKind == "card" })
    val category = MoneyLedger.flowChip(t) ?: if (t.category != null) t.categoryLabel else "Uncategorized"
    val uncategorized = t.category == null && MoneyLedger.flowChip(t) == null
    val kind = when (t.kind) { "one_off" -> "one-off"; "yearly" -> "yearly"; else -> null }
    val acct = (account?.name ?: t.accountLabel).takeIf { showAccount && it.isNotBlank() }
    val supporting = (listOf(category) + listOfNotNull(kind) + states.map { it.text } + listOfNotNull(acct, if (t.note != null) "note" else null)).joinToString(" · ")
    val warm = states.any { it.type == "pending" || it.type == "unmatched" }
    val accent = MaterialTheme.colorScheme.primary
    val base = MaterialTheme.colorScheme.surfaceContainerLow
    Box(
        Modifier
            .fillMaxWidth()
            .clip(shape)
            .background(if (selected) accent.copy(alpha = 0.14f).compositeOver(base) else base)
            .pickedRow(selected, accent, accent.copy(alpha = 0.14f).compositeOver(base))
            .clickable(role = Role.Button, onClick = onClick)
            .alpha(if (t.status == "unmatched") 0.6f else 1f)
    ) {
        if (columns) {
            Row(Modifier.fillMaxWidth().heightIn(min = 56.dp).padding(horizontal = 16.dp, vertical = 10.dp), verticalAlignment = Alignment.CenterVertically) {
                io.github.ronganam.dana.ui.components.ContentTitle(
                    t.title, Modifier.weight(1.6f),
                    supporting = (listOfNotNull(kind) + states.map { it.text }).joinToString(" · ").ifEmpty { null },
                    supportingColor = if (warm) io.github.ronganam.dana.ui.theme.circuitColors.warm else MaterialTheme.colorScheme.onSurfaceVariant
                )
                Text(
                    category, style = MaterialTheme.typography.bodyMedium,
                    color = if (uncategorized) accent else MaterialTheme.colorScheme.onSurfaceVariant,
                    maxLines = 1, overflow = TextOverflow.Ellipsis, modifier = Modifier.weight(1f).padding(start = 12.dp)
                )
                Text(
                    (account?.name ?: t.accountLabel).ifEmpty { "—" }, style = MaterialTheme.typography.bodyMedium, color = MaterialTheme.colorScheme.onSurfaceVariant,
                    maxLines = 1, overflow = TextOverflow.Ellipsis, modifier = Modifier.weight(1f).padding(start = 12.dp)
                )
                Amount(t, tone, Modifier.widthIn(min = 96.dp).padding(start = 12.dp))
            }
        } else {
            Row(Modifier.fillMaxWidth().heightIn(min = 64.dp).padding(horizontal = 16.dp, vertical = 10.dp), verticalAlignment = Alignment.CenterVertically) {
                io.github.ronganam.dana.ui.components.ContentTitle(
                    t.title, Modifier.weight(1f),
                    supporting = supporting,
                    supportingColor = when {
                        warm -> io.github.ronganam.dana.ui.theme.circuitColors.warm
                        uncategorized -> accent
                        else -> MaterialTheme.colorScheme.onSurfaceVariant
                    }
                )
                Amount(t, tone, Modifier.padding(start = 12.dp))
            }
        }
    }
}

@Composable
private fun Amount(t: Txn, tone: String, modifier: Modifier = Modifier) {
    Text(
        MoneyLedger.amountText(t),
        style = MaterialTheme.typography.bodyLarge.merge(MoneyNumbers).copy(fontWeight = FontWeight.Medium, textAlign = TextAlign.End),
        color = toneColor(tone),
        maxLines = 1,
        modifier = modifier
    )
}

@OptIn(ExperimentalLayoutApi::class)
@Composable
internal fun BadgeRow(badges: List<io.github.ronganam.dana.data.money.BadgeText>, modifier: Modifier = Modifier) {
    FlowRow(modifier, horizontalArrangement = Arrangement.spacedBy(5.dp), verticalArrangement = Arrangement.spacedBy(4.dp)) {
        badges.forEach { Badge(it.text, it.type) }
    }
}

@Composable
private fun Skeleton() {
    Column(Modifier.padding(horizontal = 16.dp, vertical = 14.dp), verticalArrangement = Arrangement.spacedBy(14.dp)) {
        repeat(6) {
            Row(verticalAlignment = Alignment.CenterVertically) {
                Column(Modifier.weight(1f), verticalArrangement = Arrangement.spacedBy(6.dp)) {
                    Box(Modifier.fillMaxWidth(0.6f).height(14.dp).clip(RoundedCornerShape(4.dp)).skeleton())
                    Box(Modifier.fillMaxWidth(0.35f).height(10.dp).clip(RoundedCornerShape(4.dp)).skeleton())
                }
                Box(Modifier.width(64.dp).height(14.dp).clip(RoundedCornerShape(4.dp)).skeleton())
            }
        }
    }
}

// ---------- search and filters ----------

@Composable
private fun TxnTools(
    money: MoneyController,
    filter: TxnFilter,
    month: String,
    taxonomy: List<TaxGroup>,
    accounts: Map<String, AccountRef>,
    panel: FilterPanel?
) {
    val ledger = money.ledger
    val draft by ledger.searchDraft.collectAsState()
    val text = draft ?: filter.q
    var lastSent by remember { mutableStateOf<String?>(null) }
    // Debounced search: the filter follows what is typed after a short pause.
    LaunchedEffect(draft) {
        val d = draft ?: return@LaunchedEffect
        delay(300)
        lastSent = d
        if (d != money.filter.value.q) money.setFilter(money.filter.value.copy(q = d))
    }
    // A search set elsewhere (a saving's "See these charges") replaces what was typed.
    LaunchedEffect(filter.q) { if (draft != null && filter.q != lastSent && filter.q != draft) ledger.setSearchDraft(null) }

    Column(Modifier.fillMaxWidth().padding(top = 8.dp)) {
        InkField(
            value = text,
            onValue = { ledger.setSearchDraft(it) },
            placeholder = if (filter.allTime) "Search every transaction" else "Search merchant, memo, note or amount",
            imeAction = ImeAction.Search,
            modifier = Modifier.padding(horizontal = 16.dp)
        )
        // The filters wrap onto a second line rather than scroll off the edge mid-chip.
        @OptIn(ExperimentalLayoutApi::class)
        FlowRow(
            Modifier.fillMaxWidth().padding(horizontal = 16.dp, vertical = 10.dp),
            horizontalArrangement = Arrangement.spacedBy(8.dp),
            verticalArrangement = Arrangement.spacedBy(4.dp),
            itemVerticalAlignment = Alignment.CenterVertically
        ) {
            Segments(
                listOf("month" to MoneyText.monthLabel(month, short = true), "all" to "All time"),
                if (filter.allTime) "all" else "month"
            ) { money.setFilter(filter.copy(allTime = it == "all")) }
            if (filter.category != "uncategorized") {
                PickChip("Category", filter.category?.let { MoneyLedger.categoryLabel(taxonomy, it) }, panel == FilterPanel.CATEGORY,
                    onOpen = { ledger.setPanelQuery(""); ledger.openPanel(FilterPanel.CATEGORY) }, onClear = { money.setFilter(filter.copy(category = null)) })
            }
            PickChip("Account", filter.account?.let { accounts[it]?.name ?: "One account" }, panel == FilterPanel.ACCOUNT,
                onOpen = { ledger.openPanel(FilterPanel.ACCOUNT) }, onClear = { money.setFilter(filter.copy(account = null)) })
            PickChip("Amount", MoneyLedger.amountChip(filter.min, filter.max), panel == FilterPanel.AMOUNT,
                onOpen = { ledger.openPanel(FilterPanel.AMOUNT) }, onClear = { money.setFilter(filter.copy(min = "", max = "")) })
            val uncat = filter.category == "uncategorized"
            FilterChip(
                selected = uncat,
                onClick = { money.setFilter(filter.copy(category = if (uncat) null else "uncategorized")) },
                label = { Text("Uncategorized") },
                leadingIcon = if (uncat) ({ Icon(Icons.Filled.Check, contentDescription = null, modifier = Modifier.size(18.dp)) }) else null
            )
            if (!filter.copy(allTime = false).isEmpty) TextLink("Clear filters") {
                ledger.setSearchDraft(null)
                money.setFilter(TxnFilter(allTime = filter.allTime))
            }
        }
        when (panel) {
            FilterPanel.CATEGORY -> CategoryPanel(money, taxonomy, filter.category) { key ->
                money.setFilter(filter.copy(category = key)); ledger.openPanel(null)
            }
            FilterPanel.ACCOUNT -> AccountPanel(accounts.values.filter { it.kind != "investment" }.sortedBy { if (it.kind == "bank") 0 else 1 }, filter.account) { id ->
                money.setFilter(filter.copy(account = id)); ledger.openPanel(null)
            }
            FilterPanel.AMOUNT -> AmountPanel(filter.min, filter.max) { min, max ->
                money.setFilter(filter.copy(min = min, max = max)); ledger.openPanel(null)
            }
            null -> {}
        }
    }
}

/** A filter as an M3 chip: its name with a ▾ when off; the chosen value and a 48dp clear when set. */
@Composable
private fun PickChip(name: String, value: String?, open: Boolean, onOpen: () -> Unit, onClear: () -> Unit) {
    val on = value != null
    FilterChip(
        selected = on || open,
        onClick = onOpen,
        label = { Text(value ?: name, maxLines = 1, overflow = TextOverflow.Ellipsis, style = MaterialTheme.typography.labelLarge.copy(textDirection = TextDirection.Content)) },
        trailingIcon = {
            if (on) Icon(
                Icons.Filled.Close, contentDescription = "Clear $name",
                modifier = Modifier.size(18.dp).clickable(role = Role.Button, onClick = onClear)
            ) else Icon(Icons.Filled.ArrowDropDown, contentDescription = null, modifier = Modifier.size(18.dp))
        }
    )
}

/** The category filter: search, groups (a group head picks all of it), categories, "Uncategorized". */
@Composable
private fun CategoryPanel(money: MoneyController, taxonomy: List<TaxGroup>, current: String?, onPick: (String) -> Unit) {
    val q by money.ledger.panelQuery.collectAsState()
    Column(Modifier.panel().padding(vertical = 8.dp)) {
        InkField(q, { money.ledger.setPanelQuery(it) }, "Search — English or עברית", Modifier.padding(horizontal = 16.dp))
        Column(Modifier.heightIn(max = 340.dp).verticalScrollable()) {
            if (q.isBlank() || "uncategorized".contains(q.trim().lowercase())) PickRow("Uncategorized", null, current == "uncategorized", head = true) { onPick("uncategorized") }
            CategoryList(taxonomy, q, income = false, current = current, groupsPickable = true, onPick = onPick)
        }
    }
}

/** Groups and their categories (English and Hebrew), the current one marked. */
@Composable
internal fun CategoryList(taxonomy: List<TaxGroup>, q: String, income: Boolean, current: String?, groupsPickable: Boolean, onPick: (String) -> Unit) {
    val groups = MoneyLedger.pickerGroups(taxonomy, q, income)
    if (taxonomy.isEmpty()) Muted("Loading…", Modifier.padding(16.dp))
    else if (groups.isEmpty()) Muted("No category matches “$q”.", Modifier.padding(16.dp))
    groups.forEach { g ->
        if (groupsPickable) PickRow(g.label, g.labelHe, current == g.key, head = true, trailing = "all") { onPick(g.key) }
        else Text(g.label, style = MaterialTheme.typography.titleSmall, modifier = Modifier.padding(start = 16.dp, top = 14.dp, bottom = 4.dp))
        g.categories.forEach { c -> PickRow(c.label, c.labelHe, current == c.key, head = false) { onPick(c.key) } }
    }
}

@Composable
internal fun PickRow(label: String, he: String?, on: Boolean, head: Boolean, trailing: String? = null, onClick: () -> Unit) {
    Row(
        Modifier.fillMaxWidth().clickable(role = Role.RadioButton, onClick = onClick).semantics { selected = on }.heightIn(min = 48.dp)
            .padding(start = if (head) 16.dp else 32.dp, end = 16.dp, top = 6.dp, bottom = 6.dp),
        verticalAlignment = Alignment.CenterVertically
    ) {
        Text(
            label,
            style = MaterialTheme.typography.bodyLarge.copy(fontWeight = if (head) FontWeight.Medium else FontWeight.Normal),
            color = if (on) MaterialTheme.colorScheme.primary else MaterialTheme.colorScheme.onSurface,
            modifier = Modifier.weight(1f)
        )
        he?.let { Text(it, style = MaterialTheme.typography.bodyMedium.copy(textDirection = TextDirection.Rtl), color = MaterialTheme.colorScheme.onSurfaceVariant) }
        trailing?.let { Text(it, style = MaterialTheme.typography.bodyMedium, color = MaterialTheme.colorScheme.onSurfaceVariant, modifier = Modifier.padding(start = 10.dp)) }
        if (on) Icon(Icons.Filled.Check, contentDescription = null, tint = MaterialTheme.colorScheme.primary, modifier = Modifier.padding(start = 10.dp).size(20.dp))
    }
}

@Composable
private fun AccountPanel(accounts: List<AccountRef>, current: String?, onPick: (String?) -> Unit) {
    Column(Modifier.panel().padding(vertical = 6.dp)) {
        PickRow("Every account", null, current == null, head = true) { onPick(null) }
        accounts.forEach { a -> PickRow(a.name, null, current == a.id, head = true, trailing = MoneyLedger.kindWord(a.kind)) { onPick(a.id) } }
    }
}

@Composable
private fun AmountPanel(min: String, max: String, onShow: (String, String) -> Unit) {
    var lo by remember { mutableStateOf(min) }
    var hi by remember { mutableStateOf(max) }
    Column(Modifier.panel().padding(horizontal = 16.dp, vertical = 12.dp)) {
        Muted("Absolute amounts: money out and in alike")
        Row(Modifier.padding(top = 8.dp), horizontalArrangement = Arrangement.spacedBy(10.dp)) {
            InkField(lo, { lo = it }, "0", Modifier.weight(1f), label = MoneyFormat.label("At least"), keyboard = KeyboardType.Decimal, imeAction = ImeAction.Next, ltr = true)
            InkField(hi, { hi = it }, "Any", Modifier.weight(1f), label = MoneyFormat.label("At most"), keyboard = KeyboardType.Decimal, onDone = { onShow(lo, hi) }, ltr = true)
        }
        Row(Modifier.padding(top = 10.dp), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            TextButton(onClick = { onShow("", "") }) { Text("Clear") }
            Button(onClick = { onShow(lo, hi) }) { Text("Show") }
        }
    }
}

/** A filter's panel under the chips: a surface-high room inside the margins. */
@Composable
private fun Modifier.panel(): Modifier = this.padding(horizontal = 16.dp).padding(bottom = 8.dp).fillMaxWidth()
    .clip(RoundedCornerShape(16.dp)).background(MaterialTheme.colorScheme.surfaceContainerHigh)

@Composable
private fun Modifier.verticalScrollable(): Modifier = this.then(Modifier.verticalScroll(rememberScrollState()))
