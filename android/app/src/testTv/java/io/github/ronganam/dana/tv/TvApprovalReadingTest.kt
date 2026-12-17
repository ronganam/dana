package io.github.ronganam.dana.tv

import io.github.ronganam.dana.data.chat.ApprovalReading.Drawn
import io.github.ronganam.dana.data.chat.approvalView
import io.github.ronganam.dana.data.models.ApprovalWords
import io.github.ronganam.dana.tv.TvApprovalReading.Focus
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

/** The TV's approval row: yes only after the whole card was shown, and focus never starts on it for a cut card. */
class TvApprovalReadingTest {
    private fun card(body: String = "On my way", facts: Int = 1) = approvalView("", "", ApprovalWords(
        title = "Send a WhatsApp to Gal", question = "Send a WhatsApp to Gal?", body = body,
        facts = (1..facts).map { listOf("Field $it", "Value $it") }, yes = "Send", no = "Don't send",
    ), "")

    @Test
    fun aShortCardIsApprovableAtOnceWithFocusOnYes() {
        val v = card(facts = 3)
        assertEquals(1 + 2 * 3, TvApprovalReading.textsDrawn(v))
        assertTrue(TvApprovalReading.canApprove(v, Drawn(), measured = true, opened = false, seenEnd = false))
        assertEquals(Focus.Yes, TvApprovalReading.focus(v, Drawn(), measured = true, opened = false))
        // Before the layout reported: no yes, no focus.
        assertFalse(TvApprovalReading.canApprove(v, Drawn(), measured = false, opened = false, seenEnd = false))
        assertEquals(Focus.None, TvApprovalReading.focus(v, Drawn(), measured = false, opened = false))
    }

    @Test
    fun aCutBodyWaitsUntilTheOpenedTextWasScrolledToItsEnd() {
        val v = card(body = (1..40).joinToString("\n") { "line $it" })
        val cut = Drawn(bodyCut = true)
        assertFalse(TvApprovalReading.canApprove(v, cut, measured = true, opened = false, seenEnd = false))
        assertEquals(Focus.ReadAll, TvApprovalReading.focus(v, cut, measured = true, opened = false))
        // Opened: focus on the text, yes still waits until its end was on screen.
        assertEquals(Focus.Text, TvApprovalReading.focus(v, cut, measured = true, opened = true))
        assertFalse(TvApprovalReading.canApprove(v, cut, measured = true, opened = true, seenEnd = false))
        assertTrue(TvApprovalReading.canApprove(v, cut, measured = true, opened = true, seenEnd = true))
    }

    @Test
    fun aFourthFactIsLeftOutClosedOnTheTv() {
        // The phone draws five facts closed; the TV's panel three: the fourth is hidden there.
        val v = card(facts = 4)
        assertEquals(1 + 2 * 3, TvApprovalReading.textsDrawn(v))
        assertTrue(TvApprovalReading.hidesText(v, Drawn()))
        assertFalse(TvApprovalReading.canApprove(v, Drawn(), measured = true, opened = false, seenEnd = false))
        assertEquals(Focus.ReadAll, TvApprovalReading.focus(v, Drawn(), measured = true, opened = false))
        // A fact's value cut by its lines the same.
        assertEquals(Focus.ReadAll, TvApprovalReading.focus(card(), Drawn(factCut = true), measured = true, opened = false))
    }
}
