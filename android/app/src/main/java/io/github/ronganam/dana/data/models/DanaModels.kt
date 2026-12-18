package io.github.ronganam.dana.data.models

import io.github.ronganam.dana.data.network.LenientList
import io.github.ronganam.dana.data.network.OptString
import io.github.ronganam.dana.data.network.TextList
import kotlinx.serialization.Serializable

/*
 * People, the incoming-call card, the wake briefing and the weekly review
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
 * Today's briefing as the Morning page shows it (`GET /api/briefing/today`,
 * its `data` read in full). [edition] is `morning` or `evening` (the evening
 * edition speaks for tomorrow: [forDate]). Sections the app has no layout for
 * (an add-on's) come as their plain lines in [otherSections].
 */
data class MorningBriefing(
    val date: String = "",
    val edition: String = "morning",
    val headline: String = "",
    val points: List<String> = emptyList(),
    /** What each of [points] is about, in the same order (blank when the server doesn't know). */
    val about: List<BriefAbout> = emptyList(),
    val weekday: String = "",
    val forDate: String = "",
    val weather: BriefWeather? = null,
    val calendarOk: Boolean = true,
    val events: List<BriefEvent> = emptyList(),
    /** Reminders due by today (late first, as the server sorts them). */
    val due: List<BriefTask> = emptyList(),
    /** Timed reminders of the day. */
    val reminders: List<BriefReminder> = emptyList(),
    /** Important reminders without a date. */
    val important: List<BriefTask> = emptyList(),
    val inboxNeedsYou: Int = 0,
    val inboxActive: Int = 0,
    /** What the Inbox is about, in Dana's words. */
    val inboxPoints: List<String> = emptyList(),
    val loopsOnMe: Int = 0,
    val loopsOnThem: Int = 0,
    val loops: List<BriefLoop> = emptyList(),
    val suggestionsCount: Int = 0,
    val suggestionTitles: List<String> = emptyList(),
    val birthdays: List<BriefBirthday> = emptyList(),
    val reachOut: List<BriefReachOut> = emptyList(),
    val moneyDue: List<BriefBill> = emptyList(),
    val moneyUnusual: List<BriefUnusual> = emptyList(),
    /** Watches that fired since yesterday, wait for your OK, end today. */
    val watchesFired: List<String> = emptyList(),
    val watchesWaiting: List<String> = emptyList(),
    val watchesEnding: List<String> = emptyList(),
    /** Jobs that need you. */
    val jobs: List<BriefJob> = emptyList(),
    /** What a call said is today. */
    val calls: List<String> = emptyList(),
    /** What changed since yesterday's briefing (plain lines). */
    val changed: List<String> = emptyList(),
    /** Sections this page has no layout for: (key, its lines), in the server's order. */
    val otherSections: List<Pair<String, List<String>>> = emptyList(),
    val createdAt: String? = null,
    val deliveredAt: String? = null,
    /** When the sections were last read again (`?live=1`); null: as they were when the briefing was written. */
    val refreshedAt: String? = null,
) {
    val evening: Boolean get() = edition == "evening"
}

/** What a point is about: a section and, when it is about one item, that item's id; [gone]: it was dealt with since. */
@Serializable
data class BriefAbout(val section: String = "", val id: String = "", val gone: Boolean = false)

data class BriefJob(val id: String = "", val title: String, val ask: String = "")

data class BriefWeather(
    val condition: String = "", val temperature: Double? = null, val unit: String = "",
    val high: Double? = null, val low: Double? = null, val rainChance: Int? = null,
)

data class BriefEvent(val title: String, val time: String = "", val end: String = "", val location: String = "")

data class BriefTask(val id: String = "", val title: String, val dueDate: String? = null, val overdue: Boolean = false)

data class BriefReminder(val id: String = "", val title: String, val time: String = "")

data class BriefLoop(val title: String, val who: String = "", val direction: String = "", val deadline: String? = null, val id: String = "")

data class BriefBirthday(val id: String = "", val name: String, val inDays: Int = 0)

data class BriefReachOut(val id: String = "", val name: String, val daysSince: Int? = null, val typicalGapDays: Int? = null)

