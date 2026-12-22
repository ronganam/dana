package io.github.ronganam.dana.now

import io.github.ronganam.dana.data.models.NowBlock
import io.github.ronganam.dana.data.models.NowBlock.Draft.Option
import io.github.ronganam.dana.data.network.NowApi
import io.github.ronganam.dana.ui.screens.now.DraftBusy
import io.github.ronganam.dana.ui.screens.now.DraftEdit
import io.github.ronganam.dana.ui.screens.now.DraftModel
import io.github.ronganam.dana.ui.screens.now.NowModel
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

/** The answer Dana prepared: its block as the server sends it (the plan's section N) and the field's state. */
class DraftModelTest {
    private fun draft(madeAt: String, vararg texts: String) =
        NowBlock.Draft(null, "l1", "Noa", "WhatsApp", texts.mapIndexed { i, t -> Option(if (i == 0) "Yes" else "No", t) }, emptyList(), madeAt)

    private val served = draft("18:05", "כן, אגיע", "Sorry, I can't")

    private fun card(blocks: String, primary: String = """{"action":"done","label":"Mark done"}""") = NowApi.parse(
        """{"items":[{"id":"loops:open","kind":"loops","title":"Noa is waiting on you","primary":$primary,
            "secondary":[{"action":"redraft","label":"Write another"},{"action":"snooze","label":"Tomorrow"}],"blocks":$blocks}]}"""
    ).items.single()

    private val block = """{"type":"draft","loop_id":"l1","to":"Noa","app":"WhatsApp","made_at":"2026-12-22T18:05:00+02:00",
        "options":[{"label":"Yes","text":"Yes, see you\nat 8"},{"label":"No","text":"Not today"}],"missing":["the address",""]}"""

    @Test
    fun `a prepared answer reads in an option of the loops card and as its own block`() {
        val inOption = card("""[{"type":"checks","label":"Waiting on you","key":"me","options":[
            {"label":"Reply to Noa","value":"l1","draft":$block},{"label":"Reply to Gal","value":"l2"}]}]""")
        val d = NowModel.drafts(inOption).single()
        assertEquals(listOf("Yes" to "Yes, see you\nat 8", "No" to "Not today"), d.options.map { it.label to it.text })
        assertEquals("To Noa · WhatsApp", DraftModel.toWords(d))
        assertEquals("You need to add: the address", DraftModel.missingWords(d))
        assertTrue(NowModel.looseDrafts(inOption).isEmpty())

        // Beside the checks: it goes under the loop it is about; one of no listed loop is drawn after them.
        val beside = card("""[{"type":"checks","key":"me","options":[{"label":"Reply to Noa","value":"l1"}]},$block,
            {"type":"draft","loop_id":"l9","to":"Gal","options":[{"text":"Thanks"}]}]""")
        val option = NowModel.checkBlocks(beside).single().options.single()
        assertEquals("l1", NowModel.draftOf(beside, option)?.loopId)
        assertEquals(listOf("l9"), NowModel.looseDrafts(beside).map { it.loopId })
        // Only the block sends: a button would send words nobody read.
        assertEquals(listOf("snooze"), NowModel.rowActions(beside).overflow.map { it.action })
        assertNull(NowModel.rowActions(card("[$block]", """{"action":"send_draft","label":"Send"}""")).primary)
    }

    @Test
    fun `a block with no loop or no text is nothing to send`() {
        val odd = card("""[{"type":"draft","to":"Noa","options":[{"label":"Yes","text":"Hi"}]},{"type":"draft","loop_id":"l1","options":[{"label":"Yes","text":" "}]}]""")
        assertTrue(NowModel.drafts(odd).isEmpty())
        assertTrue(odd.blocks.all { it is NowBlock.Unknown })
    }

    @Test
    fun `each option keeps what was typed in it`() {
        var e: DraftEdit = DraftModel.typed(served, null, "כן, אגיע בשמונה")
        e = DraftModel.chose(served, e, 1)
        assertEquals("Sorry, I can't", DraftModel.text(served, e))
        e = DraftModel.typed(served, e, "Sorry, tomorrow?")
        e = DraftModel.chose(served, e, 0)
        assertEquals("כן, אגיע בשמונה", DraftModel.text(served, e))
        assertEquals("Sorry, tomorrow?", DraftModel.text(served, DraftModel.chose(served, e, 1)))
    }

    @Test
    fun `a newer text from the server never takes the place of typing`() {
        val newer = draft("19:00", "New words")
        val typed = DraftModel.typed(served, null, "Mine")
        assertEquals("Mine", DraftModel.text(newer, typed))
        assertEquals("the other answer stays with the typed one", "Sorry, I can't", DraftModel.text(newer, DraftModel.chose(newer, typed, 1)))
        // Nothing typed: the server's newest, also when the chosen option is gone from it.
        assertEquals("New words", DraftModel.text(newer, DraftModel.chose(served, null, 1)))
    }

    @Test
    fun `a replaced text is shown until the card carries it, and a later one after`() {
        val typed = DraftModel.typed(served, null, "Mine")
        val e = DraftModel.replaced(served, typed, draft("19:00", "Another"))
        assertEquals("Another", DraftModel.text(served, e))
        assertEquals("Another", DraftModel.text(draft("19:00", "Another"), e))
        assertEquals("Third", DraftModel.text(draft("20:00", "Third"), e))
    }

    @Test
    fun `Send needs a text and nothing under way`() {
        assertTrue(DraftModel.canSend(served, null))
        assertFalse(DraftModel.canSend(served, DraftModel.typed(served, null, "  \n")))
        assertFalse(DraftModel.canSend(served, DraftModel.started(served, null, DraftBusy.SENDING)))
    }
}
