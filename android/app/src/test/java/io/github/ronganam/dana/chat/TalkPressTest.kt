package io.github.ronganam.dana.chat

import io.github.ronganam.dana.ui.screens.chat.LateTap
import io.github.ronganam.dana.ui.screens.chat.TalkPress
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

/** The talk button: a tap listens on, a hold listens until it is let go. */
class TalkPressTest {
    private var time = 0L
    private var listening = false
    private var resting = false
    private val did = mutableListOf<String>()
    private val press = TalkPress { time }

    private fun draw() = press.update(TalkPress.Now(listening, resting,
        toggle = { listening = !listening; did += if (listening) "start" else "stop" },
        hold = { did += if (it) "down" else "up" }, lifted = { did += "lifted" }))

    private fun press(ms: Long, cancelled: Boolean = false) {
        draw(); press.down(); draw()
        time += ms
        press.up(cancelled); draw()
    }

    @Test
    fun `a hold starts as the finger goes down and ends as it is lifted`() {
        press(3_000)
        // The end comes while it still counts as held: Dana's own end never gets in between.
        assertEquals(listOf("down", "start", "stop", "up", "lifted"), did)
        assertFalse(press.pressed)
    }

    @Test
    fun `a tap goes on listening and the next one ends it`() {
        press(120)
        assertEquals(listOf("down", "start", "up", "lifted"), did)
        assertTrue(listening)
        did.clear()
        time += 2_000
        press(120)
        assertEquals(listOf("down", "stop", "up", "lifted"), did)
    }

    @Test
    fun `a touch the system takes away loses nothing`() {
        press(3_000, cancelled = true)
        assertTrue("it listens on, as after a tap", listening)
        assertEquals("up", did[did.size - 2])
    }

    @Test
    fun `a hold can start again at once, a late tap does nothing`() {
        press(1_000)
        press(1_000)
        assertEquals(2, did.count { it == "start" })
        press(100)
        listening = false // Dana heard the end
        draw()
        did.clear()
        time += 300
        press(100)
        assertEquals(emptyList<String>(), did)
        time += LateTap.GRACE_MS
        press(100)
        assertTrue(listening)
    }

    @Test
    fun `while Dana answers it rests`() {
        resting = true
        press(1_000)
        assertEquals(emptyList<String>(), did)
    }
}
