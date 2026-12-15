package io.github.ronganam.dana.data.money

import kotlinx.serialization.json.JsonObject
import kotlin.math.floor
import kotlin.math.max
import kotlin.math.min

// The Flow chart: where a period's money went (`GET /api/money/flow`) and a part of it opened
// (`GET /api/money/flow/slice`; server docs/money.md, "Flow chart"). The pure parts: the payloads, the
// chart's nodes and ribbons with what the user hid left out, their layout, the money through one part,
// and the zoom. The web's are `flow*` / `sankeyLayout` in money-core.js.

/** Where the Flow is: a kind's or account's key, "income" or "set_aside", then narrower. */
data class FlowPath(val part: String, val group: String? = null, val category: String? = null, val merchant: String? = null) {
    private val steps: List<Pair<String, String>>
        get() = listOfNotNull("part" to part, group?.let { "group" to it }, category?.let { "category" to it }, merchant?.let { "merchant" to it })
    val depth: Int get() = steps.size
    val query: Map<String, Any?> get() = steps.toMap()
    /** Names this place in the filter's keys. */
    val id: String get() = steps.joinToString("/") { it.second }

    fun into(level: String, key: String): FlowPath = when (level) {
        "group" -> copy(group = key)
        "category" -> copy(category = key)
        "merchant" -> copy(merchant = key)
        else -> this
    }

    /** The first [n] steps of it; null = the whole chart. */
    fun first(n: Int): FlowPath? {
        if (n <= 0) return null
        val kept = steps.take(n).toMap()
        return FlowPath(part, kept["group"], kept["category"], kept["merchant"])
    }
}

/** What the Flow shows: its period ("month" = the page's month) and split, the part opened, the keys hidden. */
data class FlowChoice(
    val period: String = "month",
    /** The page's month when [period] was picked: another month goes back to showing that month. */
    val month: String = "",
    val by: String = "kind",
    val path: FlowPath? = null,
    val hidden: Set<String> = emptySet()
) {
    fun periodFor(pageMonth: String): String = if (month == pageMonth) period else "month"

    fun query(pageMonth: String): Map<String, Any?> {
        val p = periodFor(pageMonth)
        return mapOf("period" to if (p == "month") pageMonth else p, "by" to by)
    }
}

data class FlowPart(val key: String?, val label: String, val amount: Long, val drill: Boolean = true, val partsLevel: String? = null, val parts: List<FlowPart> = emptyList())

private fun part(o: JsonObject): FlowPart = FlowPart(
    key = o.str("key"), label = o.string("label"), amount = o.long("amount") ?: 0, drill = o.flag("drill", true),
    partsLevel = o.str("parts_level"), parts = (o.arr("parts") ?: o.arr("groups")).objects { part(it) }
)

/** `GET flow`. */
data class MoneyFlow(
    val by: String, val label: String, val inProgress: Boolean,
    val income: Long, val spent: Long, val setAside: Long, val leftOver: Long, val fromSavings: Long,
    val sources: List<FlowPart>,
    /** The kinds or accounts, each with its groups. */
    val middle: List<FlowPart>
) {
    val empty: Boolean get() = income == 0L && spent == 0L && setAside == 0L

    /** "In ₪15,173 · spent ₪6,310 · left over ₪8,863". */
    fun summary(): String = listOfNotNull(
        "In ${MoneyFormat.whole(income)}", "spent ${MoneyFormat.whole(spent)}",
        if (setAside > 0) "set aside ${MoneyFormat.whole(setAside)}" else null,
        if (fromSavings > 0) "${MoneyFormat.whole(fromSavings)} from savings" else "left over ${MoneyFormat.whole(leftOver)}"
    ).joinToString(" · ")

    companion object {
        fun parse(o: JsonObject) = MoneyFlow(
            by = o.string("by", "kind"), label = o.obj("period")?.string("label").orEmpty(), inProgress = o.obj("period")?.flag("in_progress") == true,
            income = o.long("income") ?: 0, spent = o.long("spent") ?: 0, setAside = o.long("set_aside") ?: 0,
            leftOver = o.long("left_over") ?: 0, fromSavings = o.long("from_savings") ?: 0,
            sources = o.arr("sources").objects { part(it) }, middle = o.arr("middle").objects { part(it) }
        )

        /** "42% of income", "" without income. */
        fun share(amount: Long, income: Long): String {
            if (income <= 0) return ""
            val p = amount.toDouble() / income * 100
            val n = if (p < 1) String.format(java.util.Locale.US, "%.1f", p).removeSuffix(".0") else floor(p + 0.5).toLong().toString()
            return "$n% of income"
        }
    }
}

