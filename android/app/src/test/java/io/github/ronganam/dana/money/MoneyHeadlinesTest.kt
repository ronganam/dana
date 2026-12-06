package io.github.ronganam.dana.money

import io.github.ronganam.dana.data.money.jsonObjectOf
import io.github.ronganam.dana.data.money.obj
import io.github.ronganam.dana.data.money.string
import io.github.ronganam.dana.data.money.MoneyDashText
import io.github.ronganam.dana.data.money.MoneyFormat
import io.github.ronganam.dana.data.money.MoneyLedger
import io.github.ronganam.dana.data.money.MoneyOverview
import io.github.ronganam.dana.data.money.MoneySave
import io.github.ronganam.dana.data.money.SavingsOverview
import io.github.ronganam.dana.data.money.TrendLine
import io.github.ronganam.dana.data.money.Txn
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test
import java.time.LocalDate

/**
 * The redesigned Money views' words (android docs/money.md): Overview's one
 * headline and its "Where it went" bars, Save's headline and a saving's facts
 * line, and the accounts Transactions shows that no login covers. Synthetic
 * data only (the shared fixtures and made-up rows).
 */
class MoneyHeadlinesTest {
    init { MoneyFormat.use("ILS") }  // the fixtures' user pays in shekels

    private val ov = MoneyOverview.parse(MoneyDashFixture.web("overview"))
    private val past = MoneyOverview.parse(MoneyDashFixture.web("overview_past"))

    @Test fun overviewHeadlineSaysTheNetOnce() {
        val h = MoneyDashText.headline(ov)
        assertEquals(ov.net, h.value)
        assertTrue(h.line, h.line.startsWith("Net so far in "))
        assertTrue(h.line, h.line.contains("earned ₪15,000, spent ₪4,777"))
        assertTrue(MoneyDashText.headline(past).line.startsWith("Net in "))
        assertTrue(MoneyDashText.headline(ov.copy(incomeMonth = 0, net = -10000)).line.contains("no income yet, spent ₪100"))
    }

    private fun line(key: String, total: Long) = TrendLine(key, key.replaceFirstChar { it.uppercaseChar() }, total, 0, null, emptyList())

    @Test fun whereItWentBarsEncodeTheAmount() {
        val w = MoneyDashText.whereItWent(listOf(line("home", 50000), line("food", 100000), line("none", 0), line("fun", 25000)), limit = 2)
        assertEquals(listOf("food", "home"), w.bars.map { it.key })
        assertEquals(listOf(1f, 0.5f), w.bars.map { it.share })
        assertEquals(25000L, w.rest)
        assertEquals(1, w.restCount)
        assertEquals(175000L, w.total)
        assertEquals(0, MoneyDashText.whereItWent(emptyList()).bars.size)
    }

    private val f = jsonObjectOf(MoneyHeadlinesTest::class.java.classLoader!!.getResource("money_savings_web.json")!!.readText())
    private val sv = SavingsOverview.parse(f.obj("savings")!!)
    private val day = LocalDate.parse(f.obj("savings")!!.string("as_of").take(10))

    @Test fun saveHeadlineAndFactsInWords() {
        val h = MoneySave.headline(sv, day)
        assertEquals("Up to ₪2,139–₪2,381 a year to save", h.title)
        assertTrue(h.line, h.line.startsWith("2 ideas"))
        assertTrue(h.line, h.line.contains("≈ ₪359 a year"))
        // No $0 / $0: nothing to save says so in words.
        val none = sv.copy(totals = sv.totals.copy(count = 0, low = 0, high = 0, saved = 0, savedYearly = 0))
        assertEquals("No way to save right now", MoneySave.headline(none, day).title)
        val bill = sv.items.first { it.key == "bill:סלולר הצפון" }
        val facts = MoneySave.factsLine(bill)
        assertTrue(facts, facts.startsWith("+₪768–₪888/yr"))
        assertTrue(facts, " · " in facts)
    }

    private fun txn(id: String, account: String, label: String, date: String) = Txn(
        id = id, accountId = account, accountKind = "card", accountLabel = label, purchaseDate = date,
        chargeDate = null, occurredAt = null, amount = -1000, merchant = "Sample Shop", merchantKey = "sample shop",
        description = "", memo = null, category = null, categoryLabel = "Uncategorized", group = null,
        categorySource = null, flow = null, spending = true, kind = "everyday", status = "posted", note = null, badges = emptyList()
    )

    @Test fun accountsWithoutALoginAreListed() {
        val rows = listOf(
            txn("1", "a-login", "Sample Card ••1111", "2026-11-02"),
            txn("2", "b-csv", "Example Card ••2222", "2026-11-01"),
            txn("3", "b-csv", "Example Card ••2222", "2026-11-05"),
            txn("4", "c-csv", "", "2026-10-20"),
            txn("5", "", "", "2026-11-03"),
        )
        val seen = MoneyLedger.seenAccounts(rows, loginAccountIds = setOf("a-login"))
        assertEquals(listOf("b-csv", "c-csv"), seen.map { it.id })
        assertEquals(2, seen[0].count)
        assertEquals("2026-11-05", seen[0].lastDate)
        assertEquals("Example Card ••2222", seen[0].label)
        assertTrue(seen[1].label.isNotBlank())
    }
}