/** A bill due today ([amount] positive, in minor units). */
data class BriefBill(val label: String, val amount: Long = 0, val estimated: Boolean = false)

data class BriefUnusual(val transactionId: String = "", val title: String, val why: String = "")

@Serializable
data class ReviewItem(
    val ref: String = "", val type: String = "", val title: String = "", val why: String = "", val facts: TextList = emptyList(),
    val action: String = "keep", val dueDate: OptString = null, val group: OptString = null, val reason: String = "",
    val enabled: Boolean = false,
    /** Its review section's key (`tasks`, `people`, an add-on's); null from older servers. */
    val section: OptString = null,
    /** What the user may choose, from the server (its type's actions, then `snooze` and `keep`); empty from older servers. */
    val actions: TextList = emptyList(),
    /** Dana proposes it but never ticks it: it waits for the user's own yes (a deletion, a money target). */
    val ask: Boolean = false,
) {
    /** The choices offered: the server's, else the known ones for its type. */
    val choices: List<String> get() = actions.ifEmpty { ACTIONS[type].orEmpty() }

    /** Whether applying the review would change it. */
    val changes: Boolean get() = enabled && action != "keep"

    companion object {
        /** The actions of the types older servers know (they don't send `actions`). */
        val ACTIONS = mapOf(
            "task" to listOf("reschedule", "complete", "move_group", "delete", "keep"),
            "suggestion" to listOf("accept", "dismiss", "keep"),
            "person" to listOf("reach_out", "keep"),
        )
        /** The actions that take a date (snooze: until when; the others: the new date). */
        val DATED = setOf("reschedule", "reach_out", "snooze")
    }
}

/** One change the server made, or couldn't make, applying a review. */
@Serializable
data class ReviewOutcome(val ref: String = "", val action: OptString = null, val ok: Boolean = false, val result: OptString = null, val error: OptString = null, val undoId: OptString = null)

@Serializable
data class ReviewResult(val applied: Int? = null, val failed: Int? = null, val items: LenientList<ReviewOutcome> = emptyList())

/** A section of the review as the server lists it ([count] shown, [more] left for a later review). */
@Serializable
data class ReviewSection(val key: String = "", val title: String = "", val count: Int = 0, val more: Int = 0)

/** The week in numbers: done (with a few titles), created, open, overdue. */
@Serializable
data class ReviewStats(val done: Int = 0, val doneTitles: TextList = emptyList(), val created: Int = 0, val open: Int = 0, val overdue: Int = 0)

@Serializable
data class ReviewBusiest(val weekday: String = "", val count: Int = 0)

/** One day of the coming week: how many events, and their titles (the first few). */
@Serializable
data class ReviewDay(val date: String = "", val weekday: String = "", val count: Int = 0, val titles: TextList = emptyList())

@Serializable
data class ReviewSpendPart(val key: String = "", val label: String = "", val total: Long = 0)

/** The week's everyday spending against a usual week (minor units). */
@Serializable
data class ReviewMoney(val spent: Long = 0, val usual: Long = 0, val top: LenientList<ReviewSpendPart> = emptyList(), val savings: OptString = null)

/** An item Dana looked at and left out of the review. */
@Serializable
data class ReviewLeftOut(val ref: String = "", val type: String = "", val title: String = "")

/** The coming week's calendar as the review saw it. */
@Serializable
data class ReviewNextWeek(val events: Int = 0, val busiest: ReviewBusiest? = null, val days: LenientList<ReviewDay> = emptyList())

@Serializable
data class WeeklyReview(
    val id: String = "", val week: String = "", val status: String = "", val headline: String = "", val summary: TextList = emptyList(),
    val groups: TextList = emptyList(), val items: LenientList<ReviewItem> = emptyList(), val result: ReviewResult? = null,
    val sections: LenientList<ReviewSection> = emptyList(), val stats: ReviewStats? = null, val nextWeek: ReviewNextWeek? = null,
    val money: ReviewMoney? = null, val leftOut: LenientList<ReviewLeftOut> = emptyList(),
    val createdAt: OptString = null, val resolvedAt: OptString = null,
) {
    val applied: Int? get() = result?.applied
    val failed: Int? get() = result?.failed
}
