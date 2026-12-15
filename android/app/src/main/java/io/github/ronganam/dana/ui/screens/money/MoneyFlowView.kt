package io.github.ronganam.dana.ui.screens.money

import androidx.compose.foundation.ExperimentalFoundationApi
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.relocation.BringIntoViewRequester
import androidx.compose.foundation.relocation.bringIntoViewRequester
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.selection.toggleable
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.ArrowDropDown
import androidx.compose.material.icons.filled.Check
import androidx.compose.material.icons.outlined.Add
import androidx.compose.material.icons.outlined.Remove
import androidx.compose.material.icons.outlined.Tune
import androidx.compose.material3.Checkbox
import androidx.compose.material3.DropdownMenu
import androidx.compose.material3.DropdownMenuItem
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.ModalBottomSheet
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.material3.rememberModalBottomSheetState
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.semantics.selected
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import io.github.ronganam.dana.data.money.FlowChoice
import io.github.ronganam.dana.data.money.FlowGraph
import io.github.ronganam.dana.data.money.FlowLayout
import io.github.ronganam.dana.data.money.FlowPath
import io.github.ronganam.dana.data.money.FlowZoom
import io.github.ronganam.dana.data.money.MoneyDashText
import io.github.ronganam.dana.data.money.MoneyFlow
import io.github.ronganam.dana.data.money.MoneyFlowSlice
import io.github.ronganam.dana.data.money.MoneyFormat
import io.github.ronganam.dana.ui.screens.money.charts.FlowChart
import io.github.ronganam.dana.ui.screens.money.charts.MoneyPalette
import io.github.ronganam.dana.ui.screens.money.charts.flowSizes

// Spending's Flow: where a period's money went, as a Sankey. A tap opens a part (its parts, their
// parts, its charges), a hold lights a part's money and offers to hide it, two fingers zoom, and the
// filter picks what is drawn. `FlowChoice` (money.dash.flow) is its state.

