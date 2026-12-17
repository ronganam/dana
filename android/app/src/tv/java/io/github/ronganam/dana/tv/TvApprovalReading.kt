package io.github.ronganam.dana.tv

import io.github.ronganam.dana.data.chat.ApprovalReading
import io.github.ronganam.dana.data.chat.ApprovalView

/**
 * The approval card on the TV ([ApprovalRow] in the overlay) under the card's one rule
 * ([ApprovalReading]): yes only for what the user could read. Closed, the panel draws the body in
 * [BODY_LINES] lines and the first [FACTS] facts (label one line, value [FACT_LINES]); when that
 * leaves text out, "Read all before answering" (focused first) opens the card's text as a region
 * the D-pad scrolls, and yes waits until that region was scrolled to its end. The no always works.
 */
object TvApprovalReading {
    const val BODY_LINES = 4
    const val FACTS = 3
    const val FACT_LINES = 2

    /** Where focus goes when the card appears or changes. */
    enum class Focus {
        /** The closed card's layout has not reported yet: nothing is known, so nothing is focused. */
        None,
        /** Some text is left out: "Read all before answering", never the yes. */
        ReadAll,
        /** Opened: the card's text, which Up / Down scroll (Down at its end moves on to the buttons). */
        Text,
        /** Everything is shown closed: the yes, as before. */
        Yes,
    }

    fun hidesText(view: ApprovalView, drawn: ApprovalReading.Drawn): Boolean = ApprovalReading.hidesText(view, drawn, FACTS)

    fun textsDrawn(view: ApprovalView): Int = ApprovalReading.textsDrawn(view, FACTS)

    /** Whether yes may be pressed: drawn whole closed, or [opened] and its text scrolled to the end ([seenEnd]). */
    fun canApprove(view: ApprovalView, drawn: ApprovalReading.Drawn, measured: Boolean, opened: Boolean, seenEnd: Boolean): Boolean =
        ApprovalReading.canApprove(view, drawn, measured, opened = opened && seenEnd, facts = FACTS)

    /**
     * The proof the card was read ([ApprovalReading.Read]), which the TV's yes hands on: drawn whole
     * closed, or opened and scrolled to its end; null otherwise.
     */
    fun read(view: ApprovalView, drawn: ApprovalReading.Drawn, measured: Boolean, opened: Boolean, seenEnd: Boolean): ApprovalReading.Read? =
        ApprovalReading.Read.of(view, drawn, measured, opened = opened && seenEnd, facts = FACTS)

    fun focus(view: ApprovalView, drawn: ApprovalReading.Drawn, measured: Boolean, opened: Boolean): Focus = when {
        opened -> Focus.Text
        !measured -> Focus.None
        hidesText(view, drawn) -> Focus.ReadAll
        else -> Focus.Yes
    }
}
