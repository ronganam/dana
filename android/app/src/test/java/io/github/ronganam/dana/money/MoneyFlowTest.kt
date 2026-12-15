package io.github.ronganam.dana.money

import io.github.ronganam.dana.data.money.FlowChoice
import io.github.ronganam.dana.data.money.FlowGraph
import io.github.ronganam.dana.data.money.FlowLayout
import io.github.ronganam.dana.data.money.FlowPart
import io.github.ronganam.dana.data.money.FlowPath
import io.github.ronganam.dana.data.money.FlowZoom
import io.github.ronganam.dana.data.money.MoneyFlow
import io.github.ronganam.dana.data.money.MoneyFlowSlice
import io.github.ronganam.dana.data.money.MoneyFormat
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

/** The Flow chart (`GET flow`, `GET flow/slice`) on the server's payloads: the nodes, the dive, the filter, the layout, the zoom. */
class MoneyFlowTest {
    init { MoneyFormat.use("ILS") }

    private val flow = MoneyFlow.parse(MoneyDashFixture.web("flow"))
    private val accounts = MoneyFlow.parse(MoneyDashFixture.web("flow_accounts"))
    private val everyday = MoneyFlowSlice.parse(MoneyDashFixture.web("flow_slice"))
    private val food = MoneyFlowSlice.parse(MoneyDashFixture.web("flow_slice_group"))
    private val groceries = MoneyFlowSlice.parse(MoneyDashFixture.web("flow_slice_category"))
    private val merchant = MoneyFlowSlice.parse(MoneyDashFixture.web("flow_slice_merchant"))
    private val income = MoneyFlowSlice.parse(MoneyDashFixture.web("flow_slice_income"))

    private fun FlowGraph.node(label: String) = nodes.first { it.label == label }
    private fun FlowGraph.at(label: String) = nodes.indexOfFirst { it.label == label }

    /** What goes into and out of a node is its size, wherever there's anything on that side. */
    private fun balanced(g: FlowGraph) = g.nodes.forEachIndexed { i, n ->
        val into = g.links.filter { it.to == i }.sumOf { it.value }
        val out = g.links.filter { it.from == i }.sumOf { it.value }
        assertTrue("${n.label} in $into of ${n.size}", into == 0L || into == n.size)
        assertTrue("${n.label} out $out of ${n.size}", out == 0L || out <= n.size)
    }

    @Test fun theWholeChart() {
        val g = FlowGraph.of(flow)
        balanced(g)
        assertEquals(listOf("Income"), g.nodes.filter { it.col == 1 }.map { it.label })
        assertEquals(g.whole, g.shown)
        assertTrue(g.nodes.none { it.type == "source" })
        val wide = FlowGraph.of(flow, sources = true)
        balanced(wide)
        assertEquals(FlowPath("income", category = "salary"), wide.node("Salary").go)
        assertEquals(FlowPath("everyday", group = "food"), g.node("Food").go)
        assertEquals(FlowPath("income"), g.node("Income").go)
        assertNull(g.node("Left over").go)
        assertEquals("In ₪15,173 · spent ₪6,310 · left over ₪8,863", flow.summary())
        balanced(FlowGraph.of(accounts))
        assertEquals("a:1", FlowGraph.of(accounts).nodes.filter { it.type == "middle" }[1].slot)
    }

    @Test fun savingsPayWhatIncomeDoesNot() {
        val f = flow.copy(
            income = 100000, spent = 120000, setAside = 30000, leftOver = 0, fromSavings = 50000,
            middle = listOf(
                FlowPart("everyday", "Everyday", 80000, parts = listOf(FlowPart("food", "Food", 80000))),
                FlowPart("one_off", "One-offs", 40000, parts = listOf(FlowPart("shopping", "Shopping", 25000), FlowPart("food", "Food", 15000)))
            )
        )
        val g = FlowGraph.of(f)
        balanced(g)
        assertEquals(listOf("One-offs" to 20000L, "Set aside" to 30000L), g.links.filter { it.from == g.at("From savings") }.map { g.nodes[it.to].label to it.value })
        // Hiding a group hides it under every kind; a kind with nothing left goes too.
        val noFood = FlowGraph.of(f, setOf("group:food"))
        balanced(noFood)
        assertEquals(listOf("Shown", "One-offs", "Set aside", "Shopping"), noFood.nodes.map { it.label })
        assertEquals(55000L, noFood.shown)
        assertEquals(150000L, noFood.whole)
        assertEquals(95000L, FlowGraph.choices(f).first { it.key == "group:food" }.amount)
        assertTrue(FlowGraph.of(f, FlowGraph.choices(f).map { it.key }.toSet()).nodes.isEmpty())
        // A key of something that isn't in this period changes nothing.
        assertEquals(g, FlowGraph.of(f, setOf("group:pets")))
    }

