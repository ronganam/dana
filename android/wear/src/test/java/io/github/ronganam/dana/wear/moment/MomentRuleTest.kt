package io.github.ronganam.dana.wear.moment

import io.github.ronganam.dana.protocol.WatchAnswer
import io.github.ronganam.dana.protocol.WatchMoment
import io.github.ronganam.dana.protocol.WatchMomentOption
import io.github.ronganam.dana.protocol.WatchNeed
import io.github.ronganam.dana.protocol.WatchNeedAct
import io.github.ronganam.dana.protocol.WatchReply
import io.github.ronganam.dana.wear.live.AnswerState
import io.github.ronganam.dana.wear.live.WaitingEntry
import io.github.ronganam.dana.wear.live.WaitingModel
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotEquals
import org.junit.Assert.assertTrue
import org.junit.Test

class MomentRuleTest {
    private val card = WatchMoment(id = "ideas", title = "Dinner at 20:00", at = 10)

    @Test fun aNewerCardTakesTheOlderOnesPlace() {
        assertTrue(MomentRule.shows(null, card, 100))
        assertTrue(MomentRule.shows(card, card.copy(at = 11), 100))
        assertFalse("the same one again", MomentRule.shows(card, card, 100))
        assertFalse("one that came late", MomentRule.shows(card, card.copy(at = 9), 100))
    }

    @Test fun oneWhoseTimeIsOverIsNotShown() {
        assertFalse(MomentRule.shows(null, card.copy(until = 100), 100))
        assertTrue(MomentRule.shows(null, card.copy(until = 101), 100))
        assertFalse(MomentRule.shows(null, card.copy(title = ""), 100))
    }

    @Test fun afterAnAnswerTheNextOneWaitingComes() {
        val cards = listOf(card, card.copy(id = "b", at = 12), card.copy(id = "a", at = 11), card.copy(id = "over", at = 5, until = 100), card.copy(id = "pressed", at = 6))
            .associateBy { it.id }
        val answers = mapOf(WaitingModel.momentKey(cards.getValue("pressed")) to AnswerState.Done(50), WaitingModel.momentKey(cards.getValue("a")) to AnswerState.Failed("no"))
        assertEquals(listOf("a", "b"), MomentRule.waiting(cards, card.id, answers, 100).map { it.id })
        assertTrue(MomentRule.waiting(mapOf(card.id to card), card.id, emptyMap(), 100).isEmpty())
    }

    @Test fun everyWordAButtonSendsStandsOverTheButtons() {
        val two = card.copy(kicker = "Noa asks", options = listOf(WatchMomentOption("Yes", "See you there"), WatchMomentOption("No", "Sorry, I can't")))
        assertEquals("Noa asks\nYes: \u2068See you there\u2069\nNo: \u2068Sorry, I can't\u2069", MomentRule.words(two))
        assertEquals("Today, 20:00", MomentRule.words(card.copy(options = listOf(WatchMomentOption("Add", "Today, 20:00")))))
    }

    @Test fun anAnswerToAnOlderCardSaysNothingAboutTheNewOne() =
        assertNotEquals(WaitingModel.momentKey(card), WaitingModel.momentKey(card.copy(at = 11)))

    @Test fun aNeedOffersItsPreparedAnswersWithAllTheirWords() {
        val need = WatchNeed("loop:l1", "Answer Noa", "Are you free?", listOf(WatchNeedAct("loop:l1", "done", "Done")),
            listOf(WatchReply("Yes", "Yes, see you there"), WatchReply("No", "Sorry, I can't")), "T1")
        val buttons = WaitingModel.buttons(WaitingEntry.Need(need), "Approve", "Deny")
        assertEquals(listOf("Yes, see you there", "Sorry, I can't", ""), buttons.map { it.words })
        assertEquals(WatchAnswer(WatchAnswer.NEED, "loop:l1", WatchAnswer.SEND, "T1", step = 1), buttons[1].answer)
    }
}
