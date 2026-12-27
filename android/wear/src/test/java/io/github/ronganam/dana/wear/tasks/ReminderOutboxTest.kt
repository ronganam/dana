package io.github.ronganam.dana.wear.tasks

import io.github.ronganam.dana.protocol.AgendaReminder
import io.github.ronganam.dana.protocol.DanaSnapshot
import io.github.ronganam.dana.protocol.ReminderTaken
import io.github.ronganam.dana.protocol.SnoozeRequest
import io.github.ronganam.dana.protocol.WatchAgenda
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

class ReminderOutboxTest {
    private val minute = 60_000L
    private fun done(id: String, sentAt: Long = 0) = OutboxItem(id, status = OutboxItem.COMPLETED, at = minute, sentAt = sentAt)
    /** The reminders [open] as read from the server at [read]. */
    private fun snapshot(read: Long, vararg open: String) =
        DanaSnapshot(updatedAt = 1000 * minute, agenda = WatchAgenda(reminders = open.map { AgendaReminder(it, it) }, readAt = read))

    @Test
    fun aDoneIsKeptUntilAListReadSinceTheServerHasIt() {
        val unsent = listOf(done("a"))
        assertEquals(unsent, OutboxRules.settle(unsent, snapshot(100 * minute, "b")))
        assertEquals(unsent, OutboxRules.taken(unsent, ReminderTaken("a", OutboxItem.COMPLETED, 5)))
        val sent = listOf(done("a", sentAt = minute))
        assertEquals(sent, OutboxRules.settle(sent, snapshot(2 * minute, "a")))
        assertTrue(OutboxRules.settle(sent, snapshot(2 * minute, "b")).isEmpty())
        // Without a word from the phone the list is right in the end: it is open again.
        assertTrue(OutboxRules.settle(sent, snapshot(20 * minute, "a")).isEmpty())
        // The server has it: only what was read before that is too old.
        val taken = OutboxRules.taken(sent, ReminderTaken("a", OutboxItem.COMPLETED, 3 * minute))
        assertEquals(taken, OutboxRules.settle(taken, snapshot(3 * minute - 1, "b")))
        assertTrue(OutboxRules.settle(taken, snapshot(3 * minute, "a")).isEmpty())
        // The word on a Done isn't about its Undo.
        val undo = listOf(OutboxItem("a", status = OutboxItem.OPEN, sentAt = minute))
        assertEquals(undo, OutboxRules.taken(undo, ReminderTaken("a", OutboxItem.COMPLETED, 5)))
    }

    @Test
    fun theLastActionCountsAndALateSnoozeKeepsItsTime() {
        val snooze = OutboxItem("a", snooze = SnoozeRequest("a", minutes = 30), at = 0)
        assertEquals(listOf(snooze), OutboxRules.with(listOf(done("a")), snooze))
        assertTrue("\"minutes\":20" in snooze.message(10 * minute).second)
        assertTrue("\"minutes\":1" in snooze.message(90 * minute).second)
        assertTrue(OutboxRules.hidden(listOf(OutboxItem("a", status = OutboxItem.OPEN))).isEmpty())
    }
}
