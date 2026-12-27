package io.github.ronganam.dana.protocol

import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Test

class WearAlertTest {
    @Test fun roundTripAndDefaults() {
        val alert = WatchAlert("rail:a", "Get off next · Harbour", "Arrives 08:40", "Central → Harbour", momentAt = 1_000, until = 900)
        assertEquals(alert, WatchAlert.decode(alert.encode()))
        assertEquals(WatchAlert("rail:a"), WatchAlert.decode("""{"id": "rail:a", "from_a_newer_phone": 1}"""))
        assertNull(WatchAlert.decode("rail:a"))
    }
}
