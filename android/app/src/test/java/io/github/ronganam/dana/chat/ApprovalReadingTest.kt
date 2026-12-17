package io.github.ronganam.dana.chat

import io.github.ronganam.dana.data.chat.ApprovalReading
import io.github.ronganam.dana.data.chat.ApprovalReading.Drawn
import io.github.ronganam.dana.data.chat.approvalView
import io.github.ronganam.dana.data.models.ApprovalWords
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

/** The approval card's yes waits until the user could read the whole card ([ApprovalReading]). */
class ApprovalReadingTest {
    private fun card(body: String = "On my way", facts: Int = 1) = approvalView("", "", ApprovalWords(
        title = "Update the contact Gal", question = "Update the contact Gal?", body = body,
        facts = (1..facts).map { listOf("Field $it", "Value $it") }, yes = "Update", no = "Keep it",
    ), "")

    @Test
    fun aShortCardIsApprovableAtOnceOnceDrawn() {
        val v = card()
        assertEquals(3, ApprovalReading.textsDrawn(v))
        assertFalse(ApprovalReading.hidesText(v, Drawn()))
        assertTrue(ApprovalReading.canApprove(v, Drawn(), measured = true, opened = false))
        // Before its layout reported, nothing is known: not yet.
        assertFalse(ApprovalReading.canApprove(v, Drawn(), measured = false, opened = false))
        // An answer on its way: neither.
        assertFalse(ApprovalReading.canApprove(v, Drawn(), measured = true, opened = false, enabled = false))
    }

    @Test
    fun aSixthFactWaitsForTheWholeCard() {
        // The dangerous part as the sixth fact: the closed card draws five.
        val v = card(facts = 6)
        assertEquals(1 + 2 * ApprovalReading.FACTS, ApprovalReading.textsDrawn(v))
        assertTrue(ApprovalReading.hidesText(v, Drawn()))
        assertFalse(ApprovalReading.canApprove(v, Drawn(), measured = true, opened = false))
        assertTrue(ApprovalReading.canApprove(v, Drawn(), measured = true, opened = true))
        // Five facts all drawn whole: at once.
        assertTrue(ApprovalReading.canApprove(card(facts = 5), Drawn(), measured = true, opened = false))
    }

    @Test
    fun aBodyOrFactCutByItsLinesWaitsForTheWholeCard() {
        val v = card(body = (1..40).joinToString("\n") { "line $it" })
        // The layout said the body ran past its lines.
        assertTrue(ApprovalReading.hidesText(v, Drawn(bodyCut = true)))
        assertFalse(ApprovalReading.canApprove(v, Drawn(bodyCut = true), measured = true, opened = false))
        assertTrue(ApprovalReading.canApprove(v, Drawn(bodyCut = true), measured = true, opened = true))
        // A fact's label or value cut the same.
        assertFalse(ApprovalReading.canApprove(card(), Drawn(factCut = true), measured = true, opened = false))
        // Deny is not this rule's: it always works (the card's no keeps `enabled` only).
    }
}
