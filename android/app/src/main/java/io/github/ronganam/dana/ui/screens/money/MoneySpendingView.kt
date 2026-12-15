package io.github.ronganam.dana.ui.screens.money

import io.github.ronganam.dana.data.money.MoneyFormat
import io.github.ronganam.dana.data.money.ExploreCharge
import io.github.ronganam.dana.data.money.ExplorePart
import io.github.ronganam.dana.data.money.ExplorePath
import io.github.ronganam.dana.data.money.MoneyExplore
import androidx.compose.foundation.ExperimentalFoundationApi
import androidx.compose.foundation.combinedClickable
import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.rememberScrollState
import androidx.compose.material.icons.automirrored.filled.ArrowBack
import androidx.compose.material.icons.automirrored.filled.KeyboardArrowRight
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.draw.clip
import kotlin.math.roundToInt
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.alpha
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.semantics.selected
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import io.github.ronganam.dana.data.money.MoneyDashGeometry
import io.github.ronganam.dana.data.money.MoneyDashText
import io.github.ronganam.dana.data.money.MoneyFormat.Sign
import io.github.ronganam.dana.data.money.MoneyMerchants
import io.github.ronganam.dana.data.money.MoneyMonths
import io.github.ronganam.dana.data.money.MoneyTrends
import io.github.ronganam.dana.data.money.OneOff
import io.github.ronganam.dana.data.money.TrendLine
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.Close
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.TextButton
import io.github.ronganam.dana.ui.screens.money.charts.ChartLegend
import io.github.ronganam.dana.ui.screens.money.charts.LegendItem
import io.github.ronganam.dana.ui.screens.money.charts.MoneyPalette
import io.github.ronganam.dana.ui.screens.money.charts.MonthsChart
import io.github.ronganam.dana.ui.screens.money.charts.SparkBars
import io.github.ronganam.dana.data.money.arr
import io.github.ronganam.dana.data.money.obj
import io.github.ronganam.dana.data.money.objects
import io.github.ronganam.dana.data.money.string
import io.github.ronganam.dana.ui.viewmodels.TxnFilter
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.put

// Spending: the explorer (All spending → a group → a category → a merchant →
// its charges, each level with its parts and its 12 months; `GET explore`),
// the everyday pace, movers, top merchants and the month's big purchases. The
// explorer's group / category is the page's focus, the same filter
// Transactions uses: a mover or another screen focusing a category drills it.

/** The category taxonomy of `GET categories` (labels, which group a category is in). */
internal class Taxonomy(json: JsonObject?) {
    private val labels = mutableMapOf<String, String>()
    private val groupOf = mutableMapOf<String, String>()

    init {
        for (g in json?.obj("taxonomy")?.arr("groups").objects()) {
            val gk = g.string("key")
            labels[gk] = g.string("label")
            groupOf[gk] = gk
            for (c in g.arr("categories").objects()) {
                labels.putIfAbsent(c.string("key"), c.string("label"))
                groupOf.putIfAbsent(c.string("key"), gk)
            }
        }
    }

    fun label(key: String?): String = when {
        key.isNullOrEmpty() -> ""
        key == "uncategorized" -> "Uncategorized"
        else -> labels[key] ?: key
    }

    fun group(key: String?): String? = key?.let { groupOf[it] }

    /** Whether the taxonomy has loaded (a category key can be told from a group's). */
    val ready: Boolean get() = groupOf.isNotEmpty()
}

