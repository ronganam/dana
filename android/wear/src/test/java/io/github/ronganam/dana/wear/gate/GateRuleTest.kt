package io.github.ronganam.dana.wear.gate

import io.github.ronganam.dana.protocol.WatchGate
import org.junit.Assert.assertEquals
import org.junit.Test

class GateRuleTest {
    private val asked = WatchGate("gate:1", "Parking gate", at = 10, until = 1_000)

    @Test fun aQuestionOpensTheScreenOnce() {
        assertEquals(GateMove.SHOW, GateRule.move(null, null, asked, 100))
        assertEquals("the same word again", GateMove.IGNORE, GateRule.move(asked, null, asked, 100))
        assertEquals("another ride", GateMove.SHOW, GateRule.move(asked, null, asked.copy(id = "gate:2"), 100))
    }

    @Test fun whatBecameOfItChangesTheScreenAndLateWordsDont() {
        val opening = asked.copy(state = WatchGate.OPENING, at = 20)
        assertEquals(GateMove.UPDATE, GateRule.move(asked, null, opening, 100))
        assertEquals(GateMove.IGNORE, GateRule.move(opening, null, asked.copy(at = 15), 100))
        assertEquals("nothing up here", GateMove.IGNORE, GateRule.move(null, null, opening, 100))
    }

    @Test fun oneThatIsOverOrSwipedAwayStaysAway() {
        assertEquals(GateMove.IGNORE, GateRule.move(null, null, asked, 1_000))
        assertEquals(GateMove.IGNORE, GateRule.move(null, "gate:1", asked.copy(at = 30), 100))
    }
}
