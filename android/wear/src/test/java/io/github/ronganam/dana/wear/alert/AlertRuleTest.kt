package io.github.ronganam.dana.wear.alert

import io.github.ronganam.dana.protocol.WatchAlert
import org.junit.Assert.assertEquals
import org.junit.Test

class AlertRuleTest {
    private val now = 1_800_000_000_000L
    private val board = WatchAlert("rail:a", "Board now", until = now + 60_000)

    @Test fun ringsUpdatesOrIgnores() {
        assertEquals(AlertStep.START, AlertRule.step(null, board, now))
        assertEquals(AlertStep.UPDATE, AlertRule.step(board, board.copy(title = "Get off next"), now))
        assertEquals(AlertStep.START, AlertRule.step(board, board.copy(id = "rail:b"), now))
        assertEquals("what rang is over", AlertStep.START, AlertRule.step(board.copy(until = now), board, now))
        assertEquals("too late", AlertStep.IGNORE, AlertRule.step(null, board.copy(until = now), now))
        assertEquals("too late for the one that rings, too", AlertStep.IGNORE, AlertRule.step(board, board.copy(until = now - 1), now))
    }

    @Test fun endsInTime() {
        assertEquals(board, AlertRule.bounded(board, now))
        assertEquals(now + AlertRule.MAX_MS, AlertRule.bounded(board.copy(until = now + 3_600_000), now).until)
        for (ms in listOf(500L, 61_234L, AlertRule.MAX_MS)) assertEquals(ms, AlertRule.waveform(ms).sum())
    }
}