@Composable
internal fun SpendingView(d: Dash) {
    val money = d.money
    val filter by money.filter.collectAsState()
    val catJson by money.categories.collectAsState()
    val tax = Taxonomy(catJson)
    val t = d.parsed("trends") { MoneyTrends.parse(it) }
    val x = d.parsed("explore") { MoneyExplore.parse(it) }
    // The explorer follows the page's focus when something else set it (a mover, Overview's bars).
    LaunchedEffect(filter.category, tax.ready) {
        if (d.dash.xp.value.focus != filter.category && (filter.category == null || tax.ready)) {
            d.dash.setXp(MoneyExplore.focusPath(filter.category) { tax.group(it) })
        }
    }
    val go: (ExplorePath) -> Unit = { p ->
        d.dash.setXp(p)
        money.setFilter(filter.copy(category = p.focus, allTime = false))
    }
    val setFocus: (String?) -> Unit = { k -> go(MoneyExplore.focusPath(k) { tax.group(it) }) }
    val ovJson by money.overview.collectAsState()
    val ov = ovJson?.let { runCatching { io.github.ronganam.dana.data.money.MoneyOverview.parse(it) }.getOrNull() }?.takeIf { it.month == d.month }
    Explore(d, x, go)
    Spacer(Modifier.height(28.dp))
    if (x != null && x.charges.isNotEmpty()) {
        ExploreCharges(d, x)
        Spacer(Modifier.height(28.dp))
    }
    FlowSection(d, tax, payday = ovJson?.obj("payday") != null)
    Spacer(Modifier.height(28.dp))
    DashSections(d.twoCols, listOf(
        0 to { PaceSection(d, ov) },
        1 to { Movers(t, setFocus) },
        1 to { TopMerchants(d, tax, filter.category, filter.category?.let { if (it == "uncategorized") it else tax.group(it) ?: it }) },
        1 to { BigPurchases(d, t) }
    ))
}

// ------------------------------------------------------------------ the explorer

@Composable
private fun Explore(d: Dash, x: MoneyExplore?, go: (ExplorePath) -> Unit) {
    val everything by d.dash.everything.collectAsState()
    val xp by d.dash.xp.collectAsState()
    var highlight by remember(x) { mutableStateOf<String?>(null) }
    SectionTitle("Where it went") {
        DashSwitch(listOf(false to "Everyday", true to "Everything"), everything) { d.dash.setEverything(it) }
    }
    DashGroup {
        Crumbs(x, xp, go)
        when {
            x == null -> { Skel(40.dp); Spacer(Modifier.height(12.dp)); SkelChart(160.dp); SkelRows(4) }
            else -> {
                val vs = x.vsTypical()
                Row(Modifier.fillMaxWidth().padding(top = 6.dp), verticalAlignment = Alignment.Bottom) {
                    Amount(MoneyFormat.whole(x.total, Sign.NONE), MaterialTheme.typography.headlineSmall.copy(fontWeight = FontWeight.SemiBold))
                    if (vs.isNotEmpty()) Text(
                        vs, style = MaterialTheme.typography.bodyMedium, maxLines = 2,
                        color = if ((x.typical ?: 0) > 0 && x.total > (x.typical ?: 0) && !vs.startsWith("so far,")) MoneyPalette.bad else MaterialTheme.colorScheme.onSurfaceVariant,
                        modifier = Modifier.padding(start = 10.dp, bottom = 3.dp).weight(1f, fill = false)
                    )
                }
                Row(verticalAlignment = Alignment.CenterVertically) {
                    Meta(
                        listOfNotNull(
                            if (x.inProgress) "${x.elapsed} of ${x.days} days" else x.label,
                            if (x.count > 0) "${x.count} charge${if (x.count == 1) "" else "s"}" else null,
                            if (!everything) "one-offs left out" else null
                        ).joinToString(" · "),
                        Modifier.weight(1f), maxLines = 2
                    )
                    TextButton(onClick = {
                        val m = if (x.level == "merchant") x.path.lastOrNull()?.label.orEmpty() else ""
                        d.money.openTransactions(TxnFilter(q = m, category = xp.focus))
                    }) { Text("Transactions") }
                }
                if (x.series.any { it > 0 }) {
                    val months = x.asMonths()
                    val drillOf = x.parts.indices.groupBy { x.slot(it) }.mapValues { (_, idx) -> idx.singleOrNull()?.let { x.parts[it] }?.takeIf { it.drill }?.key }
                    Box(Modifier.padding(top = 8.dp)) {
                        MonthsChart(
                            months, d.month, null, if (d.narrow) 170.dp else 210.dp, d.narrow,
                            series = x.slots, color = { MoneyPalette.part(it) },
                            description = "Spending per month for 12 months" + (x.path.lastOrNull()?.let { ": ${it.label}" } ?: ""),
                            highlight = highlight,
                            onSegment = { month, key ->
                                val k = drillOf[key]
                                if (k != null) { go(x.drill(k)); if (month != d.month) d.money.setMonth(month); true } else false
                            }
                        ) { d.money.setMonth(it) }
                    }
                    Note(if (x.parts.isEmpty()) "Tap a month to open it." else "Tap a coloured part to dive into it, a month to open it; drag to read a month.")
                }
                if (x.total == 0L && x.parts.isEmpty() && x.charges.isEmpty()) {
                    Empty("Nothing spent${x.path.lastOrNull()?.let { " on ${it.label}" } ?: ""} in ${x.label}${if (x.inProgress) " yet" else ""}.")
                }
                val parts = x.parts.withIndex().filter { (_, p) -> p.total != 0L || (p.typical ?: 0) > 0 }
                if (parts.isNotEmpty()) {
                    Kicker(when (x.partsLevel) { "group" -> "Groups"; "category" -> "Categories"; else -> "Merchants" })
                    val max = maxOf(1L, parts.maxOf { (_, p) -> maxOf(p.total, p.typical ?: 0) })
                    parts.forEach { (i, p) ->
                        PartRow(p, MoneyPalette.part(x.slot(i)), max, onPress = { highlight = if (highlight == x.slot(i)) null else x.slot(i) }) {
                            p.key?.let { go(x.drill(it)) }
                        }
                    }
                }
            }
        }
    }
}

