package io.github.ronganam.dana.data.wear

import io.github.ronganam.dana.data.network.ApiJson
import io.github.ronganam.dana.data.network.text
import io.github.ronganam.dana.protocol.WatchAnswer
import io.github.ronganam.dana.protocol.WatchReply
import io.github.ronganam.dana.protocol.WatchTalk
import io.github.ronganam.dana.push.ReadyAnswer
import io.github.ronganam.dana.push.ShadeAct
import io.github.ronganam.dana.push.ShadeNeed
import io.github.ronganam.dana.push.ShadeState
import kotlinx.serialization.json.JsonObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

/** The server's cards for the watch, from its own payloads. */
class WearMomentsTest {
    private fun event(file: String) = ApiJson.parseToJsonElement(javaClass.classLoader!!.getResource(file)!!.readText()) as JsonObject
    private fun json(text: String) = ApiJson.parseToJsonElement(text) as JsonObject

    @Test fun twoAnswersEachWithAllItsWords() {
        val card = WearMoments.cardOf(event("answer_push_web.json"))!!
        val m = WearMoments.toWatch(card, at = 7, buzz = true)
        assertEquals("Noa asks", m.kicker)
        assertEquals(listOf("Yes" to "Yes, see you there", "No" to "Sorry, I can't"), m.options.map { it.label to it.text })
        assertEquals(WatchTalk("loop", "l1", "Are you free tomorrow?"), m.talk)
        assertTrue(m.no.isEmpty() && !m.full && m.at == 7L)
        val act = WearMoments.actOf(card, WatchAnswer(WatchAnswer.MOMENT, m.id, WatchAnswer.OPTION, "7", step = 1))!!
        assertEquals("send_draft", act.text("action"))
        assertEquals("Sorry, I can't", (act["args"] as JsonObject).text("text"))
        assertNull(WearMoments.actOf(card, WatchAnswer(WatchAnswer.MOMENT, m.id, WatchAnswer.OPTION, "7", step = 2)))
        assertNull("it has no \"no\"", WearMoments.actOf(card, WatchAnswer(WatchAnswer.MOMENT, m.id, WatchAnswer.NO, "7")))
    }

    @Test fun isItDone() {
        val event = event("task_done_push_web.json")
        val card = WearMoments.cardOf(event)!!
        val m = WearMoments.toWatch(card, 1, buzz = true)
        assertEquals(listOf("Done?", "Done", "Not yet"), listOf(m.kicker, m.options.single().label, m.no))
        assertEquals(listOf(ShadeAct("taskdone:t1", "done", "Done"), ShadeAct("taskdone:t1", "dismiss", "Not yet")), WearMoments.acts(event))
        assertTrue("words to send need the whole button", WearMoments.acts(event("answer_push_web.json")).isEmpty())
    }

    @Test fun aCallsSuggestionsAreACardEach() {
        val event = event("suggestions_push_web.json")
        val cards = WearMoments.cardsOf(event)
        val m = cards.map { WearMoments.toWatch(it, 1, buzz = true) }
        assertEquals(setOf("sug:s1", "sug:s2"), m.map { it.id }.toSet())
        assertTrue(m.all { it.options.single().label == "Add" && it.options.single().text.isNotBlank() && it.no == "No" && it.talk?.kind == "suggestion" })
        assertEquals("accept", WearMoments.actOf(cards[0], WatchAnswer(WatchAnswer.MOMENT, m[0].id, WatchAnswer.OPTION, "1"))!!.text("action"))
        assertNull("several: the phone's one notification has no button of one of them", WearMoments.cardOf(event))
        val kept = cards.associate { it.text("id")!! to WearMoments.Kept(it, 1, "call:call1") } + ("idea:i1" to WearMoments.Kept(cards[0], 1))
        assertEquals(listOf("sug:s2"), WearMoments.answered(kept, setOf("s1")))
        assertTrue("the call stays on the list while the other one waits", !WearMoments.last(kept, "sug:s1") && WearMoments.last(kept - "sug:s2", "sug:s1"))
        assertTrue("about nothing on the list", !WearMoments.last(kept, "idea:i1"))
    }

