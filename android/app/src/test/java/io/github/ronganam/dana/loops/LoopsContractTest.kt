package io.github.ronganam.dana.loops

import io.github.ronganam.dana.data.models.Loop
import io.github.ronganam.dana.data.models.LoopCounts
import io.github.ronganam.dana.data.network.ApiJson
import io.github.ronganam.dana.data.network.LoopsApi
import io.github.ronganam.dana.data.network.NowApi
import io.github.ronganam.dana.ui.screens.now.DraftModel
import io.github.ronganam.dana.ui.screens.now.NowModel
import io.github.ronganam.dana.ui.screens.loops.WaitingKind
import io.github.ronganam.dana.ui.screens.loops.WaitingModel
import io.github.ronganam.dana.ui.viewmodels.LoopMath
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test
import java.time.LocalDate

/** Contract + unit tests for Waiting against `server/tests/fixtures/loops_web.json`. */
class LoopsContractTest {

    private val fixture: JsonObject by lazy {
        ApiJson.parseToJsonElement(javaClass.classLoader!!.getResource("loops_web.json")!!.readText()) as JsonObject
    }

    @Test
    fun parsesServerListFixture() {
        val page = LoopsApi.parse(fixture.getValue("list").toString())
        assertEquals(3, page.loops.size)
        assertEquals(LoopCounts(waitingOnMe = 1, waitingOnThem = 2, proposals = 2, snoozed = 0, done = 3, dismissed = 0), page.counts)

        val callLoop = page.loops.first()
        assertEquals("waiting_on_them", callLoop.direction)
        assertFalse(callLoop.onMe)
        assertTrue(callLoop.isOpen)
        assertEquals("call", callLoop.source)
        assertEquals("call-1", callLoop.sourceId)
        assertEquals("Noa Example", callLoop.who)
        assertEquals("Send the quote by Thursday", callLoop.title)
        assertEquals("Noa Example wrote after this", callLoop.proposal)

        val meLoop = page.loops.last()
        assertTrue(meLoop.onMe)
        assertEquals("WhatsApp", meLoop.app)
        assertEquals("Reply to Dor Example", meLoop.title)
        assertNull(meLoop.proposal)
        assertNull(callLoop.draft)
        val draft = meLoop.draft!!
        assertEquals(meLoop.id, draft.loopId)
        assertEquals("loop:${meLoop.id}", meLoop.cardId)
        assertEquals(listOf("Yes", "Not yet"), draft.options.map { it.label })
    }

    @Test
    fun theDaysCardHoldsThePreparedAnswerInTheLoopsOption() {
        val card = NowApi.parse("""{"items":[${fixture.getValue("now_card")}]}""").items.single()
        val mine = NowModel.checkBlocks(card).first().options.single()
        assertEquals("Did you see the plans?", mine.detail)
        val draft = mine.draft!!
        assertEquals((mine.value as JsonPrimitive).content, draft.loopId)
        assertEquals("To Dor Example · WhatsApp", DraftModel.toWords(draft))
        assertEquals(listOf("Yes" to "Yes, I looked at them last night. The kitchen", "Not yet" to "Not yet, I'll look tonight"), draft.options.map { it.label to it.text })
        assertEquals("You need to add: what you think of the kitchen", DraftModel.missingWords(draft))
        assertEquals("2026-12-05T10:59:10+00:00", draft.madeAt)
        assertEquals("each drawn once, under its loop", listOf(draft), NowModel.drafts(card))
        // The loops that wait for others have none.
        assertTrue(NowModel.checkBlocks(card)[1].options.all { it.draft == null && it.detail == null })
    }

    @Test
    fun whoWaitsIsOnePersonWithEverythingOpen() {
        val card = NowApi.parse("""{"items":[${fixture.getValue("now_card")}]}""").items.single()
        val page = LoopsApi.parse(fixture.getValue("list").toString()).loops
        assertEquals("the card has the page's loops", page.map { it.id }.toSet(), card.loops.map { it.id }.toSet())
        val question = page.single { it.onMe }.copy(personId = null)
        val call = question.copy(id = "2", who = "dor example ", source = "missed_call", detail = "", count = 2)
        val noa = page.first()
        val people = WaitingModel.people(listOf(noa, question, call), focus = "2")
        assertEquals("the one a notification led to stands first", listOf(listOf("2", question.id), listOf(noa.id)), people.map { p -> p.loops.map { it.id } })
        assertEquals("https://wa.me/972500000011", people.first().chat)
        assertNull("a call alone has no chat", people.last().chat)
        assertEquals(listOf(WaitingKind.MISSED_CALL, WaitingKind.MESSAGE), people.first().loops.map(WaitingModel::kind))
        assertEquals(WaitingKind.PROMISE, WaitingModel.kind(noa))
        assertTrue(WaitingModel.line(call).startsWith("2 missed calls · "))
    }

    @Test
    fun parsesServerActFixture() {
        val act = LoopsApi.parseAct(fixture.getValue("act").toString())
        assertEquals("Dismissed", act.message)
        assertNotNull(act.undoId)
        val loop = act.loop!!
        assertEquals("dismissed", loop.state)
        assertFalse(loop.isOpen)
        assertEquals("you", loop.closedBy)
        assertNull(loop.proposal)
    }

    @Test
    fun countsMathAndTheClosedLine() {
        val openMe = Loop(
            id = "1", direction = "waiting_on_me", state = "open", source = "notification", sourceId = "n1",
            who = "Dor Example", personId = null, app = "WhatsApp", title = "Reply to Dor Example", detail = "Ping?",
            deadline = "2026-12-06", count = 1, proposal = "Dor wrote after this", closedBy = null,
            openedAt = "2026-12-05T08:00:00Z", closedAt = null, snoozedUntil = null
        )
        val counts = LoopCounts(waitingOnMe = 2, waitingOnThem = 1, proposals = 1, snoozed = 0, done = 3, dismissed = 0)
        val afterDone = LoopMath.afterAct(counts, openMe, "done")
        assertEquals(1, afterDone.waitingOnMe)
        assertEquals(0, afterDone.proposals)
        assertEquals(4, afterDone.done)

        val afterRestore = LoopMath.afterAct(afterDone, openMe.copy(state = "done", proposal = null), "restore")
        assertEquals(2, afterRestore.waitingOnMe)
        assertEquals(3, afterRestore.done)

        val meta = LoopMath.meta(openMe) { "3h ago" }
        assertTrue(meta.contains("WhatsApp"))
        assertTrue(meta.contains("due 2026-12-06"))
        assertEquals("tomorrow 08:00", LoopMath.untilText("2026-12-06T08:00:00", LocalDate.of(2026, 12, 5)))
    }
}