/** `GET flow/slice`: a part of the Flow, its parts and theirs, its charges. */
data class MoneyFlowSlice(
    val by: String, val label: String, val inProgress: Boolean, val path: List<ExploreCrumb>, val level: String,
    val total: Long, val takenOff: Long, val income: Long, val count: Int,
    val partsLevel: String?, val parts: List<FlowPart>, val charges: List<ExploreCharge>
) {
    val here: FlowPath
        get() = path.associate { it.level to it.key }.let { FlowPath(it["part"].orEmpty(), it["group"], it["category"], it["merchant"]) }
    val incoming: Boolean get() = path.firstOrNull()?.key == "income"

    /** "10% of income · 12 transactions · after ₪50 of refunds". */
    fun line(): String = listOfNotNull(
        MoneyFlow.share(total, income).ifEmpty { null },
        if (count > 0) "$count transaction${if (count == 1) "" else "s"}" else null,
        if (takenOff > 0) "after ${MoneyFormat.whole(takenOff)} ${if (incoming || path.firstOrNull()?.key == "set_aside") "taken back" else "of refunds"}" else null
    ).joinToString(" · ")

    companion object {
        fun parse(o: JsonObject) = MoneyFlowSlice(
            by = o.string("by", "kind"), label = o.obj("period")?.string("label").orEmpty(), inProgress = o.obj("period")?.flag("in_progress") == true,
            path = o.arr("path").objects { ExploreCrumb(it.string("level"), it.string("key"), it.string("label")) },
            level = o.string("level"), total = o.long("total") ?: 0, takenOff = o.long("taken_off") ?: 0, income = o.long("income") ?: 0,
            count = o.intValue("count"), partsLevel = o.str("parts_level"), parts = o.arr("parts").objects { part(it) },
            charges = ExploreCharge.list(o)
        )
    }
}

/**
 * The chart as nodes in columns and the ribbons between them, before it has a size. [shown] is the money
 * drawn and [whole] what there is: they differ while something is hidden.
 */
data class FlowGraph(val nodes: List<Node>, val links: List<Link>, val shown: Long, val whole: Long) {

    /**
     * [slot] names its colour (`MoneyPalette.flowSlot`), [go] is what a tap opens, [hide] its key in the
     * filter (null = it can't be hidden), [size] the height it needs when its parts add up to more.
     */
    data class Node(
        val col: Int, val type: String, val label: String, val amount: Long, val slot: String,
        val go: FlowPath? = null, val hide: String? = null, val size: Long = amount, val parent: String? = null
    )

    data class Link(val from: Int, val to: Int, val value: Long)

    /** A line of the filter: what can be hidden, under its [heading]. */
    data class Choice(val heading: String, val key: String, val label: String, val amount: Long, val slot: String)

    /** Indexes of the nodes and links the money through one node passes. */
    data class Trace(val nodes: Set<Int>, val links: Set<Int>)

    /** The money of node [i], from where it came to where it went; an income source stops at Income, where money mixes. */
    fun trace(i: Int): Trace {
        val ns = mutableSetOf<Int>()
        val ls = mutableSetOf<Int>()
        val source = nodes[i].type == "source"
        fun walk(n: Int, down: Boolean) {
            ns += n
            if (down && source && nodes[n].type == "income") return
            links.forEachIndexed { j, l -> if ((if (down) l.from else l.to) == n) { ls += j; walk(if (down) l.to else l.from, down) } }
        }
        walk(i, false)
        walk(i, true)
        return Trace(ns, ls)
    }

