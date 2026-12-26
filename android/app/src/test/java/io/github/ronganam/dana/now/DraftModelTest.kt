package io.github.ronganam.dana.now

import io.github.ronganam.dana.data.models.NowBlock
import io.github.ronganam.dana.data.models.NowBlock.Draft.Option
import io.github.ronganam.dana.data.network.NowApi
import io.github.ronganam.dana.ui.screens.now.DraftBusy
import io.github.ronganam.dana.ui.screens.now.DraftEdit
import io.github.ronganam.dana.ui.screens.now.DraftModel
import io.github.ronganam.dana.ui.screens.now.NowModel
import io.github.ronganam.dana.ui.screens.now.ReplyModel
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

    @Test
    fun `only the block sends`() {
        // A button would send words nobody read.
        val block = """{"type":"draft","loop_id":"l1","to":"Noa","options":[{"label":"Yes","text":"Hi"}]}"""
        val item = card("""[{"type":"checks","key":"me","options":[{"label":"Reply to Noa","value":"l1","draft":$block}]}]""")
        assertEquals(listOf("snooze"), NowModel.rowActions(item).overflow.map { it.action })
        assertNull(NowModel.rowActions(card("[$block]", """{"action":"send_draft","label":"Send"}""")).primary)
    }

    @Test
    fun `of several one is open - picked, else typed in, else the first`() {
        val other = served.copy(loopId = "l2")
        val both = listOf(served, other)
        assertEquals("l1", DraftModel.openOne(both, null) { null })
        assertEquals("l2", DraftModel.openOne(both, "gone") { id -> if (id == "l2") DraftModel.typed(other, null, "Mine") else null })
        assertEquals("l1", DraftModel.openOne(both, "l1") { id -> if (id == "l2") DraftModel.typed(other, null, "Mine") else null })
        assertNull(DraftModel.openOne(emptyList(), "l1") { null })
    }

    @Test
    fun `a block with no loop or no text is nothing to send`() {
        val odd = card("""[{"type":"draft","to":"Noa","options":[{"label":"Yes","text":"Hi"}]},{"type":"draft","loop_id":"l1","options":[{"label":"Yes","text":" "}]}]""")
        assertTrue(NowModel.drafts(odd).isEmpty())
        assertTrue(odd.blocks.all { it is NowBlock.Unknown })
    }

    @Test
    fun `a reply to a notification is kept by it, and is never put over the user's own words`() {
        val b = NowApi.parse("""{"items":[{"id":"notif:n1","kind":"notification","title":"Hi","blocks":[],"notification":{"id":"n1","package":"p","suggest":"auto",
            "draft":{"type":"draft","notification_id":"n1","to":"Maya","app":"Pics","options":[{"label":"Reply","text":"Sure"}]}}}]}""").items.single().notification!!
        assertEquals("auto", b.suggest)
        val d = b.draft!!
        assertEquals("notif:n1", d.key)
        assertEquals("l1", served.key)
        assertTrue(ReplyModel.showsDraft(d, own = "", focused = false, chosen = false))
        assertFalse(ReplyModel.showsDraft(d, own = "Mine", focused = false, chosen = false))
        assertFalse(ReplyModel.showsDraft(d, own = "", focused = true, chosen = false))
        assertTrue(ReplyModel.showsDraft(d, own = "Mine", focused = true, chosen = true))
        // Gone from the shade its own button can't send it; an answer to a loop goes in its chat.
        assertFalse("gone from the shade: copied, not sent", ReplyModel.canSend(d, null))
        assertTrue("Dana sends it in its chat", ReplyModel.canSend(served, null))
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
    fun `a screen reader hears to whom an answer goes, and which answer`() {
        assertEquals("Send to Noa on WhatsApp", DraftModel.sendLabel(served))
        assertEquals("Send", DraftModel.sendLabel(served.copy(to = "", app = "")))
        assertEquals("Answer 2 of 2: No", DraftModel.optionLabel(served, 1))
        assertEquals("Answer 1 of 1", DraftModel.optionLabel(served.copy(options = listOf(NowBlock.Draft.Option("", "New words"))), 0))
    }

    @Test
    fun `Send needs a text and nothing under way`() {
        assertTrue(DraftModel.canSend(served, null))
        assertFalse(DraftModel.canSend(served, DraftModel.typed(served, null, "  \n")))
        assertFalse(DraftModel.canSend(served, DraftModel.started(served, null, DraftBusy.SENDING)))
    }
}
