package io.github.ronganam.dana.signals

import io.github.ronganam.dana.data.signals.CarVia
import io.github.ronganam.dana.data.signals.SignalSettings
import io.github.ronganam.dana.testing.FakeContext
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Rule
import org.junit.Test
import org.junit.rules.TemporaryFolder

/** Which car states are sent ([SignalSettings.isCarNews]). */
class CarNewsTest {
    @get:Rule val tmp = TemporaryFolder()

    @Test
    fun aRideAfterARestartInTheCarIsNoticed() {
        val context = FakeContext(tmp.newFolder())
        val via = CarVia.BLUETOOTH
        assertTrue(SignalSettings.isCarNews(context, via, true, boot = 1))
        SignalSettings.setCarState(context, via, true, boot = 1)
        // A flapping connection, an app update: the same ride.
        assertFalse(SignalSettings.isCarNews(context, via, true, boot = 1))
        // The phone went off in the car: the next connection is news, and so is its end.
        assertTrue(SignalSettings.isCarNews(context, via, true, boot = 2))
        assertTrue(SignalSettings.isCarNews(context, via, false, boot = 2))
        SignalSettings.setCarState(context, via, false, boot = 2)
        assertFalse(SignalSettings.isCarNews(context, via, false, boot = 3))
        // Until then the state stands: driving detection does not take the ride over.
        assertEquals(false, SignalSettings.carState(context, via))
    }
}