/** The explorer's path (a step not loaded yet as "…"). */
@Composable
private fun Crumbs(x: MoneyExplore?, xp: ExplorePath, go: (ExplorePath) -> Unit) = CrumbTrail(
    "All spending", x?.path?.map { it.label } ?: listOfNotNull(xp.group, xp.category, xp.merchant).map { "…" }
) { i -> go(x?.up(i) ?: ExplorePath()) }

/** A drill's path: a back arrow, then [root] › Food › Groceries (each a step back up, the last where you are); [up] -1 = the root. */
@Composable
internal fun CrumbTrail(root: String, path: List<String>, up: (Int) -> Unit) {
    // Where you are stays in view: a long path scrolls to its end.
    val scroll = rememberScrollState()
    LaunchedEffect(path, scroll.maxValue) { scroll.scrollTo(scroll.maxValue) }
    Row(Modifier.fillMaxWidth().heightIn(min = 48.dp), verticalAlignment = Alignment.CenterVertically) {
        if (path.isNotEmpty()) {
            IconButton(onClick = { up(path.size - 2) }, modifier = Modifier.size(40.dp)) {
                Icon(Icons.AutoMirrored.Filled.ArrowBack, contentDescription = "Up to ${if (path.size > 1) path[path.size - 2] else root}")
            }
        }
        Row(Modifier.weight(1f).horizontalScroll(scroll), verticalAlignment = Alignment.CenterVertically) {
        val crumbs = listOf(root) + path
        crumbs.forEachIndexed { i, label ->
            val last = i == crumbs.size - 1
            if (i > 0) Text("›", color = MaterialTheme.colorScheme.onSurfaceVariant, modifier = Modifier.padding(horizontal = 2.dp))
            Name(
                label,
                Modifier
                    .clip(RoundedCornerShape(8.dp))
                    .then(if (last) Modifier else Modifier.clickable(role = Role.Button, onClickLabel = "Back to $label") { up(i - 1) })
                    .padding(horizontal = 6.dp, vertical = 8.dp),
                style = MaterialTheme.typography.bodyLarge.copy(fontWeight = if (last) FontWeight.SemiBold else FontWeight.Normal),
                color = if (last) MaterialTheme.colorScheme.onSurface else MaterialTheme.colorScheme.onSurfaceVariant
            )
        }
        }
    }
}

