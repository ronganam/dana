package io.github.ronganam.dana.loops

import io.github.ronganam.dana.data.models.Loop
import io.github.ronganam.dana.data.models.LoopCounts
import io.github.ronganam.dana.data.network.ApiJson
import io.github.ronganam.dana.data.network.LoopsApi
import io.github.ronganam.dana.ui.viewmodels.LoopMath
import kotlinx.serialization.json.JsonObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test
import java.time.LocalDate

/** Contract + unit tests for Open loops against `server/tests/fixtures/loops_web.json`. */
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
    fun primaryActionAndCountsMath() {
        val openMe = Loop(
            id = "1", direction = "waiting_on_me", state = "open", source = "notification", sourceId = "n1",
            who = "Dor Example", personId = null, app = "WhatsApp", title = "Reply to Dor Example", detail = "Ping?",
            deadline = "2026-12-06", count = 1, proposal = "Dor wrote after this", closedBy = null,
            openedAt = "2026-12-05T08:00:00Z", closedAt = null, snoozedUntil = null
        )
        assertEquals("done" to "Done", LoopMath.primary(openMe))
        assertEquals("restore" to "Restore", LoopMath.primary(openMe.copy(state = "dismissed")))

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
