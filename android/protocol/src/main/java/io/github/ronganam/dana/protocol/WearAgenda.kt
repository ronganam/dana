package io.github.ronganam.dana.protocol

import kotlinx.serialization.SerialName
import kotlinx.serialization.Serializable

/**
 * What the watch face shows (docs/watch-face.md): the coming days' events, the reminders worth a
 * place on the wrist and the add-ons' glances (the next trains), inside the snapshot
 * ([DanaSnapshot.agenda]). All times are epoch milliseconds, and enough lies ahead that the watch
 * moves from one thing to the next by itself, without the phone.
 */
@Serializable
data class WatchAgenda(
    val events: List<AgendaEvent> = emptyList(),
    val reminders: List<AgendaReminder> = emptyList(),
    val glances: List<AgendaGlance> = emptyList(),
    /** When the phone began the server read these reminders come from (its clock); 0 from an older phone. A read that failed leaves it. */
    @SerialName("read_at") val readAt: Long = 0,
) {
    companion object {
        const val MAX_EVENTS = 24
        const val MAX_REMINDERS = 12
        const val MAX_GLANCES = 12
        /** How far ahead the events go. */
        const val DAYS = 7L
        const val MAX_TITLE = 80
    }
}

/** A calendar event. [allDay]: [start] and [end] are the midnights around its days. */
@Serializable
data class AgendaEvent(
    val title: String = "",
    val start: Long = 0,
    val end: Long = 0,
    @SerialName("all_day") val allDay: Boolean = false,
    val place: String = "",
)

/**
 * An open reminder, most worth showing first. [at]: when it asks (0: no time); [timed] false: only
 * the day is known, and [at] is that day's midnight. [moment]: what it waits for when that isn't a
 * time: `home`, `wake`, `car`, `place`, or "".
 */
@Serializable
data class AgendaReminder(
    val id: String = "",
    val title: String = "",
    val at: Long = 0,
    val timed: Boolean = false,
    val moment: String = "",
)

/**
 * One line an add-on keeps at hand (server `@addon.glance`): "17:42", "home", with more in [note]
 * ("platform 3 · 4 min late") where there is room. It is shown until [at] (its moment: the train leaves); several of one [source] follow each other.
 */
@Serializable
data class AgendaGlance(
    val source: String = "",
    val icon: String = "",
    val title: String = "",
    val text: String = "",
    val note: String = "",
    val at: Long = 0,
)
