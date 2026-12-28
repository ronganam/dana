package io.github.ronganam.dana.protocol

import kotlinx.serialization.SerialName
import kotlinx.serialization.Serializable
import kotlinx.serialization.builtins.ListSerializer

/**
 * What the phone sends the watch to show (tiles, complications, cards, the
 * shopping list) and the small requests the watch sends back. Every field has
 * the default the reading side uses when it is missing.
 */

/** A calendar event in the watch's config ([WearConfig.calendarEventsJson]). */
@Serializable
data class WearEvent(
    val id: String = "",
    val summary: String = "",
    val start: String = "",
    val end: String = "",
    @SerialName("all_day") val allDay: Boolean = false,
    val location: String? = null,
) {
    companion object {
        fun encodeList(events: List<WearEvent>): String = WearJson.encodeToString(ListSerializer(serializer()), events)
        /** The events in [text]; empty when it isn't a list of events. */
        fun decodeList(text: String?): List<WearEvent> = ListSerializer(serializer()).decodeOrNull(text ?: "[]").orEmpty()
    }
}

/** A task: the [WearPaths.GET_TASKS] answer and the due tasks in the config ([WearConfig.dueTasksJson]). */
@Serializable
data class WearTaskItem(
    val id: String = "",
    val title: String = "",
    val description: String? = null,
    val priority: String = "medium",
    @SerialName("due_date") val dueDate: String? = null,
    val status: String = "needs_action",
    @SerialName("group_name") val groupName: String? = null,
    @SerialName("group_emoji") val groupEmoji: String? = null,
) {
    companion object {
        fun encodeList(tasks: List<WearTaskItem>): String = WearJson.encodeToString(ListSerializer(serializer()), tasks)
        /** The tasks in [text]; empty when it isn't a list of tasks. */
        fun decodeList(text: String?): List<WearTaskItem> = ListSerializer(serializer()).decodeOrNull(text ?: "[]").orEmpty()
    }
}

/** [WearPaths.CARD]: the caller card, a person before a meeting, the briefing; [WearPaths.CARD_CLEAR] only needs [kind]. */
@Serializable
data class WearCard(
    val kind: String = "",
    val title: String = "",
    val subtitle: String = "",
    val lines: List<String> = emptyList(),
    val ref: String = "",
) {
    fun encode(): String = WearJson.encodeToString(serializer(), this)

    companion object {
        fun decode(text: String): WearCard? = serializer().decodeOrNull(text)
    }
}

/** [WearPaths.SUGGESTION_ACTION]: accept or dismiss a suggestion from the Waiting tile. */
@Serializable
data class SuggestionAction(val id: String, val action: String = "") {
    fun encode(): String = WearJson.encodeToString(serializer(), this)

    companion object {
        fun decode(text: String): SuggestionAction? = serializer().decodeOrNull(text)
    }
}

/** The phone's answer to [SuggestionAction]. */
@Serializable
data class SuggestionActionReply(val success: Boolean = false, val id: String = "") {
    fun encode(): String = WearJson.encodeToString(serializer(), this)
}

/** One item to buy, as the phone's snapshot sends it. */
@Serializable
data class ShopItem(
    val id: String = "",
    val name: String = "",
    val quantity: String = "",
    val aisle: String = "",
    @SerialName("aisle_key") val aisleKey: String = "",
)

/**
 * [WearPaths.SHOPPING_ACTION]: tick / untick an item ([id]) or add typed
 * [text], on the list [listId]; [ref] is the watch's own id for the request,
 * sent back with the answer.
 */
@Serializable
data class ShopRequest(
    val action: String = "",
    val id: String? = null,
    @SerialName("list_id") val listId: String = "",
    val text: String? = null,
    val ref: String = "",
) {
    fun encode(): String = WearJson.encodeToString(serializer(), this)

    companion object {
        fun decode(text: String): ShopRequest? = serializer().decodeOrNull(text)
    }
}

/** The phone's answer to a [ShopRequest]: [error] is a sentence to show. */
@Serializable
data class ShopAnswer(
    val ok: Boolean = false,
    val queued: Boolean = false,
    val error: String? = null,
    val ref: String? = null,
) {
    fun encode(): String = WearJson.encodeToString(serializer(), this)

    companion object {
        fun decode(text: String): ShopAnswer? = serializer().decodeOrNull(text)
    }
}

@Serializable
data class SnapshotEvent(val time: String = "", val title: String = "")

@Serializable
data class SnapshotTask(val id: String = "", val title: String = "", val due: String = "")

@Serializable
data class SnapshotSuggestion(val id: String = "", val title: String = "", val source: String = "")

