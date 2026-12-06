package io.github.ronganam.dana.notifications

import io.github.ronganam.dana.data.models.OverviewApp
import io.github.ronganam.dana.ui.screens.notifications.appWaitingWords
import io.github.ronganam.dana.ui.screens.notifications.waitingWords
import org.junit.Assert.assertEquals
import org.junit.Test

/** The Inbox says what waits in sentence-case words, never tiny uppercase flags; only "needs you" is warm. */
class InboxWordsTest {
    @Test
    fun anAppsLine() {
        val a = OverviewApp("com.whatsapp", "WhatsApp", "alert", null, count = 3, needsYou = 1, noise = 0, summary = emptyList(), summarySource = null, latestAt = null)
        assertEquals(listOf("3 waiting" to false, "1 needs you" to true, "Always tells you" to false), appWaitingWords(a))
    }

    @Test
    fun aWaitingItemsLine() {
        assertEquals(listOf("14m ago" to false, "Needs you" to true), waitingWords("14m ago", "needs_you", quietApp = false))
        assertEquals(listOf("2h ago" to false, "Noise" to false), waitingWords("2h ago", "needs_you", quietApp = true))
        assertEquals(listOf("Noise" to false), waitingWords("", "dismiss", quietApp = false))
    }
}
