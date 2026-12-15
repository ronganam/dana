package io.github.ronganam.dana.money

import io.github.ronganam.dana.data.money.ExplorePath
import io.github.ronganam.dana.data.money.MoneyDashGeometry
import io.github.ronganam.dana.data.money.MoneyDashGeometry.Box
import io.github.ronganam.dana.data.money.MoneyExplore
import io.github.ronganam.dana.data.money.MoneyFormat
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

/** Spending's explorer (`GET explore`) on the server's payloads: the path, the drill, the bars, the words (the web's `explore*`). */
class MoneyExploreTest {
    init { MoneyFormat.use("ILS") }

    private val all = MoneyExplore.parse(MoneyDashFixture.web("explore"))
    private val group = MoneyExplore.parse(MoneyDashFixture.web("explore_group"))
    private val category = MoneyExplore.parse(MoneyDashFixture.web("explore_category"))
    private val merchant = MoneyExplore.parse(MoneyDashFixture.web("explore_merchant"))

    @Test fun parses() {
        assertEquals("all", all.level)
        assertEquals("group", all.partsLevel)
        assertEquals(12, all.months.size)
        assertEquals(all.total, all.parts.sumOf { it.total })
        assertEquals(listOf("Food", "Groceries"), category.path.map { it.label })
        assertEquals("merchant", merchant.level)
        assertTrue(merchant.parts.isEmpty())
        assertEquals(merchant.total, -merchant.charges.sumOf { it.amount })
    }

    @Test fun drillsAndGoesUp() {
        assertEquals(ExplorePath(group = "food"), all.drill("food"))
        assertEquals(ExplorePath(group = "food", category = "groceries"), group.drill("groceries"))
        val key = category.parts[0].key!!
        assertEquals(ExplorePath(group = "food", category = "groceries", merchant = key), category.drill(key))
        assertEquals(ExplorePath(), merchant.up(-1))
        assertEquals(ExplorePath(group = "food"), merchant.up(0))
        assertEquals("groceries", merchant.up(1).focus)
        assertEquals(mapOf("month" to "2026-11", "mode" to "everything", "group" to "food"), ExplorePath(group = "food").query("2026-11", true))
    }

    @Test fun followsTheFocus() {
        val groupOf = mapOf("groceries" to "food", "food" to "food", "housing" to "housing")
        assertEquals(ExplorePath(group = "food", category = "groceries"), MoneyExplore.focusPath("groceries") { groupOf[it] })
        assertEquals(ExplorePath(group = "housing"), MoneyExplore.focusPath("housing") { groupOf[it] })
        assertEquals(ExplorePath(group = "uncategorized"), MoneyExplore.focusPath("uncategorized") { groupOf[it] })
        assertEquals(ExplorePath(), MoneyExplore.focusPath(null) { groupOf[it] })
    }

    @Test fun bars() {
        assertTrue("food" in all.slots)
        assertEquals("p0", group.slots[0])
        val m = group.asMonths()
        assertEquals(12, m.months.size)
        assertEquals(group.parts[0].label, m.groups[0].label)
        m.months.forEach { mo -> assertEquals(mo.total, mo.groups.values.filter { it > 0 }.sum()) }
        val geo = MoneyDashGeometry.months(m, Box(640.0, 180.0, 46.0, 6.0, 8.0, 22.0), series = group.slots)
        assertEquals(group.parts.size, geo.bars[11].segments.size)
        assertEquals(listOf("food"), merchant.slots)
        assertEquals(merchant.series[10], merchant.asMonths().months[10].total)
    }

    @Test fun words() {
        assertEquals("", group.vsTypical())
        assertEquals("up 50% on a typical ₪100", group.copy(total = 15000, typical = 10000, inProgress = false).vsTypical())
        assertEquals("so far down 50% on a typical ₪100", group.copy(total = 5000, typical = 10000, inProgress = true).vsTypical())
        assertEquals("about usual", group.copy(total = 10100, typical = 10000, inProgress = false).vsTypical())
    }
}
