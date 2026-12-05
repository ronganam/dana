package io.github.ronganam.dana.actions

import io.github.ronganam.dana.data.network.ActionLogApi
import io.github.ronganam.dana.ui.viewmodels.ActionLogText
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test
import java.time.LocalDate

/** Contract + unit tests for What Dana did against `server/tests/fixtures/action_log_web.json`. */
class ActionLogContractTest {

    private val raw: String by lazy {
        javaClass.classLoader!!.getResource("action_log_web.json")!!.readText()
    }

    @Test
    fun parsesServerActionLogFixture() {
        val page = ActionLogApi.parse(raw)
        assertEquals(3, page.entries.size)
        assertNull(page.next)
        assertEquals(180, page.retentionDays)
        assertTrue(page.canChangeRetention)

        val approval = page.entries[0]
        assertEquals("approval", approval.kind)
        assertEquals("approved", approval.outcome)
        assertEquals("agent", approval.why.kind)
        assertEquals("Claude Code · site", approval.why.label)
        assertEquals("live", approval.surface)
        assertNull(approval.undo)

        val denied = page.entries[1]
        assertEquals("denied", denied.outcome)
        assertEquals("web", denied.surface)
        assertEquals("Denied on the web", ActionLogText.outcomeText(denied))

        val action = page.entries[2]
        assertEquals("action", action.kind)
        assertEquals("done", action.outcome)
        assertEquals("watch", action.why.kind)
        assertEquals("Watch “Bins on Thursday”", ActionLogText.whyText(action))
        assertNotNull(action.undo)
        assertEquals("0123456789ab", action.undo!!.id)
        assertEquals("09:30", ActionLogText.time(action.at))
        assertEquals("Watch “Bins on Thursday” · Done · 09:30", ActionLogText.meta(action))
    }

    @Test
    fun formatsDaysAndRetention() {
        val page = ActionLogApi.parse(raw)
        val grouped = ActionLogText.days(page.entries, LocalDate.of(2026, 12, 5))
        assertEquals(1, grouped.size)
        assertEquals("Today", grouped.first().first)
        assertEquals(3, grouped.first().second.size)

        assertEquals("Yesterday", ActionLogText.dayLabel("2026-12-04T09:00:00+02:00", LocalDate.of(2026, 12, 5)))
        assertEquals("30 days", ActionLogText.keepText(30))
        assertEquals("6 months", ActionLogText.keepText(180))
        assertEquals("a year", ActionLogText.keepText(365))
        assertEquals("2 years", ActionLogText.keepText(730))
    }
}