@Composable
internal fun FlowSection(d: Dash, tax: Taxonomy, payday: Boolean) {
    val choice by d.dash.flow.collectAsState()
    val revision by d.money.revision.collectAsState()
    val period = choice.periodFor(d.month)
    LaunchedEffect(d.month, revision, period, choice.by) { d.dash.loadNames(listOf("flow"), d.month) }
    LaunchedEffect(d.month, revision, period, choice.by, choice.path) { if (choice.path != null) d.dash.loadNames(listOf("flowslice"), d.month) }
    val f = d.parsed("flow") { MoneyFlow.parse(it) }
    val s = choice.path?.let { d.parsed("flowslice") { o -> MoneyFlowSlice.parse(o) } }
    val ready = f != null && (choice.path == null || s != null)
    val choices = remember(f, s, choice.path) {
        when { choice.path != null -> s?.let { FlowGraph.choices(it) }; else -> f?.let { FlowGraph.choices(it) } }.orEmpty()
    }
    val off = choices.count { it.key in choice.hidden }
    var filter by remember { mutableStateOf(false) }
    val open: (FlowPath?) -> Unit = { p -> d.dash.setFlow { it.copy(path = p) } }

    SectionTitle("Flow") {
        TextButton(onClick = { filter = true }) {
            Icon(Icons.Outlined.Tune, contentDescription = null, modifier = Modifier.size(18.dp))
            Text(if (off > 0) "Filter · $off hidden" else "Filter", Modifier.padding(start = 6.dp))
        }
    }
    DashGroup {
        choice.path?.let { p ->
            CrumbTrail("All money", s?.path?.map { it.label } ?: pendingCrumbs(p, f, tax)) { i -> open(p.first(i + 1)) }
        }
        // What the chart last measured: a part that loads keeps the page where it is.
        var tall by remember { mutableStateOf(280.dp) }
        PeriodPicker(d, choice, period, payday)
        when {
            !ready -> SkelChart(tall)
            s != null -> {
                Amount(MoneyFormat.whole(s.total), MaterialTheme.typography.headlineSmall.copy(fontWeight = FontWeight.SemiBold))
                if (s.line().isNotEmpty()) Meta(s.line(), maxLines = 2)
                when {
                    s.count == 0 -> Empty("Nothing ${if (s.incoming) "came in from" else "went to"} ${s.path.lastOrNull()?.label} in ${s.label}${if (s.inProgress) " yet" else ""}.")
                    s.parts.isNotEmpty() -> FlowBody(
                        d, remember(s, choice.hidden, f) { FlowGraph.of(s, choice.hidden, f) }, "${choice.path?.id} $period ${choice.by}", choices.size, off, s.income,
                        "Where ${s.path.lastOrNull()?.label} went: ${MoneyFormat.whole(s.total)}", { tall = it }, { open(choice.path?.first(choice.path!!.depth - 1)) }, open
                    ) { d.dash.setFlow { c -> c.copy(hidden = c.hidden - choices.map { it.key }.toSet()) } }
                    else -> Spacer(Modifier.height(16.dp))
                }
            }
            f!!.empty -> Empty("Nothing came in or went out in ${f.label}${if (f.inProgress) " yet" else ""}.")
            else -> {
                Meta(f.summary(), maxLines = 2)
                FlowBody(
                    d, remember(f, choice.hidden, d.narrow) { FlowGraph.of(f, choice.hidden, sources = !d.narrow) }, "$period ${choice.by}", choices.size, off, f.income,
                    "Where the money went: ${f.summary()}", { tall = it }, {}, open
                ) { d.dash.setFlow { c -> c.copy(hidden = c.hidden - choices.map { it.key }.toSet()) } }
            }
        }
    }
    if (s != null && s.charges.isNotEmpty()) {
        val word = if (s.incoming) "payments" else "charges"
        Spacer(Modifier.height(28.dp))
        ChargeRows(d, if (s.level == "merchant") word.replaceFirstChar { it.uppercase() } else "Biggest $word", s.charges, s.level == "merchant")
    }
    if (filter) FlowFilter(choice, choices, onDismiss = { filter = false }) { d.dash.setFlow(it) }
}

/** The path's names while its slice loads. */
private fun pendingCrumbs(p: FlowPath, f: MoneyFlow?, tax: Taxonomy): List<String> = listOfNotNull(
    when (p.part) { "income" -> "Income"; "set_aside" -> "Set aside"; else -> f?.middle?.firstOrNull { it.key == p.part }?.label ?: "…" },
    p.group?.let { tax.label(it) }, p.category?.let { tax.label(it) }, p.merchant?.let { "…" }
)

