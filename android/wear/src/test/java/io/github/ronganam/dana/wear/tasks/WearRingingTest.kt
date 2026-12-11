package io.github.ronganam.dana.wear.tasks

import io.github.ronganam.dana.protocol.ReminderAlarm
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

/** The watch's set of ringing reminders: each forwarded alarm joins it, one haptic alarm for all. */
class WearRingingTest {

    private fun a(id: String, title: String = "Water the plants") = ReminderAlarm(id, title)

    @Test
    fun theFirstAlarmStartsAndLaterOnesJoinInOrder() {
        val set = WearRingingSet()
        assertEquals(WearRing.START, set.join(a("t1")))
        assertEquals(WearRing.NONE, set.join(a("t2")))
        assertEquals(WearRing.NONE, set.join(a("t3")))
        assertEquals(listOf("t1", "t2", "t3"), set.reminders.value.map { it.taskId })
    }

    @Test
    fun aTaskNeverRingsTwice() {
        val set = WearRingingSet()
        set.join(a("t1"))
        assertEquals(WearRing.NONE, set.join(a("t1", "Water the ferns")))
        assertEquals(listOf(a("t1", "Water the ferns")), set.reminders.value)
        assertEquals(WearRing.NONE, set.join(null))
        assertEquals(WearRing.NONE, set.join(a("")))
        assertEquals(1, set.reminders.value.size)
    }

    @Test
    fun anArrivalAfterTheUserSilencedTheAlarmOnlyBuzzes() {
        val set = WearRingingSet()
        set.join(a("t1"))
        set.silence()
        assertEquals(WearRing.BUZZ, set.join(a("t2")))
    }

    @Test
    fun handlingOneLeavesTheRestAndTheLastEndsTheSet() {
        val set = WearRingingSet()
        set.join(a("t1"))
        set.join(a("t2"))
        set.silence()
        assertFalse(set.remove("t1"))
        assertEquals(listOf("t2"), set.reminders.value.map { it.taskId })
        assertTrue(set.remove("t2"))
        assertFalse(set.silenced)
        assertEquals(WearRing.START, set.join(a("t3")))
        set.clear()
        assertTrue(set.reminders.value.isEmpty())
    }
}