    companion object {
        private fun series(key: String?) = "g:" + MoneyDashGeometry.seriesOf(if (key == "uncategorized") null else key)
        private fun midSlot(f: MoneyFlow, i: Int, key: String?) = if (f.by == "account") "a:$i" else "k:$key"

        private fun mids(f: MoneyFlow) = f.middle.filter { it.amount > 0 }

        /** What the whole chart's filter lists: the kinds or accounts (with set aside and left over), then the groups. */
        fun choices(f: MoneyFlow): List<Choice> {
            val head = if (f.by == "account") "Cards and accounts" else "Kinds"
            val groups = linkedMapOf<String, FlowPart>()
            mids(f).flatMap { it.parts }.filter { it.amount > 0 && it.key != null }.forEach { g ->
                groups[g.key!!] = g.copy(amount = g.amount + (groups[g.key]?.amount ?: 0))
            }
            return mids(f).mapIndexed { i, m -> Choice(head, "part:${m.key}", m.label, m.amount, midSlot(f, i, m.key)) } +
                listOfNotNull(
                    Choice(head, "part:set_aside", "Set aside", f.setAside, "k:set_aside").takeIf { f.setAside > 0 },
                    Choice(head, "part:left_over", "Left over", f.leftOver, "left").takeIf { f.leftOver > 0 }
                ) + groups.values.sortedByDescending { it.amount }.map { Choice("Groups", "group:${it.key}", it.label, it.amount, series(it.key)) }
        }

        /**
         * The whole chart: the income sources (only with [sources], a wide screen) → Income, with From savings
         * under it → the kinds or accounts, Set aside and Left over → their groups. Income pays the parts in
         * order. With something [hidden] there's no saying which money paid the rest, so one node, Shown,
         * stands for what is drawn.
         */
        fun of(f: MoneyFlow, hidden: Set<String> = emptySet(), sources: Boolean = false): FlowGraph {
            val nodes = mutableListOf<Node>()
            val links = mutableListOf<Link>()
            fun add(n: Node): Int { nodes += n; return nodes.size - 1 }
            fun link(a: Int, b: Int, v: Long) { if (v > 0) links += Link(a, b, v) }
            val mids = mids(f).mapIndexed { i, m -> i to m }.filter { "part:${it.second.key}" !in hidden }
                .map { (i, m) -> Triple(i, m, m.parts.filter { it.amount > 0 && "group:${it.key}" !in hidden }) }.filter { it.third.isNotEmpty() }
            val aside = f.setAside.takeIf { it > 0 && "part:set_aside" !in hidden }
            val left = f.leftOver.takeIf { it > 0 && "part:left_over" !in hidden }
            val whole = f.middle.sumOf { max(0L, it.amount) } + f.setAside + f.leftOver
            val shown = mids.sumOf { t -> t.third.sumOf { it.amount } } + (aside ?: 0) + (left ?: 0)
            val filtered = choices(f).any { it.key in hidden }
            if (shown == 0L) return FlowGraph(emptyList(), emptyList(), 0, whole)

            var hub = -1
            var savings = -1
            if (filtered) hub = add(Node(1, "shown", "Shown", shown, "shown"))
            else {
                if (f.income > 0) {
                    val srcs = if (sources) f.sources.filter { it.amount > 0 }.map { s ->
                        add(Node(0, "source", s.label, s.amount, "k:income", if (s.key == "other") FlowPath("income") else FlowPath("income", category = s.key))) to s.amount
                    } else emptyList()
                    hub = add(Node(1, "income", "Income", f.income, "k:income", FlowPath("income")))
                    srcs.forEach { (i, v) -> link(i, hub, v) }
                }
                if (f.fromSavings > 0) savings = add(Node(1, "savings", "From savings", f.fromSavings, "savings"))
            }
            var purse = if (filtered) shown else f.income
            fun pay(to: Int, amount: Long) {
                val a = if (hub >= 0) min(purse, amount) else 0
                if (a > 0) link(hub, to, a)
                purse -= a
                if (savings >= 0) link(savings, to, amount - a)
            }
            val at = mids.map { (i, m, groups) ->
                val amount = groups.sumOf { it.amount }
                add(Node(2, "middle", m.label, amount, midSlot(f, i, m.key), FlowPath(m.key.orEmpty()), "part:${m.key}")).also { pay(it, amount) }
            }
            aside?.let { pay(add(Node(2, "aside", "Set aside", it, "k:set_aside", FlowPath("set_aside"), "part:set_aside")), it) }
            left?.let { pay(add(Node(2, "left", "Left over", it, "left", null, "part:left_over")), it) }
            mids.forEachIndexed { j, (_, m, groups) ->
                groups.forEach { g ->
                    link(at[j], add(Node(3, "group", g.label, g.amount, series(g.key), FlowPath(m.key.orEmpty(), group = g.key), "group:${g.key}", parent = m.label)), g.amount)
                }
            }
            return FlowGraph(nodes, links, shown, whole)
        }

        private fun slotOf(s: MoneyFlowSlice, p: FlowPart, i: Int) = when {
            s.partsLevel == "group" -> series(p.key)
            p.key == null || i > 5 -> "p:rest"
            else -> "p:p$i"
        }

        private fun hideKey(s: MoneyFlowSlice, p: FlowPart) = "${s.here.id}|${p.key ?: "rest"}"

        private fun rootSlot(s: MoneyFlowSlice, f: MoneyFlow?): String {
            val part = s.path.firstOrNull()?.key
            val group = s.path.firstOrNull { it.level == "group" }
            return when {
                part == "income" || part == "set_aside" -> "k:$part"
                group != null -> series(group.key)
                s.by != "account" -> "k:$part"
                else -> "a:${max(0, f?.let { mids(it) }.orEmpty().indexOfFirst { it.key == part })}"
            }
        }

        fun choices(s: MoneyFlowSlice): List<Choice> {
            val head = when (s.partsLevel) { "group" -> "Groups"; "category" -> "Categories"; else -> "Merchants" }
            return s.parts.mapIndexedNotNull { i, p -> if (p.amount > 0) Choice(head, hideKey(s, p), p.label, p.amount, slotOf(s, p, i)) else null }
        }

        /** An opened part → its parts → theirs, the [hidden] ones left out; [f] colours an account. A part's fold ("3 more") opens the part. */
        fun of(s: MoneyFlowSlice, hidden: Set<String> = emptySet(), f: MoneyFlow? = null): FlowGraph {
            val all = s.parts.mapIndexed { i, p -> i to p }.filter { it.second.amount > 0 }
            val kept = all.filter { hideKey(s, it.second) !in hidden }
            val whole = s.total
            if (kept.isEmpty()) return FlowGraph(emptyList(), emptyList(), 0, whole)
            val shown = if (kept.size == all.size) s.total else kept.sumOf { it.second.amount }
            val sizes = kept.map { (_, p) -> max(p.amount, p.parts.sumOf { max(0L, it.amount) }) }
            val nodes = mutableListOf(Node(0, "root", s.path.lastOrNull()?.label.orEmpty(), shown, rootSlot(s, f), size = sizes.sum()))
            val links = mutableListOf<Link>()
            kept.forEachIndexed { j, (i, p) ->
                val go = if (p.drill && p.key != null && s.partsLevel != null) s.here.into(s.partsLevel, p.key) else null
                nodes += Node(1, "part", p.label, p.amount, slotOf(s, p, i), go, hideKey(s, p), sizes[j])
                val at = nodes.size - 1
                links += Link(0, at, sizes[j])
                p.parts.filter { it.amount > 0 }.forEach { x ->
                    val to = if (x.drill && x.key != null && p.partsLevel != null) go?.into(p.partsLevel, x.key) else go
                    nodes += Node(2, "sub", x.label, x.amount, slotOf(s, p, i), to, parent = p.label)
                    links += Link(at, nodes.size - 1, x.amount)
                }
            }
            return FlowGraph(nodes, links, shown, whole)
        }
    }
}

