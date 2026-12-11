package io.github.ronganam.dana.wear.tasks

import io.github.ronganam.dana.protocol.ReminderAlarm
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow

/** What the watch's alarm does when a reminder joins the set. */
enum class WearRing {
    /** Nothing was ringing: start the alarm. */
    START,
    /** The user already silenced the alarm: a short buzz. */
    BUZZ,
    /** The alarm is ringing, or nothing new came. */
    NONE,
}

/**
 * The reminders that ring on the watch now, by task id, in the order the
 * phone sent them (high priority first). One haptic alarm for the set:
 * [join] says whether it starts, and [silence] (the user is handling the
 * set) turns later arrivals into a buzz until the set is empty again.
 */
class WearRingingSet {
    private val state = MutableStateFlow<List<ReminderAlarm>>(emptyList())

    /** The reminders that ring now. */
    val reminders: StateFlow<List<ReminderAlarm>> = state.asStateFlow()

    /** The user silenced the alarm of this set. */
    var silenced: Boolean = false
        private set

    /** Add [alarm]; a task already ringing keeps its place and takes the new words. */
    @Synchronized
    fun join(alarm: ReminderAlarm?): WearRing {
        if (alarm == null || alarm.taskId.isBlank()) return WearRing.NONE
        val now = state.value
        if (now.any { it.taskId == alarm.taskId }) {
            state.value = now.map { if (it.taskId == alarm.taskId) alarm else it }
            return WearRing.NONE
        }
        state.value = now + alarm
        return when {
            now.isEmpty() -> { silenced = false; WearRing.START }
            silenced -> WearRing.BUZZ
            else -> WearRing.NONE
        }
    }

    /** Take one reminder off (done, snoozed, dismissed, handled on the phone); true when none is left. */
    @Synchronized
    fun remove(taskId: String): Boolean {
        state.value = state.value.filterNot { it.taskId == taskId }
        if (state.value.isEmpty()) silenced = false
        return state.value.isEmpty()
    }

    /** Take every reminder off (the screen closed). */
    @Synchronized
    fun clear() {
        state.value = emptyList()
        silenced = false
    }

    /** The user is handling the set: the alarm stays quiet for it. */
    @Synchronized
    fun silence() {
        silenced = true
    }
}

/** The watch's one set of ringing reminders ([io.github.ronganam.dana.wear.tasks.WearReminderActivity] shows it). */
val WearRinging: WearRingingSet = WearRingingSet()
