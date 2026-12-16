package io.github.ronganam.dana.ui.screens.review

import io.github.ronganam.dana.data.models.ReviewItem
import io.github.ronganam.dana.data.models.WeeklyReview

/** What Dana does the same way to several things: "Give 3 reminders new dates". [items] as the user has them now. */
data class VerbGroup(val key: String, val action: String, val type: String, val items: List<ReviewItem>) {
    /** How many still have a change to make. */
    val on: Int get() = items.count { it.changes }
}

/** The weekly review as it is drawn. */
data class ReviewPlan(
    /** Waits for the user's own yes or no, one by one. */
    val ask: List<ReviewItem>,
    /** What Dana does on Apply, one row per verb. */
    val groups: List<VerbGroup>,
    /** Left as it is (each can still be changed). */
    val kept: List<ReviewItem>,
    /** Looked at and left out: titles only. */
    val leftOut: List<String>,
) {
    companion object { const val KEPT = "keep" }
}

/**
 * Sorts a review into what needs a yes, what Dana does anyway, and what stays
 * (pure, tested in `ReviewPlanTest`; the web's is `moments-core.js`). Where an
 * item sits follows what Dana *proposed*, so changing a choice never moves it.
 */
object ReviewPlanner {
    private val ORDER = listOf("reschedule", "remind_at_moment", "reach_out", "break_down", "complete", "done", "move_group", "to_project", "someday", "accept", "dismiss", "snooze")

    fun plan(r: WeeklyReview, items: List<ReviewItem>): ReviewPlan {
        val proposed = r.items.associateBy { it.ref }
        fun was(i: ReviewItem) = proposed[i.ref] ?: i
        // An older server doesn't say what to ask about: a deletion always is.
        val ask = items.filter { was(it).let { p -> p.ask || p.action == "delete" } }
        val kept = items.filter { was(it).action == "keep" }
        val groups = (items - ask.toSet() - kept.toSet()).groupBy { i ->
            was(i).let { p -> p.action to (if (p.action == "accept" || p.action == "dismiss") p.type else if (p.type == "task") "task" else p.type) }
        }.map { (k, v) -> VerbGroup(k.first + ":" + k.second, k.first, k.second, v) }
            .sortedBy { g -> ORDER.indexOf(g.action).let { if (it < 0) ORDER.size else it } }
        return ReviewPlan(ask, groups, kept, r.leftOut.map { it.title }.filter { it.isNotBlank() })
    }

    /** Whether a proposal that waits for a yes still has no answer: null = not yet, true = yes, false = leave it. */
    fun answer(item: ReviewItem): Boolean? = when {
        item.action == "keep" -> false
        item.enabled -> true
        else -> null
    }
}