/**
 * A [FlowGraph] laid out in [w] (px): every bar as tall as its money on one scale, with at least a label's
 * height to itself, so the chart grows to its fullest column. Labels go at a bar's right; [right] is the
 * room kept for the last column's.
 */
class FlowLayout(val graph: FlowGraph, val w: Double, val right: Double, val bar: Double, gap: Double, label: Double, base: Double) {
    data class Spot(val x: Double, val y: Double, val h: Double) { val mid get() = y + h / 2 }
    data class Ribbon(val x0: Double, val y0: Double, val x1: Double, val y1: Double, val h: Double)

    val h: Double
    val scale: Double
    val spots: List<Spot>
    val ribbons: List<Ribbon>
    /** The columns' x, left to right. */
    val columns: List<Double>

    init {
        val cols = graph.nodes.indices.groupBy { graph.nodes[it].col }.toSortedMap().values.toList()
        fun total(c: List<Int>) = c.sumOf { graph.nodes[it].size }.toDouble()
        scale = if (cols.isEmpty()) 0.0 else max(cols.minOf { (base - gap * (it.size - 1)) / total(it) }, base / 2 / cols.maxOf { total(it) })
        fun slot(i: Int) = max(graph.nodes[i].size * scale + gap, label)
        h = max(base, cols.maxOfOrNull { c -> c.sumOf { slot(it) } } ?: 0.0)
        columns = cols.indices.map { if (cols.size > 1) it.toDouble() / (cols.size - 1) * (w - right - bar) else 0.0 }
        val at = arrayOfNulls<Spot>(graph.nodes.size)
        cols.forEachIndexed { ci, c ->
            var y = (h - c.sumOf { slot(it) }) / 2
            c.forEach { i ->
                val bh = max(1.0, graph.nodes[i].size * scale)
                at[i] = Spot(columns[ci], y + (slot(i) - bh) / 2, bh)
                y += slot(i)
            }
        }
        spots = at.map { it!! }
        val out = DoubleArray(spots.size)
        val inn = DoubleArray(spots.size)
        ribbons = graph.links.map { l ->
            val a = spots[l.from]; val b = spots[l.to]; val th = l.value * scale
            Ribbon(a.x + bar, a.y + out[l.from], b.x, b.y + inn[l.to], th).also { out[l.from] += th; inn[l.to] += th }
        }
    }

