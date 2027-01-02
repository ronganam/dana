package io.github.ronganam.dana

import io.github.ronganam.dana.data.network.ApiJson
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.serialization.Serializable
import kotlinx.serialization.builtins.ListSerializer
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.decodeFromJsonElement

/**
 * One reminder that rings: an entry of a `reminder` push event's `reminders`
 * (server `docs/notifications.md`). [triggerType] is time, location_arrive,
 * location_leave, car_enter, car_leave, train_enter, train_leave, wake or watch; [text] is what the
 * server says about why it rang (a watch's words).
 */
@Serializable
data class RingingReminder(
    val taskId: String = "",
    val taskTitle: String = "Reminder",
    val priority: String = "medium",
    val triggerType: String = "time",
    val text: String? = null,
    val watchId: String? = null,
    /** What it is in the list of what needs the user (`task:<id>`; server docs/shade.md). */
    val need: String? = null,
    /** Where it belongs: "need" rings, "know" is only in the quiet notification; null from an older server. */
    val lane: String? = null,
) {
    companion object {
        /**
         * The reminders of one `reminder` event, in the server's order: its
         * `reminders`, or the event's own fields when the server sends none.
         * Entries without a task id are left out, and those that are only good to know.
         */
        fun fromEvent(data: JsonObject): List<RingingReminder> {
            val listed = (data["reminders"] as? JsonArray).orEmpty()
                .mapNotNull { runCatching { ApiJson.decodeFromJsonElement<RingingReminder>(it) }.getOrNull() }
            val all = listed.ifEmpty { listOfNotNull(runCatching { ApiJson.decodeFromJsonElement<RingingReminder>(data) }.getOrNull()) }
            return all.filter { it.taskId.isNotBlank() && it.lane != "know" }.distinctBy { it.taskId }
        }

        /** A list of reminders as one string (an intent extra). */
        fun encode(reminders: List<RingingReminder>): String = ApiJson.encodeToString(ListSerializer(serializer()), reminders)

        /** [encode]'s reading; empty when [text] is not one. */
        fun decode(text: String?): List<RingingReminder> =
            text?.let { runCatching { ApiJson.decodeFromString(ListSerializer(serializer()), it) }.getOrNull() }.orEmpty()
    }
}

/** What the alarm does when reminders join the set. */
enum class Ring {
    /** Nothing was ringing: start the alarm. */
    START,
    /** The user already silenced the alarm: a short buzz. */
    BUZZ,
    /** The alarm is ringing, or nothing new came. */
    NONE,
}

/**
 * The reminders that ring now, by task id, in the order they came (the server
 * sends high priority first). One alarm for the set: [join] says whether it
 * starts, and [silence] (the user touched the screen's actions) turns later
 * arrivals into a buzz until the set is empty again.
 */
class RingingSet {
    private val state = MutableStateFlow<List<RingingReminder>>(emptyList())

    /** The reminders that ring now. */
    val reminders: StateFlow<List<RingingReminder>> = state.asStateFlow()

    /** The user silenced the alarm of this set. */
    var silenced: Boolean = false
        private set

    /** Add [arrivals]; a task already ringing keeps its place and takes the new words. */
    @Synchronized
    fun join(arrivals: List<RingingReminder>): Ring {
        val now = state.value
        val known = now.map { it.taskId }.toSet()
        val fresh = arrivals.filter { it.taskId.isNotBlank() && it.taskId !in known }.distinctBy { it.taskId }
        val updated = arrivals.associateBy { it.taskId }
        state.value = now.map { updated[it.taskId] ?: it } + fresh
        return when {
            fresh.isEmpty() -> Ring.NONE
            now.isEmpty() -> { silenced = false; Ring.START }
            silenced -> Ring.BUZZ
            else -> Ring.NONE
        }
    }

    /**
     * The screen opens with [arrivals]; [again]: Android made it anew with the intent it was first opened with. What
     * was handled since stays handled then, unless the process died too and the intent is all there is.
     */
    @Synchronized
    fun open(arrivals: List<RingingReminder>, again: Boolean): Ring =
        if (again && state.value.isNotEmpty()) Ring.NONE else join(arrivals)

    /** Take one reminder off (done, snoozed, cleared by the server or the watch); true when none is left. */
    @Synchronized
    fun remove(taskId: String): Boolean {
        state.value = state.value.filterNot { it.taskId == taskId }
        if (state.value.isEmpty()) silenced = false
        return state.value.isEmpty()
    }

    /** Take every reminder off (the screen was dismissed). */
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

/** The phone's one set of ringing reminders ([ReminderActivity] shows it). */
val RingingReminders: RingingSet = RingingSet()

/** Why a reminder rang, in words, from its trigger type ("Getting into the car"). */
fun triggerWords(triggerType: String): String = when (triggerType.lowercase()) {
    "time" -> "On time"
    "location_arrive" -> "Arriving"
    "location_leave" -> "Leaving"
    "car_enter" -> "Getting into the car"
    "car_leave" -> "Getting out of the car"
    "train_enter" -> "On the train"
    "train_leave" -> "Off the train"
    "wake" -> "On waking"
    "watch" -> "A watch"
    else -> triggerType.replace("_", " ").replaceFirstChar { it.uppercase() }
}