/** The chart with its zoom, the part held and what is hidden. [at] names the chart: another one starts unzoomed. */
@Composable
private fun FlowBody(
    d: Dash, graph: FlowGraph, at: String, choices: Int, off: Int, income: Long, description: String,
    onHeight: (androidx.compose.ui.unit.Dp) -> Unit, onUp: () -> Unit, onOpen: (FlowPath) -> Unit, onShowAll: () -> Unit
) {
    if (off > 0) Row(verticalAlignment = Alignment.CenterVertically) {
        Meta("Showing ${MoneyFormat.whole(graph.shown)} of ${MoneyFormat.whole(graph.whole)}", Modifier.weight(1f), maxLines = 1)
        TextButton(onClick = onShowAll) { Text("Show all") }
    }
    if (graph.nodes.isEmpty()) { Empty("Everything here is hidden."); return }
    var held by remember(graph) { mutableStateOf<Int?>(null) }
    val sizes = flowSizes(d.narrow)
    BoxWithConstraints(Modifier.fillMaxWidth().padding(top = 8.dp)) {
        val w = constraints.maxWidth
        val layout = remember(graph, w, sizes) { FlowLayout(graph, w.toDouble(), sizes.right, sizes.bar, sizes.gap, sizes.label, sizes.base) }
        val whole = FlowZoom(w.toFloat(), layout.h.toFloat(), layout.right.toFloat())
        var zoom by remember(at, graph, w) { mutableStateOf(whole) }
        val density = androidx.compose.ui.platform.LocalDensity.current
        LaunchedEffect(layout.h) { onHeight(with(density) { layout.h.toFloat().toDp() } + 60.dp) }
        Column {
            FlowChart(
                layout, zoom, held, description, onZoom = { zoom = it },
                onTap = { i ->
                    val n = graph.nodes.getOrNull(i)
                    when {
                        n == null -> held = null
                        n.type == "root" -> onUp()
                        n.go != null -> onOpen(n.go)
                        else -> held = i
                    }
                },
                onHold = { held = it.takeIf { i -> i >= 0 } }
            )
            held?.let { graph.nodes.getOrNull(it) }?.let { n ->
                HeldPart(
                    n, income,
                    onHide = if (n.hide != null && choices > 1) ({ d.dash.setFlow { c -> c.copy(hidden = c.hidden + n.hide) } }) else null,
                    onOpen = if (n.go != null) ({ onOpen(n.go) }) else null
                )
            }
            Row(Modifier.fillMaxWidth().heightIn(min = 48.dp).padding(vertical = 4.dp), verticalAlignment = Alignment.CenterVertically) {
                Text(
                    "Tap to open, hold for more, pinch to zoom", Modifier.weight(1f),
                    style = MaterialTheme.typography.bodyMedium, color = MaterialTheme.colorScheme.onSurfaceVariant
                )
                if (zoom.scale > 1f) TextButton(onClick = { zoom = whole }) { Text("Fit") }
                IconButton(onClick = { zoom = zoom.by(1 / 1.5f, zoom.w / 2, zoom.h / 2) }, enabled = zoom.scale > 1f) { Icon(Icons.Outlined.Remove, "Zoom out") }
                IconButton(onClick = { zoom = zoom.by(1.5f, zoom.w / 2, zoom.h / 2) }, enabled = zoom.scale < FlowZoom.MAX) { Icon(Icons.Outlined.Add, "Zoom in") }
            }
        }
    }
}

/** The part held: what it is, with Hide and Open; it scrolls itself into view. */
@OptIn(ExperimentalFoundationApi::class)
@Composable
private fun HeldPart(n: FlowGraph.Node, income: Long, onHide: (() -> Unit)?, onOpen: (() -> Unit)?) {
    val view = remember { BringIntoViewRequester() }
    LaunchedEffect(n) { view.bringIntoView() }
    Row(Modifier.fillMaxWidth().bringIntoViewRequester(view).heightIn(min = 64.dp).padding(vertical = 8.dp), verticalAlignment = Alignment.CenterVertically) {
        Column(Modifier.weight(1f).padding(end = 8.dp)) {
            Name(n.label)
            Meta(listOfNotNull(MoneyFormat.whole(n.amount), MoneyFlow.share(n.amount, income).ifEmpty { null }, n.parent).joinToString(" · "), maxLines = 2)
        }
        if (onHide != null) TextButton(onClick = onHide) { Text("Hide") }
        if (onOpen != null) TextButton(onClick = onOpen) { Text("Open") }
    }
}