    @Test fun dives() {
        val g = FlowGraph.of(everyday)
        balanced(g)
        assertEquals("k:everyday", g.nodes[0].slot)
        assertEquals(everyday.total, g.nodes[0].amount)
        assertEquals(FlowPath("everyday", group = "food"), g.node("Food").go)
        assertEquals(FlowPath("everyday", group = "food", category = "groceries"), g.node("Groceries").go)
        assertEquals(g.node("Food").slot, g.node("Groceries").slot)
        assertEquals(listOf("g:food", "p:p0"), FlowGraph.of(food).nodes.take(2).map { it.slot })
        val shop = FlowGraph.of(groceries).nodes[1].go!!
        assertEquals(merchant.here, shop)
        assertTrue(merchant.parts.isEmpty() && merchant.charges.isNotEmpty() && FlowGraph.of(merchant).nodes.isEmpty())
        assertEquals(FlowPath("everyday", "food"), shop.first(2))
        assertNull(shop.first(0))
        assertEquals(mapOf("part" to "everyday", "group" to "food", "category" to "groceries"), shop.first(3)!!.query)
        assertTrue(income.incoming)
        assertEquals("100% of income · ${income.count} transactions", income.line())
    }

    @Test fun foldsAndHiddenParts() {
        val s = everyday.copy(total = 1100, partsLevel = "group", parts = listOf(
            FlowPart("food", "Food", 1000, partsLevel = "category", parts = listOf(FlowPart("groceries", "Groceries", 900), FlowPart(null, "3 more", 150, drill = false))),
            FlowPart(null, "2 more merchants", 100, drill = false)
        ))
        val g = FlowGraph.of(s)
        balanced(g)
        assertEquals(FlowPath("everyday", group = "food"), g.node("3 more").go)
        assertNull(g.node("2 more merchants").go)
        assertEquals(1150L, g.nodes[0].size)
        val c = FlowGraph.choices(s)
        val less = FlowGraph.of(s, setOf(c[1].key))
        balanced(less)
        assertEquals(1000L, less.shown)
        assertEquals(1100L, less.whole)
        assertEquals(g.node("Food").slot, less.node("Food").slot)
    }

    @Test fun layout() {
        for (g in listOf(FlowGraph.of(flow), FlowGraph.of(flow, sources = true), FlowGraph.of(accounts), FlowGraph.of(everyday), FlowGraph.of(food))) {
            val l = FlowLayout(g, 300.0, 100.0, 10.0, 8.0, 34.0, 240.0)
            assertTrue(l.h >= 240)
            l.spots.groupBy { it.x }.values.forEach { col ->
                col.zipWithNext { a, b -> assertTrue("labels apart", b.mid - a.mid >= 33.9) }
                col.forEach { assertTrue("inside", it.y >= -0.01 && it.y + it.h <= l.h + 0.01 && it.x + 10 <= 200.01) }
            }
            g.links.forEachIndexed { i, k -> assertEquals(k.value * l.scale, l.ribbons[i].h, 0.001) }
            assertTrue(l.labelRoom(l.columns.last(), 2.0) > l.labelRoom(l.columns.last(), 1.0))
        }
    }

    @Test fun trace() {
        val g = FlowGraph.of(flow, sources = true)
        fun lit(label: String) = g.trace(g.at(label)).nodes.map { g.nodes[it].label }.toSet()
        assertTrue(lit("Food").containsAll(listOf("Everyday", "Income", "Salary")) && "Health" !in lit("Food"))
        assertTrue(lit("Everyday").containsAll(listOf("Food", "Health")) && "Fixed" !in lit("Everyday"))
        assertEquals(setOf("Salary", "Income"), lit("Salary"))
    }

    @Test fun zoom() {
        val z = FlowZoom(300f, 400f)
        assertEquals(z, z.pan(50f, -50f))
        val in2 = z.by(2f, 150f, 200f)
        assertEquals(FlowZoom(300f, 400f, scale = 2f, x = -150f, y = -200f), in2)
        assertEquals(150f, in2.px(150.0), 0.01f)
        assertEquals(-300f, in2.pan(-1000f, 0f).x, 0.01f)
        assertEquals(FlowZoom.MAX, z.by(100f, 0f, 0f).scale, 0.01f)
        assertEquals(z, in2.by(0.1f, 20f, 30f))
        // The last labels' room stays near its size: the far edge is the columns zoomed, then the labels.
        assertEquals(300f - (200 * 2 + 100 * 1.6f), FlowZoom(300f, 400f, right = 100f).by(2f, 0f, 0f).pan(-9999f, 0f).x, 0.01f)
    }

    @Test fun choice() {
        val c = FlowChoice(period = "this_year", month = "2026-11", by = "account")
        assertEquals(mapOf("period" to "this_year", "by" to "account"), c.query("2026-11"))
        assertEquals("another month shows that month", mapOf("period" to "2026-10", "by" to "account"), c.query("2026-10"))
        assertEquals("0.3% of income", MoneyFlow.share(3990, 1517300))
        assertEquals("", MoneyFlow.share(100, 0))
    }
}
