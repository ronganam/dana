package io.github.ronganam.dana

import io.github.ronganam.dana.data.network.ApiJson
import kotlinx.serialization.json.JsonObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

/** The `reminder` push event's reminders, and the set of them that rings (one alarm, one screen). */
class RingingRemindersTest {

    private fun event(json: String): JsonObject = ApiJson.decodeFromString(JsonObject.serializer(), json)

    private fun r(id: String, title: String = "Water the plants") = RingingReminder(id, title)

    @Test
    fun anEventCarriesEveryReminderInTheServersOrder() {
        val got = RingingReminder.fromEvent(event("""
            {"task_id": "t1", "task_title": "Call the garage", "priority": "high", "trigger_type": "car_enter",
             "reminders": [
               {"task_id": "t1", "task_title": "Call the garage", "priority": "high", "trigger_type": "car_enter"},
               {"task_id": "t2", "task_title": "לקנות חלב", "priority": "medium", "trigger_type": "car_enter"},
               {"task_id": "t3", "task_title": "Parcel", "priority": "low", "trigger_type": "watch", "text": "The parcel is out for delivery", "watch_id": "w9", "new_field": 1}
             ]}
        """))
        assertEquals(listOf("t1", "t2", "t3"), got.map { it.taskId })
        assertEquals(RingingReminder("t2", "לקנות חלב", "medium", "car_enter"), got[1])
        assertEquals("The parcel is out for delivery", got[2].text)
        assertEquals("w9", got[2].watchId)
    }

    @Test
    fun anOlderServersEventIsItsOneReminder() {
        val got = RingingReminder.fromEvent(event("""{"task_id": "t1", "task_title": "Call the garage", "priority": "high", "trigger_type": "wake"}"""))
        assertEquals(listOf(RingingReminder("t1", "Call the garage", "high", "wake")), got)
        assertEquals(listOf(RingingReminder("t7")), RingingReminder.fromEvent(event("""{"task_id": "t7"}""")))
    }

    @Test
    fun remindersWithoutATaskOrListedTwiceAreLeftOut() {
        assertTrue(RingingReminder.fromEvent(event("""{"task_title": "No id"}""")).isEmpty())
        val got = RingingReminder.fromEvent(event("""{"task_id": "t1", "reminders": [{"task_id": "t1"}, {"task_id": ""}, {"task_id": "t1"}]}"""))
        assertEquals(listOf("t1"), got.map { it.taskId })
    }

    @Test
    fun theIntentExtraRoundTrips() {
        val list = listOf(RingingReminder("t1", "Call the garage", "high", "car_enter"), RingingReminder("t3", "Parcel", "low", "watch", "Out for delivery", "w9"))
        assertEquals(list, RingingReminder.decode(RingingReminder.encode(list)))
        assertTrue(RingingReminder.decode(null).isEmpty())
        assertTrue(RingingReminder.decode("not json").isEmpty())
    }

    @Test
    fun theFirstArrivalsStartTheAlarmAndLaterOnesJoinWithoutASecondOne() {
        val set = RingingSet()
        assertEquals(Ring.START, set.join(listOf(r("t1"), r("t2"))))
        assertEquals(Ring.NONE, set.join(listOf(r("t3"))))
        assertEquals(listOf("t1", "t2", "t3"), set.reminders.value.map { it.taskId })
    }

    @Test
    fun aTaskNeverRingsTwice() {
        val set = RingingSet()
        set.join(listOf(r("t1"), r("t2")))
        assertEquals(Ring.NONE, set.join(listOf(r("t2", "Water the ferns"))))
        assertEquals(listOf("t1", "t2"), set.reminders.value.map { it.taskId })
        assertEquals("the task keeps its place and takes the new words", "Water the ferns", set.reminders.value[1].taskTitle)
        assertEquals(Ring.NONE, set.join(emptyList()))
    }

    @Test
    fun anArrivalAfterTheUserSilencedTheAlarmOnlyBuzzes() {
        val set = RingingSet()
        set.join(listOf(r("t1")))
        set.silence()
        assertEquals(Ring.BUZZ, set.join(listOf(r("t2"))))
        assertEquals("the same task again is not an arrival", Ring.NONE, set.join(listOf(r("t2"))))
    }

    @Test
    fun clearingOneLeavesTheRestAndClearingTheLastEndsTheSet() {
        val set = RingingSet()
        set.join(listOf(r("t1"), r("t2")))
        set.silence()
        assertFalse(set.remove("t1"))
        assertEquals(listOf("t2"), set.reminders.value.map { it.taskId })
        assertFalse("a task that is not ringing changes nothing", set.remove("t9"))
        assertTrue(set.remove("t2"))
        assertTrue(set.reminders.value.isEmpty())
        assertFalse(set.silenced)
        assertEquals("the next reminder rings in full again", Ring.START, set.join(listOf(r("t3"))))
    }

    @Test
    fun dismissingEndsTheSet() {
        val set = RingingSet()
        set.join(listOf(r("t1"), r("t2")))
        set.silence()
        set.clear()
        assertTrue(set.reminders.value.isEmpty())
        assertEquals(Ring.START, set.join(listOf(r("t1"))))
    }

    @Test
    fun everyTriggerTypeHasItsWords() {
        assertEquals(
            listOf("On time", "Arriving", "Leaving", "Getting into the car", "Getting out of the car", "On waking", "A watch"),
            listOf("time", "location_arrive", "location_leave", "car_enter", "car_leave", "wake", "watch").map(::triggerWords)
        )
        assertEquals("Something new", triggerWords("something_new"))
    }

    @Test
    fun aHandledReminderDoesNotComeBackWhenTheScreenIsMadeAnew() {
        val set = RingingSet()
        val intent = listOf(r("t1"), r("t2"))
        assertEquals(Ring.START, set.open(intent, again = false))
        set.silence()
        set.remove("t1")
        assertEquals(Ring.NONE, set.open(intent, again = true))
        assertEquals(listOf("t2"), set.reminders.value.map { it.taskId })
        // The process died in between: the intent is all there is.
        assertEquals(Ring.START, RingingSet().open(intent, again = true))
    }
}