/** A part of the slice: its name and amount, a bar of its share with typical marked, and its line; a tap dives in. */
@Composable
@OptIn(ExperimentalFoundationApi::class)
private fun PartRow(p: ExplorePart, color: Color, max: Long, onPress: () -> Unit, onDrill: () -> Unit) {
    val d = p.typical?.let { p.total - it }
    val delta = d?.takeIf { kotlin.math.abs(it) >= maxOf(1000L, (p.typical ?: 0) / 10) }
    val subs = listOfNotNull(
        if (p.count > 0) "${p.count}×" else null,
        p.typical?.takeIf { it > 0 }?.let { "typical ${MoneyFormat.whole(it)}" },
        if (p.share > 0) "${(p.share * 100).roundToInt()}%" else null
    ).joinToString(" · ")
    Column(
        Modifier
            .fillMaxWidth()
            .then(
                if (p.drill) Modifier.combinedClickable(role = Role.Button, onClickLabel = "Dive into ${p.label}", onLongClick = onPress, onClick = onDrill)
                else Modifier
            )
            .heightIn(min = 56.dp)
            .padding(vertical = 10.dp)
    ) {
        Row(verticalAlignment = Alignment.CenterVertically) {
            Box(Modifier.size(10.dp).background(color, RoundedCornerShape(3.dp)))
            Name(p.label, Modifier.weight(1f).padding(start = 10.dp, end = 8.dp), MaterialTheme.typography.bodyLarge.copy(fontWeight = FontWeight.Medium),
                color = if (p.drill) Color.Unspecified else MaterialTheme.colorScheme.onSurfaceVariant)
            Amount(MoneyFormat.whole(p.total, Sign.NONE), MaterialTheme.typography.bodyLarge.copy(fontWeight = FontWeight.SemiBold))
            if (delta != null) Amount(
                (if (delta > 0) "+" else MoneyFormat.MINUS) + MoneyFormat.whole(kotlin.math.abs(delta), Sign.NONE),
                MaterialTheme.typography.bodySmall, if (delta > 0) MoneyPalette.bad else MoneyPalette.good, Modifier.padding(start = 8.dp)
            )
            Box(Modifier.width(28.dp), contentAlignment = Alignment.CenterEnd) {
                if (p.drill) Icon(Icons.AutoMirrored.Filled.KeyboardArrowRight, null, tint = MaterialTheme.colorScheme.onSurfaceVariant, modifier = Modifier.size(20.dp))
            }
        }
        val track = MaterialTheme.colorScheme.surfaceContainerHighest
        val ink = MaterialTheme.colorScheme.onSurface
        androidx.compose.foundation.Canvas(Modifier.fillMaxWidth().padding(start = 20.dp, end = 28.dp, top = 6.dp).height(6.dp)) {
            val r = androidx.compose.ui.geometry.CornerRadius(size.height / 2)
            drawRoundRect(track, cornerRadius = r)
            val w = size.width * (maxOf(0L, p.total).toFloat() / max)
            if (w > 0) drawRoundRect(color, size = androidx.compose.ui.geometry.Size(w, size.height), cornerRadius = r)
            p.typical?.takeIf { it > 0 }?.let { ty ->
                val tx = (size.width * (ty.toFloat() / max)).coerceAtMost(size.width)
                drawLine(ink.copy(alpha = 0.6f), androidx.compose.ui.geometry.Offset(tx, -3.dp.toPx()), androidx.compose.ui.geometry.Offset(tx, size.height + 3.dp.toPx()), 2.dp.toPx())
            }
        }
        if (subs.isNotEmpty()) Meta(subs, Modifier.padding(start = 20.dp, top = 4.dp), maxLines = 1)
    }
    Rule()
}

/** The slice's biggest charges of the month (every charge, at a merchant); a tap opens one. */
@Composable
private fun ExploreCharges(d: Dash, x: MoneyExplore?) {
    if (x == null || x.charges.isEmpty()) return
    val all = x.level == "merchant"
    ChargeRows(d, if (all) "Charges in ${x.label}" else "Biggest charges in ${x.label}", x.charges, all)
}

/** Charges as rows (a tap opens one); [all] = every one of a merchant, whose category goes without saying. */
@Composable
internal fun ChargeRows(d: Dash, title: String, charges: List<ExploreCharge>, all: Boolean) {
    DashSection(title) {
        charges.forEach { c ->
            DashRow(onClick = { d.money.openTransaction(c.id, c.merchant) }) {
                Column(Modifier.weight(1f).padding(end = 8.dp)) {
                    Name(c.merchant)
                    Meta(
                        listOfNotNull(
                            MoneyDashText.shortDate(c.purchaseDate, d.today), if (all) null else c.categoryLabel,
                            when (c.kind) { "one_off" -> "one-off"; "fixed" -> "fixed"; "yearly" -> "yearly"; else -> null }, c.accountLabel
                        ).joinToString(" · "),
                        maxLines = 1
                    )
                }
                Amount(MoneyFormat.amount(c.amount, cents = false), MaterialTheme.typography.bodyMedium.copy(fontWeight = FontWeight.SemiBold))
            }
        }
    }
}

