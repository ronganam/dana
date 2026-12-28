package io.github.ronganam.dana.data.models

import io.github.ronganam.dana.data.network.OptString
import io.github.ronganam.dana.data.network.TextList
import kotlinx.serialization.Serializable

/*
 * People, the incoming-call card and the wake briefing
 * (server docs/people.md). Read with ApiJson (data/network/PeopleApi.kt).
 */

@Serializable
data class PersonStats(
    val calls: Int = 0,
    val messages: Int = 0,
    val lastContactAt: OptString = null,
    val lastContactKind: OptString = null,
    val lastContactAgo: String = "",
    val typicalGapDays: Double? = null,
    val daysSince: Int? = null,
    val drifting: Boolean = false
)

@Serializable
data class PersonBrief(val points: TextList = emptyList(), val open: TextList = emptyList(), val updatedAt: OptString = null)

@Serializable
data class Person(
    val id: String = "",
    val name: String = "",
    val initials: String = "?",
    val relation: String = "",
    val phones: TextList = emptyList(),
    val aliases: TextList = emptyList(),
    val notes: String = "",
    val birthday: String = "",
    val pinned: Boolean = false,
    val hidden: Boolean = false,
    val brief: PersonBrief? = null,
    val stats: PersonStats = PersonStats(),
    val openTasks: Int = 0,
    val birthdayInDays: Int? = null,
    /** The connected app that wrote some of their text (server `added_by_app`; null for the user's own): "Added by ‹app›" on the page. */
    val addedByApp: OptString = null,
    /** Which of their text an app wrote (`app_text`: column → app id, "" for none; read by [appColumns]). */
    val appText: kotlinx.serialization.json.JsonElement? = null,
) {
    /** The columns of theirs an app wrote (`name`, `aliases`, `relation`, `notes`), each with its app's id. */
    val appColumns: Map<String, String> get() = AppAuthorship.columns(appText)
}

/** One timeline entry: a call, or a day of messages in one chat. */
@Serializable
data class PersonEvent(
    val type: String = "", val id: String = "", val at: String = "", val title: String = "", val summary: String = "",
    val direction: OptString = null, val durationSeconds: Int = 0, val app: String = "", val chat: String = "", val count: Int = 0,
    val texts: TextList = emptyList(),
)

@Serializable
data class PersonTask(
    val id: String = "", val title: String = "", val dueDate: OptString = null,
    /** An open task a connected app wrote: its name, its id and which of the task's text it wrote (`title`, `description`). */
    val addedByApp: OptString = null, val appId: OptString = null, val appColumns: TextList = emptyList(),
)

data class PersonDetail(
    val person: Person, val timeline: List<PersonEvent>, val tasks: List<PersonTask>,
    val suggestions: List<PersonTask>, val briefStale: Boolean,
    /** "From your calls": what Dana read in their calls, every status (pending, accepted, dismissed). */
    val proposals: List<PersonProposal> = emptyList(),
)

/**
 * Something Dana read in a person's calls and proposes to save on them
 * (server docs/people.md → Proposals): [field] relation | name | notes |
 * birthday | email, [value] as proposed, [acceptedValue] what was saved
 * (the user's edit), [status] pending | accepted | dismissed, [sources] call ids.
 */
data class PersonProposal(
    val id: String,
    val personId: String,
    val personName: String,
    val field: String,
    val value: String,
    val acceptedValue: String?,
    val reason: String,
    val sources: List<String>,
    val status: String,
    val createdAt: String?,
    val resolvedAt: String?,
)

/** The card's last call (`last_call`). */
@Serializable
data class LastCall(val title: OptString = null, val summary: OptString = null, val ago: OptString = null)

/** The card shown while someone calls, or before a meeting with them (also kept as is in the caller-card cache). */
@Serializable
data class PersonCard(
    val personId: String = "", val name: String = "", val initials: String = "?", val relation: String = "", val headline: String = "",
    val points: TextList = emptyList(), val open: TextList = emptyList(), val lastCall: LastCall? = null,
    val pendingSuggestions: Int = 0, val openTasks: Int = 0, val birthday: OptString = null, val drifting: Boolean = false,
) {
    val lastCallTitle: String? get() = lastCall?.title
    val lastCallSummary: String? get() = lastCall?.summary
    val lastCallAgo: String? get() = lastCall?.ago

    /** Lines for a notification / the watch. */
    fun summaryLines(): List<String> = buildList {
        addAll(points)
        open.forEach { add("Open: $it") }
        if (lastCallSummary != null && points.isEmpty()) add("Last call: ${lastCallTitle ?: ""} — $lastCallSummary")
        if (birthday != null) add("Birthday $birthday 🎂")
    }
}

/** Today's wake briefing (kept as is for the widgets). */
@Serializable
data class Briefing(
    val date: String = "", val headline: String = "", val points: TextList = emptyList(), val nextEvent: OptString = null,
    val due: Int = 0, val needsYou: Int = 0, val deliveredAt: OptString = null,
)

/**
 * Today's briefing as the Morning page shows it (`GET /api/briefing/today`):
 * Dana's headline and points, what she suggests, the weather and the day.
 */
data class MorningBriefing(
    val date: String = "",
    val headline: String = "",
    val points: List<String> = emptyList(),
    /** What each of [points] is about, in the same order (blank when the server doesn't know). */
    val about: List<BriefAbout> = emptyList(),
    /** The morning look's ideas ([io.github.ronganam.dana.data.models.Idea]). */
    val ideas: List<Idea> = emptyList(),
    val weather: BriefWeather? = null,
    val calendarOk: Boolean = true,
    val events: List<BriefEvent> = emptyList(),
    /** Timed reminders of the day. */
    val reminders: List<BriefReminder> = emptyList(),
)

/** What a point is about: a section and, when it is about one item, that item's id; [gone]: it was dealt with since. */
@Serializable
data class BriefAbout(val section: String = "", val id: String = "", val gone: Boolean = false)

data class BriefWeather(
    val condition: String = "", val temperature: Double? = null, val unit: String = "",
    val high: Double? = null, val low: Double? = null, val rainChance: Int? = null,
)

data class BriefEvent(val title: String, val time: String = "", val end: String = "", val location: String = "")

data class BriefReminder(val id: String = "", val title: String, val time: String = "")
