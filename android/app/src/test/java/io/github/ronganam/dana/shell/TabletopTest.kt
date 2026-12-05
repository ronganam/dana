package io.github.ronganam.dana.shell

import io.github.ronganam.dana.ui.adaptive.evaluateTabletop
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class TabletopTest {

    @Test
    fun halfOpenHorizontalFoldActivatesTabletop() {
        val p = evaluateTabletop(isHalfOpened = true, isHorizontal = true, topPx = 900, bottomPx = 924, windowHeightPx = 1848)
        assertTrue(p.active)
        assertEquals(24, p.hingeHeightPx)
        assertEquals(900f / 1848f, p.topFraction(), 0.001f)
    }

    @Test
    fun seamlessZeroHeightCreaseActivatesTabletop() {
        val p = evaluateTabletop(isHalfOpened = true, isHorizontal = true, topPx = 924, bottomPx = 924, windowHeightPx = 1848)
        assertTrue(p.active)
        assertEquals(0, p.hingeHeightPx)
        assertEquals(0.5f, p.topFraction(), 0.001f)
    }

    @Test
    fun zeroBoundsFallbackSplitsEvenly() {
        val p = evaluateTabletop(isHalfOpened = true, isHorizontal = true, topPx = 0, bottomPx = 0, windowHeightPx = 1800)
        assertTrue(p.active)
        assertEquals(900, p.hingeTopPx)
        assertEquals(0.5f, p.topFraction(), 0.001f)
    }

    @Test
    fun flatOrVerticalOrEdgeFoldsStayInactive() {
        assertFalse(evaluateTabletop(isHalfOpened = false, isHorizontal = true, topPx = 900, bottomPx = 924, windowHeightPx = 1848).active)
        assertFalse(evaluateTabletop(isHalfOpened = true, isHorizontal = false, topPx = 900, bottomPx = 924, windowHeightPx = 1848).active)
        assertFalse(evaluateTabletop(isHalfOpened = true, isHorizontal = true, topPx = 100, bottomPx = 120, windowHeightPx = 1848).active)
        assertFalse(evaluateTabletop(isHalfOpened = true, isHorizontal = true, topPx = 900, bottomPx = 924, windowHeightPx = 0).active)
    }

    @Test
    fun topFractionClampsWithinSafeBounds() {
        val low = evaluateTabletop(isHalfOpened = true, isHorizontal = true, topPx = 500, bottomPx = 500, windowHeightPx = 1800)
        assertTrue(low.active)
        assertEquals(0.35f, low.topFraction(), 0.001f)

        val high = evaluateTabletop(isHalfOpened = true, isHorizontal = true, topPx = 1300, bottomPx = 1300, windowHeightPx = 1800)
        assertTrue(high.active)
        assertEquals(0.65f, high.topFraction(), 0.001f)
    }
}