@Composable
private fun deltaColor(dir: String): Color = when (dir) {
    "up", "new" -> MoneyPalette.bad
    "down" -> MoneyPalette.good
    else -> MaterialTheme.colorScheme.onSurfaceVariant
}

@Composable
private fun Movers(t: MoneyTrends?, setFocus: (String?) -> Unit) {
    DashSection("Movers", trailing = { Hint("against a typical month") }) {
        when {
            t == null -> SkelRows(3)
            t.movers.isEmpty() -> Empty("Nothing far from usual${if (t.inProgress) " so far" else ""}.")
            else -> t.movers.forEach { m ->
                DashRow(onClick = { setFocus(m.key) }) {
                    Text(
                        when (m.direction) { "down" -> "↘"; "new" -> "+"; else -> "↗" },
                        color = deltaColor(m.direction), style = MaterialTheme.typography.titleMedium, modifier = Modifier.width(26.dp)
                    )
                    Column(Modifier.weight(1f).padding(end = 8.dp)) {
                        Row(verticalAlignment = Alignment.CenterVertically) {
                            Box(Modifier.size(8.dp).background(MoneyPalette.series(MoneyDashGeometry.seriesOf(m.group)), CircleShape))
                            Text(m.label, Modifier.padding(start = 6.dp), style = MaterialTheme.typography.bodyMedium.copy(fontWeight = FontWeight.Medium), maxLines = 1)
                        }
                        Meta("${if (t.inProgress) "on track for " else ""}${MoneyFormat.whole(m.value)} · typical ${MoneyFormat.whole(m.typical)}")
                    }
                    Amount(MoneyDashText.moverDelta(m), MaterialTheme.typography.bodyMedium.copy(fontWeight = FontWeight.SemiBold), deltaColor(m.direction))
                }
            }
        }
    }
}

@Composable
private fun TopMerchants(d: Dash, tax: Taxonomy, focus: String?, focusGroup: String?) {
    val list = d.parsed("merchants") { MoneyMerchants.parse(it) }
    DashSection("Top merchants", trailing = { Hint(MoneyDashText.monthLabel(d.month, short = true)) }) {
        if (list == null) SkelRows(5) else {
            val shown = list.filter { x ->
                focus == null || x.category == focus || (x.category == null && focus == "uncategorized") ||
                    (focusGroup != null && focusGroup != focus && tax.group(x.category) == focusGroup)
            }
            if (shown.isEmpty()) Empty("${if (focus != null) "No ${tax.label(focus)} merchants" else "No merchants"} in ${MoneyDashText.monthLabel(d.month)}.")
            shown.forEach { x ->
                val color = MoneyPalette.series(MoneyDashGeometry.seriesOf(tax.group(x.category)))
                val sub = listOfNotNull(
                    x.categoryLabel ?: "Uncategorized", "${x.count}×",
                    if (x.count > 1) "avg ${MoneyFormat.whole(x.average, Sign.NONE)}" else null,
                    if (x.oneOff) "one-off" else null
                ).joinToString(" · ")
                DashRow(onClick = { d.money.openTransactions(TxnFilter(q = x.merchant, allTime = true)) }) {
                    Column(Modifier.weight(1f).padding(end = 8.dp)) {
                        Name(x.merchant)
                        Meta(sub, maxLines = 1)
                    }
                    SparkBars(x.months, color, modifier = Modifier.padding(end = 10.dp))
                    Amount(MoneyFormat.amount(x.total, Sign.NONE), MaterialTheme.typography.bodyMedium.copy(fontWeight = FontWeight.SemiBold), modifier = Modifier.widthIn(min = 72.dp))
                }
            }
        }
    }
}

@Composable
private fun BigPurchases(d: Dash, t: MoneyTrends?) {
    val list = t?.oneOffs.orEmpty()
    DashSection("Big purchases", trailing = if (list.isNotEmpty()) ({ HeadNum(MoneyFormat.amount(list.sumOf { kotlin.math.abs(it.amount) }, Sign.NONE)) }) else null) {
        when {
            t == null -> SkelRows(2)
            list.isEmpty() -> Empty("No one-offs in ${t.label}.")
            else -> {
                Meta("One-offs: left out of everyday spending and the forecast", Modifier.padding(vertical = 8.dp))
                Rule()
                list.forEach { BigRow(d, it) }
            }
        }
    }
}