    /** The width a label of column x has before the next column (the last one's to the edge), at a zoom. */
    fun labelRoom(x: Double, zoom: Double): Double =
        (columns.firstOrNull { it > x }?.let { (it - x) * zoom } ?: (bar + right * FlowZoom.labels(zoom.toFloat()))) - bar
}

/**
 * A pinch zoom of a [w] × [h] view: content × [scale] moved by ([x], [y]), never past its edges. The room
 * at its [right] for the last labels grows only a little: text keeps its size.
 */
data class FlowZoom(val w: Float, val h: Float, val right: Float = 0f, val scale: Float = 1f, val x: Float = 0f, val y: Float = 0f) {
    private fun at(s: Float, nx: Float, ny: Float): FlowZoom {
        val wide = (w - right) * s + right * labels(s)
        return copy(scale = s, x = nx.coerceIn(w - wide, 0f), y = ny.coerceIn(h - h * s, 0f))
    }

    /** Zoomed by [f] with the point ([cx], [cy]) staying under the fingers. */
    fun by(f: Float, cx: Float, cy: Float): FlowZoom {
        val s = (scale * f).coerceIn(1f, MAX)
        val r = s / scale
        return at(s, cx - (cx - x) * r, cy - (cy - y) * r)
    }

    fun pan(dx: Float, dy: Float): FlowZoom = at(scale, x + dx, y + dy)
    fun px(v: Double): Float = (v * scale + x).toFloat()
    fun py(v: Double): Float = (v * scale + y).toFloat()

    companion object {
        const val MAX = 6f
        /** How much the last labels' room grows at a zoom. */
        fun labels(scale: Float): Float = min(scale, 1.6f)
    }
}
