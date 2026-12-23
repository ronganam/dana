package io.github.ronganam.dana.wear.ui

import org.junit.Assert.assertEquals
import org.junit.Test

/** The words shown on the watch while the user talks: one growing line, gone once they are the message. */
class HeardWordsTest {
    private val before = listOf(WearChatMessage("1", "Lights are off.", isUser = false))

    @Test
    fun theWordsGrowInOneLine() {
        val list = HeardWords.show(HeardWords.show(before, "add milk"), "add milk and eggs")
        assertEquals(listOf("Lights are off.", "add milk and eggs"), list.map { it.text })
        assertEquals("nothing understood yet changes nothing", before, HeardWords.show(before, " "))
    }

    @Test
    fun theyLeaveNoTrace() {
        assertEquals(before, HeardWords.drop(HeardWords.show(before, "add milk")))
        assertEquals(before, HeardWords.drop(before))
    }
}