    @Test fun whatWasLeftOn() {
        val card = WearMoments.cardOf(event("left_on_push_web.json"))!!
        val m = WearMoments.toWatch(card, 1, buzz = false)
        assertEquals("Leave on", m.no)
        assertEquals(ShadeState.millis("2026-12-30T11:00:00+02:00"), m.until)
        assertEquals("keep", WearMoments.actOf(card, WatchAnswer(WatchAnswer.MOMENT, m.id, WatchAnswer.NO, "1"))!!.text("action"))
        assertEquals("off", WearMoments.actOf(card, WatchAnswer(WatchAnswer.MOMENT, m.id, WatchAnswer.OPTION, "1"))!!.text("action"))
    }

    @Test fun aWaySomewhereOpensOnThePhone() {
        val e = json("""{"wrist":{"id":"leave-1","title":"Leave now","full":true,"options":[{"label":"Navigate","navigate":"12 Main St, Springfield"}]}}""")
        val m = WearMoments.toWatch(WearMoments.cardOf(e)!!, 1, true)
        assertTrue(m.full)
        assertEquals("dana://go?to=12%20Main%20St%2C%20Springfield", m.options.single().phone)
        assertEquals(WearMoments.Way("Navigate", "12 Main St, Springfield"), WearMoments.way(e))
        assertNull(WearMoments.way(event("answer_push_web.json")))
        assertNull(WearMoments.cardOf(json("""{"title":"x"}""")))
    }

    @Test fun aCardGoesWhenItsThingLeavesTheList() {
        val card = WearMoments.cardOf(event("answer_push_web.json"))!!
        val at = ShadeState.millis("2026-12-30T10:00:00+02:00")
        val kept = mapOf("a" to WearMoments.Kept(card, at - 1, "loop:l1"), "later" to WearMoments.Kept(card, at + 1, "loop:l2"),
            "listed" to WearMoments.Kept(card, at - 1, "loop:l3"), "ideas" to WearMoments.Kept(card, at - 1))
        val state = ShadeState(at = "2026-12-30T10:00:00+02:00", needs = listOf(ShadeNeed(key = "loop:l3", title = "x")))
        assertEquals(listOf("a"), WearMoments.settled(kept, state))
        assertTrue(WearMoments.settled(kept, state.copy(partial = true)).isEmpty())
    }

    @Test fun aNeedOnTheWatchHasTheAnswersAndAChat() {
        val answer = event("answer_push_web.json")["answer"] as JsonObject
        val n = WatchLiveBridge.needsOf(ShadeState(needs = listOf(ShadeNeed(key = "loop:l1", title = "Answer Noa", answer = answer), ShadeNeed(key = "note:n1", title = "x")))).first()
        assertEquals(listOf(WatchReply("Yes", "Yes, see you there"), WatchReply("No", "Sorry, I can't")), n.replies)
        assertEquals("2026-12-05T11:30:00+00:00", n.madeAt)
        assertEquals(WatchTalk("loop", "l1", "Answer Noa"), n.talk)
    }

    @Test fun whenTwoAnswersDoNotFitTheFirstStandsAlone() {
        fun event(a: String, b: String, long: String) =
            json("""{"answer":{"loop_id":"l1","to":"Noa","made_at":"T","options":[{"label":"$a","text":"$long a"},{"label":"$b","text":"$long b"}]}}""")
        val long = "word ".repeat(40).trim()
        assertEquals(1, ReadyAnswer.written(event("At seven", "At eight", long), "When?")!!.first.options.size)
        assertEquals("never one side of a yes and no", 0, ReadyAnswer.written(event("Yes", "No", long), "When?")!!.first.options.size)
        assertEquals(2, ReadyAnswer.written(event("At seven", "At eight", "fine"), "When?")!!.first.options.size)
    }
}
