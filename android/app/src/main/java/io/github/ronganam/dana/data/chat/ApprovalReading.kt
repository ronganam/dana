package io.github.ronganam.dana.data.chat

import io.github.ronganam.dana.data.models.SelectionRequest
import io.github.ronganam.dana.data.network.RunAction
import kotlinx.serialization.json.JsonObjectBuilder
import kotlinx.serialization.json.put

/**
 * When the approval card may be answered yes (docs/design.md §3 "Approval card"; server
 * docs/connector.md, "Held calls"): the card says yes only to what the user could read. Closed,
 * it draws the body in at most [BODY_LINES] lines, the first [FACTS] facts, each label in one
 * line and each value in at most [FACT_LINES]; when that drawing leaves any of its text out (the
 * layout says a line was cut, or there are more facts than it draws), yes waits until the user
 * opened the whole card (the button says "Read it all" until then). Deny always works. The same rule for
 * Dana's own approvals and a connected app's held calls, on every surface that draws the card.
 * A surface that draws fewer facts closed (the TV: `TvApprovalReading`) passes its own [facts].
 *
 * An approve that goes to the server carries the proof the card was read ([Read]): the routes
 * that approve take one (`HeldApi.approve`, `ChatApi.act`), and only the card makes one, so a
 * screen that is not the card (the car, the watch bridge, a notification) has no way to approve.
 * A pick (a non-empty `select`) carries its own ([Picked]), made only by the pick card that showed
 * the prompt and every option whole: a connected app's pick follows its approve's rule (server
 * docs/connector.md, "Picks and more steps").
 */
object ApprovalReading {
    const val BODY_LINES = 8
    const val FACTS = 5
    /** Enough for a sentence of Dana's own (the card's "Why") at a phone's width: only long values need opening. */
    const val FACT_LINES = 6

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

    /**
     * The proof that the card [view] was shown whole when yes was pressed: an approve sends it as
     * `"read": true` (server docs/connector.md, "Approve only on the card": without it the server
     * answers 409 `read_first`). Made only by [of], which holds the card's rule, and called only
     * where the card is drawn (`ApprovalCardView`, the TV's `TvApprovalReading.read`; the test
     * `ReadProofTest` fails a call anywhere else).
     */
    class Read private constructor(val view: ApprovalView) : Proof {
        override fun answers(action: RunAction): Boolean = action.action == "approve"

        companion object {
            /** The body's field (server `core/connector/api.py`). */
            const val FIELD = Proof.FIELD

            /** The proof, when the card's rule lets yes be pressed ([canApprove]); null otherwise. */
            fun of(view: ApprovalView, drawn: Drawn, measured: Boolean, opened: Boolean, facts: Int = FACTS): Read? =
                if (canApprove(view, drawn, measured, opened, enabled = true, facts = facts)) Read(view) else null
        }
    }

    /**
     * A card's proof that what it answers yes to was shown whole: `"read": true` in the answer's
     * body, which the server needs for a connected app's request (approve: [Read]; a pick:
     * [Picked]). Each kind has a private constructor and one maker, called only where its card is
     * drawn (`ReadProofTest`), so no other screen can say it.
     */
    sealed interface Proof {
        /** Whether this proof goes with [action] (an approve's for an approve, a pick's for that very pick). */
        fun answers(action: RunAction): Boolean

        /** Puts the proof into the answer's body. */
        fun into(body: JsonObjectBuilder) {
            body.put(FIELD, true)
        }

        companion object {
            /** The body's field (server `core/connector/api.py`, `core/assistant_api.py`). */
            const val FIELD = "read"
        }
    }

    /**
     * The proof that the pick card showed [request]'s prompt and every option whole when [indices]
     * were picked: a pick sends it as `"read": true` (a connected app's pick needs it: server
     * docs/connector.md, "Picks and more steps"; without it 409 `read_first`). An empty pick is a
     * cancel and needs none, so there is no proof of one.
     */
    class Picked private constructor(val request: SelectionRequest, val indices: List<Int>) : Proof {
        override fun answers(action: RunAction): Boolean =
            action.action == "select" && action.selection == indices

        companion object {
            /**
             * The proof of picking [indices] on a card that drew [drawn] of [request]'s options,
             * each whole, and its prompt whole; null for an empty pick, an option that isn't there
             * or was not drawn, or a card that left options out. Called only by the pick cards
             * (`SelectionCard`, the TV's `SelectionRows`).
             */
            fun of(request: SelectionRequest, indices: List<Int>, drawn: Int = request.options.size): Picked? {
                val shown = minOf(drawn, request.options.size)
                val whole = shown >= request.options.size
                val ok = indices.isNotEmpty() && indices.distinct().size == indices.size && indices.all { it in 0 until shown } &&
                    (request.multiple || indices.size == 1)
                return if (whole && ok) Picked(request, indices.toList()) else null
            }
        }
    }
}
