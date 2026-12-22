package io.github.ronganam.dana.now

import io.github.ronganam.dana.data.models.NowBlock
import io.github.ronganam.dana.data.network.NowApi
import io.github.ronganam.dana.ui.screens.now.NewCards
import io.github.ronganam.dana.ui.screens.now.NowModel
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Test

/** The Now cards' pure rules: swipes, the approval's verb, which cards rise in, unknown kinds. */
class NowScreenTest {

    private fun item(json: String) = NowApi.parse("""{"items":[$json]}""").items.single()

    @Test
    fun unknownKindsRenderTheirFactsAndActions() {
        val train = item(
            """{"id":"israel_rail:x1","kind":"israel_rail","source":"Israel Railways","title":"Next train to work · 08:12",
               "why":"Busy · arrives 08:50","primary":{"action":"watch","label":"Watch this train"},
               "secondary":[{"action":"dismiss","label":"Hide"}],"ref":{"type":"train","id":"x1"},
               "blocks":[{"type":"facts","label":"Trip","items":["A → B","38 min, direct"]},{"type":"text","label":"Notice","text":"Works"}],
               "train":{"depart":"2026-11-22T08:12:00+02:00"}}"""
        )
        assertEquals("israel_rail", train.kind)
        assertEquals(listOf("A → B", "38 min, direct"), (train.blocks[0] as NowBlock.Facts).items)
        assertEquals("Works", (train.blocks[1] as NowBlock.Text).text)
        val a = NowModel.rowActions(train)
        assertEquals("watch", a.primary?.action)
        assertEquals("Hide", a.dismiss?.label)
        // No snooze of its own: swiping that way does nothing (never an invented snooze).
        assertNull(a.snooze)
    }

    @Test
    fun swipesUseTheCardsOwnSnoozeAndDismiss() {
        val reminder = item(
            """{"id":"task:1","kind":"reminder","title":"x","primary":{"action":"done","label":"Done"},
               "secondary":[{"action":"snooze","label":"1 h","args":{"minutes":60}},{"action":"snooze","label":"Tonight","args":{"until":"2026-11-22T20:00"}},{"action":"dismiss","label":"Dismiss"}]}"""
        )
        val a = NowModel.rowActions(reminder)
        assertEquals("1 h", a.snooze?.label)
        assertEquals("dismiss", a.dismiss?.action)
        val approval = item("""{"id":"approval:main","kind":"approval","title":"x","primary":{"action":"open","label":"Review","client":true}}""")
        assertNull(NowModel.rowActions(approval).snooze)
        assertNull(NowModel.rowActions(approval).dismiss)
    }

    @Test
    fun anApprovalLeadsWithItsOutcomeVerbAndTheNoAsText() {
        val approval = item(
            """{"id":"approval:main","kind":"approval","source":"Chat · Dana","title":"Send a WhatsApp message to Gal","why":"You asked: “tell Gal”",
               "primary":{"action":"open","label":"Review","client":true},
               "secondary":[{"action":"approve","label":"Approve","args":{"call_id":"c1"}},{"action":"deny","label":"Deny","args":{"call_id":"c1"}}]}"""
        )
        val a = NowModel.rowActions(approval)
        assertEquals("approve", a.primary?.action)
        assertEquals("Send", a.primary?.label)
        assertEquals(listOf("Don't", "Open the chat"), a.overflow.map { it.label })
        assertEquals(listOf("deny", "open"), a.overflow.map { it.action })
        // Closed, the row keeps to its source; open, the request it came from shows too.
        assertEquals("Chat · Dana", NowModel.metaLine(approval, open = false))
        assertEquals("Chat · Dana · You asked: “tell Gal”", NowModel.metaLine(approval, open = true))
        assertEquals("Delete", NowModel.approvalVerb("Delete the reminder ‘Milk’"))
        // Newer servers: the card's own button words, and the request as `asked`.
        val named = item(
            """{"id":"approval:s","kind":"approval","source":"Chat · Dana","title":"Turn on the porch light","asked":"porch light please",
               "primary":{"action":"open","label":"Review","client":true},
               "secondary":[{"action":"approve","label":"Turn it on"},{"action":"deny","label":"Leave it off"}]}"""
        )
        val na = NowModel.rowActions(named)
        assertEquals("Turn it on", na.primary?.label)
        assertEquals("Leave it off", na.overflow.first().label)
        assertEquals("You asked: \u2018\u2068porch light please\u2069\u2019", named.why)
        assertEquals("Turn on", NowModel.approvalVerb("Turn on the living room light"))
        assertEquals("Approve", NowModel.approvalVerb("Rename the project"))
    }

    @Test
    fun howOldTheAnswerIs() {
        val t = 1_000_000_000L
        assertEquals("Updated just now", NowModel.updatedAgo(t, t + 30_000))
        assertEquals("Updated 2 min ago", NowModel.updatedAgo(t, t + 150_000))
        assertEquals("Updated 3 h ago", NowModel.updatedAgo(t, t + 3 * 3_600_000L))
    }

    @Test
    fun onlyNewCardsRiseIn() {
        val n = NewCards()
        assertEquals(emptySet<String>(), n.fresh(emptyList()))
        // The first look (cache or first answer) has the arrival animation instead.
        assertEquals(emptySet<String>(), n.fresh(listOf("a", "b")))
        assertEquals(setOf("c"), n.fresh(listOf("a", "b", "c")))
        // "b" acted on, then back after Undo: not new.
        assertEquals(emptySet<String>(), n.fresh(listOf("a", "c")))
        assertEquals(emptySet<String>(), n.fresh(listOf("a", "b", "c")))
    }
}