/** The period: the page's month, the pay cycles (with a payday), this and last year. */
@Composable
private fun PeriodPicker(d: Dash, choice: FlowChoice, period: String, payday: Boolean) {
    var open by remember { mutableStateOf(false) }
    val options = listOfNotNull(
        "month" to MoneyDashText.monthLabel(d.month), if (payday) "this_pay_cycle" to "This pay cycle" else null,
        if (payday) "last_pay_cycle" to "Last pay cycle" else null, "this_year" to "This year", "last_year" to "Last year"
    )
    Box {
        TextButton(onClick = { open = true }, contentPadding = PaddingValues(start = 0.dp, end = 8.dp)) {
            Text(options.firstOrNull { it.first == period }?.second ?: options[0].second)
            Icon(Icons.Filled.ArrowDropDown, contentDescription = "Change the period")
        }
        DropdownMenu(open, { open = false }, shape = RoundedCornerShape(16.dp), containerColor = MaterialTheme.colorScheme.surfaceContainerHigh) {
            options.forEach { (k, label) ->
                DropdownMenuItem(
                    text = { Text(label) },
                    onClick = { open = false; d.dash.setFlow { it.copy(period = k, month = d.month) } },
                    trailingIcon = if (k == period) ({ Icon(Icons.Filled.Check, contentDescription = "Current", tint = MaterialTheme.colorScheme.primary) }) else null,
                    modifier = Modifier.semantics { selected = k == period }
                )
            }
        }
    }
}

/** The filter: the split, and what of this chart is drawn. Changes show behind it at once. */
@OptIn(ExperimentalMaterial3Api::class)
@Composable
private fun FlowFilter(choice: FlowChoice, now: List<FlowGraph.Choice>, onDismiss: () -> Unit, set: ((FlowChoice) -> FlowChoice) -> Unit) {
    // Another split loads its parts: the list stays until they come, so the sheet keeps its height.
    var choices by remember { mutableStateOf(now) }
    if (now.isNotEmpty() && now != choices) choices = now
    val tallest = (androidx.compose.ui.platform.LocalConfiguration.current.screenHeightDp * 0.6f).dp
    ModalBottomSheet(onDismissRequest = onDismiss, sheetState = rememberModalBottomSheetState(skipPartiallyExpanded = true), containerColor = MaterialTheme.colorScheme.surfaceContainerLow) {
        Column(Modifier.fillMaxWidth().heightIn(max = tallest).verticalScroll(rememberScrollState()).padding(horizontal = 20.dp).padding(bottom = 24.dp)) {
            Row(Modifier.fillMaxWidth().heightIn(min = 48.dp), verticalAlignment = Alignment.CenterVertically) {
                Text("Filter the flow", Modifier.weight(1f), style = MaterialTheme.typography.titleLarge, color = MaterialTheme.colorScheme.onSurface)
                if (choices.any { it.key in choice.hidden }) TextButton(onClick = { set { c -> c.copy(hidden = c.hidden - choices.map { it.key }.toSet()) } }) { Text("Show all") }
            }
            Spacer(Modifier.height(8.dp))
            // Another split has other parts: the chart starts from its top again.
            DashSwitch(listOf("kind" to "By kind", "account" to "By account"), choice.by) { by -> set { if (it.by == by) it else it.copy(by = by, path = null) } }
            choices.groupBy { it.heading }.forEach { (head, list) ->
                Text(head, Modifier.padding(top = 20.dp, bottom = 4.dp), style = MaterialTheme.typography.titleSmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
                list.forEach { c ->
                    val on = c.key !in choice.hidden
                    Row(
                        Modifier
                            .fillMaxWidth()
                            .toggleable(on, role = Role.Checkbox) { show -> set { it.copy(hidden = if (show) it.hidden - c.key else it.hidden + c.key) } }
                            .heightIn(min = 48.dp),
                        verticalAlignment = Alignment.CenterVertically
                    ) {
                        Checkbox(on, onCheckedChange = null)
                        Box(Modifier.padding(start = 12.dp).size(10.dp).background(MoneyPalette.flowSlot(c.slot), RoundedCornerShape(3.dp)))
                        Name(c.label, Modifier.weight(1f).padding(horizontal = 10.dp), MaterialTheme.typography.bodyLarge)
                        Amount(MoneyFormat.whole(c.amount), MaterialTheme.typography.bodyLarge)
                    }
                }
            }
        }
    }
}
