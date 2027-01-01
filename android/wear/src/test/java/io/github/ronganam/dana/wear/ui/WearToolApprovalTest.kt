package io.github.ronganam.dana.wear.ui

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

/** A conversation's approval on the watch: its yes only for Dana's own whole words. */
class WearToolApprovalTest {
    @Test fun aConnectedAppsApprovalOffersNoYesHere() {
        val own = WearToolApproval("send_note", title = "Send a note to Gal", body = "On my way", yes = "Send", no = "Don't send")
        assertFalse(own.phoneOnly)
        // A connected app asks (a chat session's pending approval names it): its no and Open on phone, as its pick.
        assertTrue(own.copy(asker = "Helper", cut = true).phoneOnly)
        // A newer phone that sends the asker without cut (never today) still offers no yes.
        assertTrue(own.copy(asker = "Helper").phoneOnly)
        // Words too long for the watch: as before.
        assertTrue(own.copy(cut = true).phoneOnly)
    }

    @Test fun anAnswerNamesThePromptTheWatchShowed() {
        assertEquals("c1", answerTo("c1", "main", "approve").toolCallId)
        val pick = answerTo("p1", "web_k3", "select", listOf(1))
        assertEquals("p1", pick.toolCallId)
        assertEquals(listOf(1), pick.selection)
        assertEquals("web_k3", pick.conversation)
        // An older phone sends no id: none goes back.
        assertNull(answerTo("", "main", "extend_iterations").toolCallId)
    }
}