@Serializable
data class SnapshotPerson(
    val id: String = "",
    val name: String = "",
    val initials: String = "",
    val ago: String = "",
    val phone: String = "",
    val open: Int = 0,
    val drifting: Boolean = false,
)

/**
 * One snapshot for the phone's home-screen widgets (pref `widget_snapshot`)
 * and, trimmed ([forWatch]), the watch's tiles and complications
 * ([WearPaths.SNAPSHOT]). The shopping part: what is left to buy in aisle
 * order ([shopping], null when no list is known), how many in all, the list
 * they are on, its version, and whether it can be changed. The live part
 * ([live], [approvals], [liveRev]; `WearLive.kt`) is what is live and what
 * waits for the owner, merged in by the phone's watch bridge, and with it the
 * [day]'s next points (null from an older phone: the watch then shows
 * [events] and [tasks], which an older watch still reads).
 */
@Serializable
data class DanaSnapshot(
    @SerialName("briefing_headline") val briefingHeadline: String? = null,
    @SerialName("briefing_date") val briefingDate: String? = null,
    @SerialName("briefing_points") val briefingPoints: List<String> = emptyList(),
    val events: List<SnapshotEvent> = emptyList(),
    val tasks: List<SnapshotTask> = emptyList(),
    val suggestions: List<SnapshotSuggestion> = emptyList(),
    @SerialName("suggestion_count") val suggestionCount: Int = 0,
    val people: List<SnapshotPerson> = emptyList(),
    /** Null when the phone hasn't counted the Inbox yet. */
    @SerialName("inbox_needs") val inboxNeeds: Int? = null,
    @SerialName("inbox_active") val inboxActive: Int = 0,
    @SerialName("inbox_points") val inboxPoints: List<String> = emptyList(),
    @SerialName("updated_at") val updatedAt: Long = 0,
    @SerialName("shopping_count") val shoppingCount: Int? = null,
    val shopping: List<ShopItem>? = null,
    @SerialName("shopping_list_id") val shoppingListId: String = "",
    @SerialName("shopping_version") val shoppingVersion: Long = 0,
    @SerialName("shopping_can_edit") val shoppingCanEdit: Boolean = true,
    val live: List<WatchLive> = emptyList(),
    val approvals: List<WatchApproval> = emptyList(),
    val day: List<WatchPoint>? = null,
    /** Everything that needs the owner ([WatchLivePart.needs]). */
    val needs: List<WatchNeed>? = null,
    /** What Dana suggests ([WatchLivePart.ideas]). */
    val ideas: List<WatchIdea> = emptyList(),
    @SerialName("live_rev") val liveRev: String = "",
    /** What the watch face shows; null from an older phone. */
    val agenda: WatchAgenda? = null,
    /** When the phone sent it: it comes twice (a message, then a data item), and the older of two is dropped. */
    @SerialName("sent_at") val sentAt: Long = 0,
) {
    fun encode(): String = WearJson.encodeToString(serializer(), this)

    /** The parts the watch shows, kept well under the data-layer message size limit. */
    fun forWatch(): DanaSnapshot = copy(
        briefingPoints = briefingPoints.take(4),
        events = events.take(3),
        tasks = tasks.take(4),
        suggestions = suggestions.take(3),
        people = emptyList(),
        inboxPoints = emptyList(),
        shopping = shopping?.take(40),
        live = live.take(WatchLivePart.MAX_LIVE),
        approvals = approvals.take(WatchLivePart.MAX_APPROVALS),
        day = day?.take(WatchLivePart.MAX_DAY),
        needs = needs?.take(WatchLivePart.MAX_NEEDS),
        ideas = ideas.take(WatchLivePart.MAX_IDEAS),
        agenda = agenda?.let {
            WatchAgenda(it.events.take(WatchAgenda.MAX_EVENTS), it.reminders.take(WatchAgenda.MAX_REMINDERS), it.glances.take(WatchAgenda.MAX_GLANCES), it.readAt)
        },
    )

    /** This snapshot with [part] as its live part (its [liveRev] with it). */
    fun withLive(part: WatchLivePart): DanaSnapshot = copy(live = part.live, approvals = part.approvals, day = part.day, needs = part.needs, ideas = part.ideas, liveRev = part.rev)

    /**
     * Whether it takes the place of [had]: not one the watch already has, or one overtaken on the way. A clock
     * set back on the phone ([had] from the future) doesn't hold it off.
     */
    fun replaces(had: DanaSnapshot?, nowMs: Long): Boolean =
        had == null || sentAt == 0L || sentAt > had.sentAt || had.sentAt > nowMs + 60_000L

    companion object {
        /** The snapshot in [text]; null when there is none or it doesn't read. */
        fun decode(text: String?): DanaSnapshot? = text?.let { serializer().decodeOrNull(it) }
    }
}
