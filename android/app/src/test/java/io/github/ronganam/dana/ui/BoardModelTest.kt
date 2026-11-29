package io.github.ronganam.dana.ui

import io.github.ronganam.dana.data.models.PhoneNotification
import io.github.ronganam.dana.ui.viewmodels.BoardArrangement
import io.github.ronganam.dana.ui.viewmodels.BoardColumn
import io.github.ronganam.dana.ui.viewmodels.BoardModel
import io.github.ronganam.dana.ui.viewmodels.BoardState
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

class BoardModelTest {

    private fun n(
        id: String, bucket: String = "normal", postedAt: String = "2026-11-30T10:00:00", priority: String = "normal",
        title: String? = "Title", sender: String? = null, conversation: String? = null, snoozedUntil: String? = null
    ) = PhoneNotification(
        id = id, key = "k$id", packageName = "app", appName = "App", title = title, text = "text", sender = sender,
        conversation = conversation, isGroup = false, postedAt = postedAt, status = "active", removedReason = null,
        triageStatus = "done", category = null, categoryEmoji = "", priority = priority, bucket = bucket,
        escalated = false, suggestions = emptyList(), snoozedUntil = snoozedUntil
    )

    private val items = listOf(
        n("a", "needs_you", "2026-11-30T09:00:00", "important"),
        n("b", "normal", "2026-11-30T11:00:00"),
        n("c", "dismiss", "2026-11-30T08:00:00", "noise"),
        n("d", "normal", "2026-11-30T12:00:00"),
        n("e", "weird", "2026-11-30T07:00:00"),
        n("f", "normal", "2026-11-30T13:00:00", snoozedUntil = "2026-11-30T15:00:00")
    )

    @Test
    fun columnsAreDanasSortNewestFirst() {
        val cols = BoardModel.columns(items, BoardState())
        assertEquals(listOf(BoardColumn.NEEDS_YOU, BoardColumn.CAN_WAIT, BoardColumn.NOISE), cols.keys.toList())
        assertEquals(listOf("a"), cols.getValue(BoardColumn.NEEDS_YOU).map { it.id })
        // Newest first; an unknown bucket is Can wait; snoozed ones are left out.
        assertEquals(listOf("d", "b", "e"), cols.getValue(BoardColumn.CAN_WAIT).map { it.id })
        assertEquals(listOf("c"), cols.getValue(BoardColumn.NOISE).map { it.id })
        assertTrue(BoardModel.columns(emptyList(), BoardState()).values.all { it.isEmpty() })
    }

    @Test
    fun hiddenAndMovedApplyAtOnce() {
        var s = BoardModel.hide(BoardState(), listOf("b"))
        s = BoardModel.move(s, listOf("c"), "needs_you")
        s = BoardModel.move(s, listOf("a"), "dismiss")
        val cols = BoardModel.columns(items, s)
        assertEquals(listOf("c"), cols.getValue(BoardColumn.NEEDS_YOU).map { it.id })
        assertEquals(listOf("d", "e"), cols.getValue(BoardColumn.CAN_WAIT).map { it.id })
        assertEquals(listOf("a"), cols.getValue(BoardColumn.NOISE).map { it.id })
        // Priority as the server leaves it: Needs you raises, the others lower.
        assertEquals("important", cols.getValue(BoardColumn.NEEDS_YOU).single().priority)
        assertEquals("normal", cols.getValue(BoardColumn.NOISE).single().priority)
        // Failure / undo puts them back.
        val back = BoardModel.unmove(BoardModel.show(s, listOf("b")), listOf("a", "c"))
        assertEquals(BoardModel.columns(items, BoardState()), BoardModel.columns(items, back))
    }

    @Test
    fun reconcileDropsWhatTheServerConfirmed() {
        val s = BoardState(hidden = setOf("b", "gone"), moved = mapOf("c" to "needs_you", "d" to "dismiss", "x" to "normal"))
        val fresh = items.map { if (it.id == "c") it.copy(bucket = "needs_you") else it }
        val r = BoardModel.reconcile(s, fresh)
        // "b" still listed (the clear is in flight) stays hidden; "gone" left the server.
        assertEquals(setOf("b"), r.hidden)
        // "c" is in its new bucket now; "d" not yet; "x" is gone.
        assertEquals(mapOf("d" to "dismiss"), r.moved)
    }

    @Test
    fun selection() {
        var sel = BoardModel.toggle(emptySet(), "a")
        assertEquals(setOf("a"), sel)
        sel = BoardModel.toggle(sel, "a")
        assertTrue(sel.isEmpty())
        sel = BoardModel.selectAll(setOf("a"), listOf("b", "d", "e"))
        assertEquals(setOf("a", "b", "d", "e"), sel)
        // All of a column selected: select all unselects them.
        assertEquals(setOf("a"), BoardModel.selectAll(sel, listOf("b", "d", "e")))
        assertTrue(BoardModel.selectAll(emptySet(), emptyList()).isEmpty())
        val cols = BoardModel.columns(items, BoardModel.hide(BoardState(), listOf("b")))
        assertEquals(setOf("a", "d", "e"), BoardModel.prune(sel + "zzz", cols))
        assertEquals(listOf("a", "d", "e"), BoardModel.selected(sel, cols).map { it.id })
    }

    @Test
    fun arrangementNeedsRoomForThreeColumns() {
        assertEquals(BoardArrangement.PAGER, BoardModel.arrangement(360f))
        assertEquals(BoardArrangement.PAGER, BoardModel.arrangement(540f))   // unfolded portrait stage
        assertEquals(BoardArrangement.PAGER, BoardModel.arrangement(743f))
        assertEquals(BoardArrangement.COLUMNS, BoardModel.arrangement(744f))
        assertEquals(BoardArrangement.COLUMNS, BoardModel.arrangement(770f))  // unfolded landscape, beside the list
    }

    @Test
    fun cardText() {
        assertEquals("Dana · Family", BoardModel.who(n("1", sender = "Dana", conversation = "Family")))
        assertEquals("Dana", BoardModel.who(n("1", sender = "Dana", conversation = "Dana")))
        assertEquals("App", BoardModel.who(n("1")))
        assertEquals("Dana", BoardModel.title(n("1", title = " ", sender = "Dana")))
        assertEquals("App", BoardModel.title(n("1", title = null)))
        assertTrue(BoardModel.flagged(n("1", priority = "urgent")))
        assertTrue(!BoardModel.flagged(n("1", priority = "normal")))
        assertEquals(listOf(BoardColumn.NEEDS_YOU, BoardColumn.NOISE), BoardModel.moveTargets(BoardColumn.CAN_WAIT))
        assertEquals("Cleared 1", BoardModel.countText("Cleared", 1))
        assertEquals("Moved 3 to Noise", BoardModel.countText("Moved", 3, " to Noise"))
    }
}
