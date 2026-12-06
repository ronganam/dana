package io.github.ronganam.dana.now

import io.github.ronganam.dana.data.models.DaySlotInfo
import io.github.ronganam.dana.data.models.DaySlotItem
import io.github.ronganam.dana.data.models.NowBlock
import io.github.ronganam.dana.data.models.NowItem
import io.github.ronganam.dana.ui.screens.now.NowDay
import io.github.ronganam.dana.ui.screens.now.NowModel
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test
import java.time.LocalTime

/** Next with "Today" on top, and an opened row's evidence without its title repeated. */
class NowNextTest {

    @Test
    fun todayComesFirstEventsBeforeReminders() {
        val slots = listOf(
            DaySlotInfo("16", "16:00", listOf(DaySlotItem("Call Gal", "reminder", "16:30", "t2", null))),
            DaySlotInfo("home", "At home", listOf(DaySlotItem("Take out the trash", "reminder", null, "t3", null)))
        )
        val today = listOf(
            DaySlotItem("Pay the electricity", "reminder", null, "t1", null),
            DaySlotItem("Maya's birthday", "event", null, null, "e1", allDay = true)
        )
        val next = NowDay.next(slots, today, LocalTime.of(10, 0))
        assertEquals(listOf("Maya's birthday", "Pay the electricity", "Call Gal", "Take out the trash"), next.map { it.title })
        assertTrue(next[0].today && next[1].today)
        assertTrue(next[2].next)
    }

    @Test
    fun aReminderInBothShowsOnce() {
        val slots = listOf(DaySlotInfo("16", "16:00", listOf(DaySlotItem("Call Gal", "reminder", "16:30", "t2", null))))
        val next = NowDay.next(slots, listOf(DaySlotItem("Call Gal", "reminder", null, "t2", null)), LocalTime.of(10, 0))
        assertEquals(1, next.size)
    }

    private fun item(title: String, blocks: List<NowBlock>) = NowItem(
        id = "notif:1", kind = "notification", source = "WhatsApp · Maya", title = title, why = "",
        primary = null, secondary = emptyList(), schedulable = false, ref = null, notification = null, blocks = blocks
    )

    @Test
    fun anOpenedRowDoesNotRepeatItsTitle() {
        val same = item("Can you pick up the chalk?", listOf(NowBlock.Chat("The chat", listOf(NowBlock.Chat.Message("Can you pick up the chalk?", false, null)))))
        assertTrue(NowModel.evidence(same).isEmpty())
        val named = item("Maya: can you pick up the chalk?", listOf(NowBlock.Chat("The chat", listOf(NowBlock.Chat.Message("can you pick up the chalk", false, "Maya")))))
        assertTrue(NowModel.evidence(named).isEmpty())
        val more = item("Can you pick up the chalk?", listOf(
            NowBlock.Chat("The chat", listOf(NowBlock.Chat.Message("Hi!", false, null), NowBlock.Chat.Message("Can you pick up the chalk?", false, null))),
            NowBlock.Facts("When", listOf("Today 14:02")),
            NowBlock.Choices("Remind me", "triggers", emptyList())
        ))
        assertEquals(2, NowModel.evidence(more).size)
    }
}