@Composable
private fun BigRow(d: Dash, x: OneOff) {
    val name = x.merchant ?: x.description ?: "—"
    DashRow(onClick = { d.money.openTransaction(x.id, name) }) {
        Column(Modifier.weight(1f).padding(end = 8.dp)) {
            Name(name)
            Meta(MoneyDashText.shortDate(x.purchaseDate, d.today) + (x.categoryLabel?.let { " · $it" } ?: ""))
        }
        Amount(MoneyFormat.amount(x.amount, Sign.NONE), MaterialTheme.typography.bodyMedium.copy(fontWeight = FontWeight.SemiBold), modifier = Modifier.padding(end = 10.dp))
        TextButton(onClick = {
            val body = buildJsonObject { put("one_off", false) }
            d.money.write("Couldn't change it", undoText = "⁨$name⁩: not a one-off") { d.money.api.patch("/transactions/${x.id}", body) }
        }) { Text("Not a one-off") }
    }
}

// ------------------------------------------------------------------ everyday pace

@Composable
private fun PaceSection(d: Dash, ov: io.github.ronganam.dana.data.money.MoneyOverview?) {
    val p = d.parsed("pace") { io.github.ronganam.dana.data.money.MoneyPace.parse(it) }?.takeIf { it.month == d.month }
    DashSection("Everyday pace") {
        if (p == null) SkelChart() else PaceBody(d, ov, p)
    }
}

@Composable
private fun PaceBody(d: Dash, ov: io.github.ronganam.dana.data.money.MoneyOverview?, p: io.github.ronganam.dana.data.money.MoneyPace) {
    val name = MoneyDashText.monthLabel(p.month, short = true, year = false)
    val thisName = if (d.current) "This month" else name
    val hasThis = p.thisMonth.any { it != null && it > 0 }
    val none = !hasThis && (p.high ?: emptyList()).none { (it ?: 0) > 0 }
    val so = p.thisMonth.lastOrNull { it != null } ?: 0L
    val at = p.today?.let { it - 1 } ?: ((p.typical?.size ?: 0) - 1)
    val typ = p.typical?.takeIf { at >= 0 }?.getOrNull(minOf(at, p.typical.size - 1))
    val track = if (ov != null && ov.month == p.month && ov.everyday.onTrack != null && p.today != null) " · on track for ${MoneyFormat.whole(ov.everyday.onTrack)}" else ""
    // The sentence first (what the chart says), then the chart that shows it.
    Row(Modifier.fillMaxWidth().padding(top = 14.dp), verticalAlignment = Alignment.Bottom) {
        Amount(MoneyFormat.amount(so, Sign.NONE), MaterialTheme.typography.titleLarge.copy(fontWeight = FontWeight.SemiBold))
        Text(
            (if (p.today != null) " so far" else " in all") + track,
            style = MaterialTheme.typography.bodyMedium, color = MaterialTheme.colorScheme.onSurfaceVariant,
            modifier = Modifier.padding(start = 2.dp, bottom = 2.dp)
        )
    }
    typ?.let {
        Meta("Typical ${MoneyFormat.whole(it)} ${if (p.today != null) "by day ${p.today}" else "for the month"}", maxLines = 1)
    }
    if (none) Empty("No everyday spending in ${MoneyDashText.monthLabel(p.month)} yet.")
    else Box(Modifier.padding(top = 10.dp)) { io.github.ronganam.dana.ui.screens.money.charts.PaceChart(p, thisName, name, if (d.narrow) 190.dp else 220.dp, d.narrow) }
    val ink = MaterialTheme.colorScheme.onSurfaceVariant
    ChartLegend(
        buildList {
            add(LegendItem(MoneyPalette.line, thisName, line = true))
            if (p.typical != null) {
                add(LegendItem(ink, "Typical", dashed = true))
                add(LegendItem(MoneyPalette.line.copy(alpha = 0.25f), "Usual range"))
            }
        }
    )
    Note(
        (if (p.typical == null) "A typical month needs a whole month of history. " else "") +
            "Everyday spending only: fixed costs, yearly charges and one-offs are left out. Typical = the median of the last ${p.months} whole months."
    )
}
