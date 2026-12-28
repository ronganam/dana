package io.github.ronganam.dana.data.models

import java.time.LocalDateTime

/*
 * The day line (`line` of `GET /api/now`; server docs/day.md): the user's day
 * as one line, what happened, what is happening now and what comes next.
 * Parsed in data/network/DayLineWire.kt; what a screen shows of it is in
 * ui/screens/day/DayModel.kt.
 */

/** [day] is which day it is (`yyyy-MM-dd`): it turns at 04:00, not at midnight. */
data class TodayLine(
    val day: String?,
    val queue: LineQueue,
    val briefing: LineBriefing?,
    val earlier: LineEarlier,
    val happening: List<LineItem>,
    val ahead: List<LinePoint>,
    /** Today without a time. */
    val anytime: List<LineItem>,
    val tomorrow: LineTomorrow?,
    val someday: LineSomeday?,
    /** False when the calendar could not be read. */
    val calendarOk: Boolean,
    /** What needs the user, one per thing: the list every device shows (server docs/shade.md). Null from an older server. */
    val needs: List<LineNeed>? = null,
    /** What is good to know and not seen yet; null when there is nothing. */
    val know: LineKnow? = null,
    /** The day to scale, and the one sentence over it; null from an older server. */
    val track: DayTrackData? = null,
    val moment: DayMoment? = null,
    /** What Dana suggests; null when there is nothing. */
    val ideas: LineIdeas? = null
)

/**
 * The day to scale (server docs/day.md, "Track"): [blocks] and [free] time between [from] and [to]. Today, or tomorrow
 * once today is over ([today] false). Times are the user's own.
 */
data class DayTrackData(
    val today: Boolean, val from: LocalDateTime, val to: LocalDateTime, val blocks: List<TrackBlock>, val free: List<FreeTime>
)

/**
 * One thing on the track: from [start] to [end], or a point (no [end]). [lane] of [lanes]: what overlaps stands side by
 * side. [on]: now; [about]: a usual time, not a set one; [label]: the moment it waits for ("When you leave Work").
 */
data class TrackBlock(
    val key: String, val title: String, val kind: String, val start: LocalDateTime, val end: LocalDateTime?,
    val lane: Int = 0, val lanes: Int = 1, val ref: NowRef? = null, val note: String? = null,
    val on: Boolean = false, val about: Boolean = false, val label: String? = null,
    /** The page of the app or of an add-on with more of it ("/israel_rail"). */
    val open: String? = null
)

/** Free time in the server's [words] ("2½ hours free"); [fits]: reminders without a time that could go there. */
data class FreeTime(val from: LocalDateTime, val to: LocalDateTime, val words: String, val fits: List<LineItem> = emptyList())

/**
 * What matters now (server docs/day.md, "Moment"): the app's [tone], the [scene] drawn behind [title] and [text].
 * After [until] the sentence is no longer true. [card] / [block]: what it is about.
 */
data class DayMoment(
    val tone: String, val scene: String, val title: String, val text: String, val until: LocalDateTime? = null,
    val card: String? = null, val block: String? = null
)

/** One thing that needs the user: [card] is its Now card, null for a live activity; [acts] settle it (`POST /api/now/act`). */
data class LineNeed(
    val key: String, val title: String, val card: String?, val text: String = "", val acts: List<PastEntry.Act> = emptyList(),
    /** The person who waits for an answer, and whether it is urgent. */
    val who: String? = null, val urgent: Boolean = false
)

/** Good to know: [count] things with their [ids], the newest [titles] first, and the page with all of them ([open]). */
data class LineKnow(val count: Int, val ids: List<String>, val titles: List<String>, val open: String)

/** The ids of the cards (in `held` and `items`) that ask now, in order, and of those that can wait. */
data class LineQueue(val first: List<String> = emptyList(), val rest: List<String> = emptyList())

/** The day's briefing once it is made. */
data class LineBriefing(val headline: String, val points: Int)

/** What happened since the day began, oldest first; [summary] says it in one line. */
data class LineEarlier(val count: Int = 0, val summary: String = "", val entries: List<PastEntry> = emptyList())

/**
 * One thing that happened. [kind]: `action`, `failed`, `watch`, `done`,
 * `call`, `event`, `noticed` or an add-on's own; [byDana] when she did it. At
 * most one way back: [undo] (`POST /api/undo/{id}`) or [act] (`POST /api/now/act`).
 * What Dana [noticed] opens in place: its whole [note], its [answers] (each
 * sent like an act) and the path inside Dana it leads to ([open]).
 */
data class PastEntry(
    val time: String,
    val title: String,
    val kind: String,
    val byDana: Boolean,
    val note: String?,
    val ref: NowRef?,
    val undo: Undo? = null,
    val act: Act? = null,
    val answers: List<Act> = emptyList(),
    val open: String? = null
) {
    data class Undo(val id: String, val label: String)
    data class Act(val id: String, val action: String, val label: String)

    val failed: Boolean get() = kind == "failed"
    val noticed: Boolean get() = kind == "noticed"

    /** What its way back is known by (null: none). */
    val back: String? get() = undo?.id ?: act?.id
}

/**
 * A point still to come. A timed one has a [time] and no [label]; a moment
 * has a [label] ("When you leave Work") and a [time] only when Dana may say
 * it, [about] then.
 */
data class LinePoint(
    val key: String,
    val items: List<LineItem>,
    val label: String? = null,
    val time: String? = null,
    val about: Boolean = false
)

/** One thing on the line; [byDana]: she does it by herself. [time] and [when] are tomorrow's. */
data class LineItem(
    val title: String,
    val kind: String,
    val ref: NowRef? = null,
    val note: String? = null,
    val until: String? = null,
    val byDana: Boolean = false,
    val time: String? = null,
    val whenLabel: String? = null
)

/** Tomorrow: [first] is its folded words ("09:30 Stand-up"); [open] when the server says it opens by itself. */
data class LineTomorrow(val date: String?, val count: Int, val items: List<LineItem>, val first: String, val open: Boolean)

/** The reminders without a moment: how many, how many are late, and today's one suggestion (a Now card). */
data class LineSomeday(val count: Int, val late: Int)
