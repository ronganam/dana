package io.github.ronganam.dana.push

import io.github.ronganam.dana.data.models.LiveActivity
import io.github.ronganam.dana.data.models.LiveCountdown
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

/** The alert that must not be missed: when it starts, how long it goes on, when it stops, and the buzz itself. */
class LiveAlertTest {
    private val now = 1_800_000_000_000L
    private fun train(alert: String, insist: Boolean = true, ended: Boolean = false) = LiveActivity(
        id = "rail:a", source = "Trains", title = "Get off next · Haifa", text = "Arrives 08:40", icon = "train-front",
        countdown = LiveCountdown(to = "2027-01-15T08:01:00+00:00"), alert = alert, insist = insist, ended = ended
    )

    @Test
    fun startsOncePerAlert() {
        val ring = LiveAlert.due(emptyMap(), listOf(train("off:402")), now)!!
        assertEquals("rail:a" to "Get off next · Haifa", ring.id to ring.title)
        assertNull(LiveAlert.due(mapOf("rail:a" to LiveActivities.Shown(1, "off:402", true)), listOf(train("off:402")), now))
        assertEquals("rail:a", LiveAlert.due(mapOf("rail:a" to LiveActivities.Shown(1, "board:402", true)), listOf(train("off:402")), now)?.id)
        assertNull(LiveAlert.due(emptyMap(), listOf(train("delay:4", insist = false), train("")), now))
        assertNull(LiveAlert.due(emptyMap(), listOf(train("off:402", ended = true)), now))
    }

    @Test
    fun theOrdinaryAlertStaysQuietForIt() {
        fun alerts(a: LiveActivity) = (LiveActivities.plan(emptyMap(), listOf(a)).single() as LiveActivities.Step.Live).alert
        assertFalse(alerts(train("off:402")))
        assertTrue(alerts(train("delay:4", insist = false)))
    }

    @Test
    fun lastsUntilTheMomentWithinBounds() {
        assertEquals(now + 60_000, LiveAlert.until(now + 60_000, now))
        assertEquals(now + LiveAlert.MAX_MS, LiveAlert.until(now + 3_600_000, now))
        assertEquals(now + LiveAlert.MAX_MS, LiveAlert.until(null, now))
        assertEquals(now + LiveAlert.MIN_MS, LiveAlert.until(now - 5_000, now))
    }

    @Test
    fun stopsWhenItNoLongerInsists() {
        assertTrue(LiveAlert.holds("rail:a", listOf(train("off:402"))))
        assertFalse(LiveAlert.holds("rail:a", listOf(train("off:402", insist = false))))
        assertFalse(LiveAlert.holds("rail:a", listOf(train("off:402", ended = true))))
        assertFalse(LiveAlert.holds("rail:a", emptyList()))
    }

    @Test
    fun theBuzzEndsByItself() {
        val (timings, amps) = LiveAlert.waveform(60_000)
        assertEquals(timings.size, amps.size)
        assertTrue(timings.sum() in 60_000L..68_000L)
        assertTrue(amps.withIndex().all { (i, a) -> a == if (i % 2 == 0) 0 else 255 })
        assertEquals(0L, timings.first())
    }
}
