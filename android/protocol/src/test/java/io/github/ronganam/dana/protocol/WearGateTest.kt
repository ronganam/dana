package io.github.ronganam.dana.protocol

import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Test

class WearGateTest {
    @Test fun roundTripAndDefaults() {
        val gate = WatchGate("gate:1", "Parking gate", WatchGate.FAILED, "Home Assistant didn't answer.", at = 5, until = 900)
        assertEquals(gate, WatchGate.decode(gate.encode()))
        assertEquals(WatchGate("gate:1", state = WatchGate.ASK), WatchGate.decode("""{"id": "gate:1", "from_a_newer_phone": 1}"""))
        assertNull(WatchGate.decode("gate:1"))
    }
}
