package io.github.ronganam.dana.notifications

import io.github.ronganam.dana.data.network.CapturedNotification
import io.github.ronganam.dana.data.notifications.NotificationOutbox
import io.github.ronganam.dana.data.notifications.RecentContent
import io.github.ronganam.dana.testing.FakeContext
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Rule
import org.junit.Test
import org.junit.rules.TemporaryFolder

/** The same words posted again under the same shade key: a second missed call is news, the shade read again is not. */
class RepostedEntryTest {
    @get:Rule val folder = TemporaryFolder()

    private val recent = RecentContent()
    private val call = "0|com.example.dialer|1|null|10"
    private val door = "0|com.example.dialer|11|null|10"

    @Test fun theSameWordsAreNewOnceTheFirstLeftTheShade() {
        for (reason in listOf(1, 2, 8, 10, 12, 19)) {  // tapped, swiped, by its app, by Dana, with its group, timed out
            recent.isNew(call, "Missed call\u0000Gal")
            recent.removed(call, reason)
            assertTrue("reason $reason", recent.isNew(call, "Missed call\u0000Gal"))
        }
    }

    @Test fun whatIsStillInTheShadeIsNotSentAgain() {
        assertTrue(recent.isNew(call, "Missed call\u0000Gal"))
        assertTrue(recent.isNew(door, "Doorbell"))
        recent.removed(call, 2)
        // The listener reconnects and reads the whole shade again.
        assertFalse(recent.isNew(door, "Doorbell"))
        assertTrue(recent.isNew(door, "Doorbell\u0000twice"))
    }

    @Test fun aSnoozedEntryComesBackAsItWas() {
        recent.isNew(call, "Missed call\u0000Gal")
        recent.removed(call, 18)
        assertFalse(recent.isNew(call, "Missed call\u0000Gal"))
    }

    @Test fun anEntryPostedAgainIsNotCancelledBeforeItWasSent() {
        val context = FakeContext(folder.root)
        NotificationOutbox.addRemoved(context, door, "dana")
        NotificationOutbox.addPosted(context, CapturedNotification(call, "com.example.dialer", "Phone", "Missed call", "Gal", postedAt = 5))
        assertEquals(listOf(door), NotificationOutbox.withoutWaiting(context, listOf(call, door)))
        NotificationOutbox.remove(context, NotificationOutbox.peek(context).ids)
        assertEquals(listOf(call, door), NotificationOutbox.withoutWaiting(context, listOf(call, door)))
    }
}
