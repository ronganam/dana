package io.github.ronganam.dana.data.chat

/**
 * When the approval card may be answered yes (docs/design.md §3 "Approval card"; server
 * docs/connector.md, "Held calls"): the card says yes only to what the user could read. Closed,
 * it draws the body in at most [BODY_LINES] lines, the first [FACTS] facts, each label in one
 * line and each value in at most [FACT_LINES]; when that drawing leaves any of its text out (the
 * layout says a line was cut, or there are more facts than it draws), yes waits until the user
 * opened the whole card ("Read all before answering"). Deny always works. The same rule for
 * Dana's own approvals and a connected app's held calls, on every surface that draws the card.
 * A surface that draws fewer facts closed (the TV: `TvApprovalReading`) passes its own [facts].
 */
object ApprovalReading {
    const val BODY_LINES = 8
    const val FACTS = 5
    const val FACT_LINES = 2

    /** What the closed card's layout reported: the body cut, a fact's label or value cut. */
    data class Drawn(val bodyCut: Boolean = false, val factCut: Boolean = false)

    /** Whether the closed card leaves some of [view]'s text out, as [drawn] says it was drawn. */
    fun hidesText(view: ApprovalView, drawn: Drawn, facts: Int = FACTS): Boolean =
        view.details.size > facts || (view.body != null && drawn.bodyCut) || drawn.factCut

    /**
     * Whether yes may be pressed: [measured] the closed card's layout has reported every text it
     * draws (until then nothing is known, so no), [opened] the whole card is shown, [enabled] no
     * answer is on its way.
     */
    fun canApprove(view: ApprovalView, drawn: Drawn, measured: Boolean, opened: Boolean, enabled: Boolean = true, facts: Int = FACTS): Boolean =
        enabled && (opened || (measured && !hidesText(view, drawn, facts)))

    /** How many texts the closed card measures: the body, then a label and a value per fact it draws. */
    fun textsDrawn(view: ApprovalView, facts: Int = FACTS): Int = (if (view.body != null) 1 else 0) + 2 * minOf(view.details.size, facts)
}
