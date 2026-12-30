package io.github.ronganam.dana.gate

import io.github.ronganam.dana.data.gate.GateRide
import io.github.ronganam.dana.data.gate.GateStep
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class GateRideTest {
    private val ride = GateRide(200)
    private fun at(m: Int, now: Long = 0, accuracy: Int = 5) = ride.at(m.toDouble(), accuracy.toDouble(), now)

    @Test fun leavingShowsAtOnceAndGoesWithTheDistance() {
        assertEquals(GateStep.SHOW, at(10))
        assertEquals(GateStep.NONE, at(150))
        assertEquals("still in reach", GateStep.NONE, at(290))
        assertEquals(GateStep.OVER, at(320))
        assertEquals("coming back shows it again", GateStep.SHOW, at(190))
    }

    @Test fun arrivingShowsOnceAtTheDistance() {
        assertEquals(GateStep.NONE, at(9_000))
        assertEquals(GateStep.NONE, at(400))
        assertEquals(GateStep.NONE, at(201))
        assertEquals(GateStep.SHOW, at(195))
        assertEquals(GateStep.NONE, at(80))
    }

    @Test fun startingBetweenTheTwoDistancesIsArriving() {
        assertEquals(GateStep.NONE, at(250))
        assertEquals(GateStep.SHOW, at(199))
    }

    @Test fun goesAWhileAfterTheGateOpenedAndStaysAwayWhileParked() {
        at(5_000)
        at(150, now = 1_000)
        ride.opened(10_000)
        assertEquals(GateStep.NONE, at(60, now = 40_000))
        assertEquals(GateStep.OVER, at(20, now = 70_000))
        assertEquals("parked at home", GateStep.NONE, at(20, now = 90_000))
        assertFalse(ride.shown)
    }

    @Test fun unansweredItGoesByItself() {
        at(20)
        assertEquals(GateStep.NONE, ride.time(GateRide.SHOWN_MS - 1))
        assertEquals(GateStep.OVER, ride.time(GateRide.SHOWN_MS))
    }

    @Test fun aRoughFixNearHomeDecidesNothing() {
        at(2_000)
        assertEquals(GateStep.NONE, at(150, accuracy = 400))
        assertEquals(GateStep.SHOW, at(150, accuracy = 20))
        assertEquals("and never takes the button away", GateStep.NONE, at(500, accuracy = 400))
        assertTrue(ride.shown)
        assertEquals("far away it still counts", GateStep.OVER, at(5_000, accuracy = 800))
    }

    /** At 120 km/h, a fix asked for at any distance comes before the car has crossed into the next pace's stretch and past the button's. */
    @Test fun theFixesKeepUpWithTheCar() {
        var left = 60_000.0
        while (left > 100) {
            val next = left - GateRide.pace(left + 200, 200).everyMs / 1000.0 * 34
            assertTrue("from $left to $next", next > -70)
            left = next
        }
    }
}
