package io.github.ronganam.dana.chat

import io.github.ronganam.dana.ui.screens.chat.LateTap
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

/** A tap meant for "stop listening" that comes after Dana heard the end herself. */
class LateTapTest {
    private var now = 0L
    private val late = LateTap { now }

    @Test
    fun `a tap just after Dana heard the end is late, a later one is not`() {
        assertFalse(late.isLate())
        late.listening(true)
        assertFalse(late.isLate())
        late.listening(false)
        now += 400
        late.listening(false) // drawn again
        assertTrue(late.isLate())
        now += LateTap.GRACE_MS
        assertFalse(late.isLate())
    }

    @Test
    fun `after the user's own stop the button works at once`() {
        late.listening(true)
        late.ended()
        late.listening(false)
        assertFalse(late.isLate())
        late.listening(true)
        late.listening(false)
        assertTrue(late.isLate())
    }
}
