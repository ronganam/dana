package io.github.ronganam.dana.ui.screens.review

import io.github.ronganam.dana.data.models.ReviewResult
import io.github.ronganam.dana.data.models.WeeklyReview
import io.github.ronganam.dana.data.network.ApiJson
import io.github.ronganam.dana.data.network.PeopleApi
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.jsonObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

/** How the review is sorted, from the fixture the web's test reads too (`server/tests/fixtures/moments_web.json`). */
class ReviewPlanTest {
    private val fixture: JsonObject = ApiJson.parseToJsonElement(checkNotNull(javaClass.classLoader!!.getResource("moments_web.json")).readText()).jsonObject
    private val review: WeeklyReview = PeopleApi.reviewOf("""{"review":${fixture["review"]}}""")!!

    @Test
    fun whatNeedsAYesWhatDanaDoesWhatStays() {
        val plan = ReviewPlanner.plan(review, review.items)
        assertEquals(listOf("delete", "accept", "target"), plan.ask.map { it.action })
        assertTrue(plan.ask.all { ReviewPlanner.answer(it) == null })
        assertEquals("reschedule", plan.groups.first().action)
        assertEquals(3, plan.groups.first().items.size)
        assertEquals(1, plan.kept.size)
        assertEquals(1, plan.leftOut.size)
        // Nothing that waits for a yes is among what Apply does.
        assertEquals(11, review.items.count { it.changes })
    }

    @Test
    fun aChangedChoiceStaysInItsPlace() {
        val edited = review.items.map { if (it.ref == "a1") it.copy(action = "keep", enabled = false) else it }
        val group = ReviewPlanner.plan(review, edited).groups.first()
        assertEquals(3 to 2, group.items.size to group.on)
        val asked = review.items.first { it.ref == "a5" }
        assertEquals(true, ReviewPlanner.answer(asked.copy(enabled = true)))
        assertEquals(false, ReviewPlanner.answer(asked.copy(action = "keep")))
    }

    @Test
    fun theWeekAndTheAnswerOfApply() {
        assertEquals(7, review.nextWeek?.days?.size)
        assertEquals(5, review.nextWeek?.days?.maxOf { it.count })
        assertTrue(review.money!!.spent > 0)
        val answer = ApiJson.decodeFromJsonElement(ReviewResult.serializer(), fixture["apply_answer"]!!)
        assertEquals("u1", answer.items.first().undoId)
        assertNull(answer.items.last().undoId)
    }
}
