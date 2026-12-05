package io.github.ronganam.dana.money

import io.github.ronganam.dana.data.money.MoneyAlert
import io.github.ronganam.dana.data.money.MoneyChoice
import io.github.ronganam.dana.data.money.OwnAccount
import io.github.ronganam.dana.data.money.TrackedMoney
import io.github.ronganam.dana.data.money.Txn
import io.github.ronganam.dana.data.money.obj
import io.github.ronganam.dana.ui.screens.money.parseMajorToMinor
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

/**
 * Contract + unit tests for Money's deep-screen additions against
 * `server/tests/fixtures/money_web.json`: flagged/explained/chosen transactions,
 * choices, Tracked money (past, future, own accounts) and Money alerts.
 */
class MoneyPlanContractTest {

    @Test
    fun parsesFlaggedExplainedAndChosenTransactions() {
        val flagged = Txn.parse(MoneyDashFixture.web("transaction_flagged"))
        val flag = flagged.extras?.flag
        assertNotNull(flag)
        assertEquals("large", flag!!.reason)
        assertTrue(flag.text.startsWith("Bigger than usual:"))
        assertNull(flagged.extras?.explanation)
        assertNull(flagged.extras?.choice)

        val explained = Txn.parse(MoneyDashFixture.web("transaction_explained"))
        val ex = explained.extras?.explanation
        assertNotNull(ex)
        assertTrue(ex!!.text.contains("call with Gal"))
        assertEquals(1, ex.matches.size)
        assertEquals("call", ex.matches.single().refType)
        assertEquals("call-1", ex.matches.single().refId)
        assertTrue(ex.matches.single().line().contains("the call with Gal"))

        val chosen = Txn.parse(MoneyDashFixture.web("transaction_chosen"))
        val choice = chosen.extras?.choice
        assertNotNull(choice)
        assertEquals("expected", choice!!.choice)
        assertEquals("Expected", choice.choiceLabel)
        assertEquals("charge", choice.scope)
    }

    @Test
    fun parsesChoicesEndpoints() {
        val created = MoneyChoice.parse(MoneyDashFixture.web("choice").obj("choice"))
        assertNotNull(created)
        assertEquals("expected", created!!.choice)

        val list = MoneyChoice.parseList(MoneyDashFixture.web("choices"))
        assertEquals(1, list.size)
        assertEquals(created.id, list.single().id)
        assertEquals(4, MoneyChoice.CHOICES.size)
    }

    @Test
    fun parsesTrackedMoneyPastFutureAndOwnAccounts() {
        val base = TrackedMoney.parse(MoneyDashFixture.web("over_time"))
        assertEquals("Tracked money", base.label)
        assertFalse(base.label.contains("net worth", ignoreCase = true))
        assertNotNull(base.now)
        assertEquals(507113L, base.now!!.total)
        assertTrue(base.projection.isNotEmpty())
        val bal = base.balance()
        assertNotNull(bal)
        assertNotNull(bal!!.forecast)
        assertTrue(base.now!!.parts().contains("Bank"))

        val past = TrackedMoney.parse(MoneyDashFixture.web("over_time_past"))
        assertEquals("past", past.at?.kind)
        assertEquals("2026-10-15", past.at?.date)
        assertEquals(384497L, past.at?.total)

        val future = TrackedMoney.parse(MoneyDashFixture.web("over_time_future"))
        assertEquals("future", future.at?.kind)
        assertEquals("2027-02-01", future.at?.date)
        assertNotNull(future.at?.low)
        assertNotNull(future.at?.high)

        val withOwn = TrackedMoney.parse(MoneyDashFixture.web("over_time_with_own"))
        assertEquals(1, withOwn.own.size)
        assertEquals("Pension", withOwn.own.single().label)
        assertEquals(25000000L, withOwn.own.single().value)

        val added = OwnAccount.parse(MoneyDashFixture.web("own_account").obj("account"))
        assertEquals("Pension", added?.label)
        val updated = OwnAccount.parse(MoneyDashFixture.web("own_account_update").obj("account"))
        assertEquals(26000000L, updated?.value)

        assertEquals(25000000L, parseMajorToMinor("250,000"))
        assertEquals(12345L, parseMajorToMinor("123.45"))
        assertNull(parseMajorToMinor("-10"))
        assertNull(parseMajorToMinor(""))
    }

    @Test
    fun parsesMoneyAlerts() {
        val alerts = MoneyAlert.parseList(MoneyDashFixture.web("alerts"))
        assertEquals(6, alerts.size)
        assertEquals("low_balance", alerts.first().kind)
        assertEquals("the bank balance may run low", alerts.first().label)
    }
}
