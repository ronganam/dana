package io.github.ronganam.dana.ui.screens.day

import io.github.ronganam.dana.data.connector.HeldCall
import io.github.ronganam.dana.data.models.Idea
import io.github.ronganam.dana.data.models.CalendarEvent
import io.github.ronganam.dana.data.models.DayMoment
import io.github.ronganam.dana.data.models.DaySlotInfo
import io.github.ronganam.dana.data.models.DaySlotItem
import io.github.ronganam.dana.data.models.DayTrackData
import io.github.ronganam.dana.data.models.FreeTime
import io.github.ronganam.dana.data.models.LineBriefing
import io.github.ronganam.dana.data.models.LineEarlier
import io.github.ronganam.dana.data.models.LineItem
import io.github.ronganam.dana.data.models.LinePoint
import io.github.ronganam.dana.data.models.LineQueue
import io.github.ronganam.dana.data.models.LineSomeday
import io.github.ronganam.dana.data.models.Loop
import io.github.ronganam.dana.data.models.NowGlance
import io.github.ronganam.dana.data.models.NowItem
import io.github.ronganam.dana.data.models.NowPayload
import io.github.ronganam.dana.data.models.NowRef
import io.github.ronganam.dana.data.models.PastEntry
import io.github.ronganam.dana.data.models.QuietEntry
import io.github.ronganam.dana.data.models.TodayLine
import io.github.ronganam.dana.data.models.TrackBlock
import io.github.ronganam.dana.ui.components.isolate
import io.github.ronganam.dana.ui.screens.now.NowModel
import io.github.ronganam.dana.ui.screens.reminders.parseTriggerTime
import java.time.LocalDate
import java.time.LocalDateTime
import java.time.LocalTime
import java.time.OffsetDateTime
import java.time.ZoneId
import java.time.format.DateTimeFormatter
import java.util.Locale

/**
 * The cards of the day's Now block, in the order it draws them: a connected
 * app's [held] calls and the [approvals] whole, the [cards] that ask now (the
 * first of them open), then what can wait ([rest], [quiet]).
 */
data class DayCards(
    val held: List<HeldCall>,
    val approvals: List<NowItem>,
    val cards: List<NowItem>,
    val rest: List<NowItem>,
    val quiet: List<QuietEntry>
) {
    val asks: Int get() = held.size + approvals.size + cards.size
    val waits: Int get() = rest.size + quiet.size
}

/*
 * Pure rules of the day line (server docs/day.md), shared by every surface
 * that shows the day and tested in DayModelTest / DayContractTest: the line
 * itself (an older server's payload read as one), its cards, its words, and
 * the short forms the small screens take.
 */
object DayModel {

    // --- The line --------------------------------------------------------------------------

    /** The payload's line; from a server that sends none, what its older keys say of the day. */
    fun line(p: NowPayload, now: LocalTime): TodayLine = p.line ?: older(p, now)

    /** At most this many cards ask at once when the server doesn't say which do (approvals always). */
    private const val OLDER_ASKS = 5

    private fun older(p: NowPayload, now: LocalTime): TodayLine {
        val (approvals, others) = p.items.partition(NowModel::isApproval)
        val first = p.held.map { HELD_ID + it.id } + (approvals + others.take(OLDER_ASKS)).map { it.id }
        val ahead = olderAhead(p.daySlots, now)
        val listed = ahead.flatMap { it.items }.mapNotNull { it.ref }.toSet()
        return TodayLine(
            day = null,
            queue = LineQueue(first, others.drop(OLDER_ASKS).map { it.id }),
            briefing = null,
            earlier = LineEarlier(),
            happening = emptyList(),
            ahead = ahead,
            anytime = p.dayToday.map(::olderItem).filter { it.ref == null || it.ref !in listed },
            tomorrow = null,
            someday = null,
            calendarOk = p.calendarOk
        )
    }

    private fun olderItem(i: DaySlotItem) = LineItem(
        i.title, i.kind,
        ref = i.taskId?.let { NowRef("task", it) } ?: i.eventId?.let { NowRef("event", it) }
    )

    /** What is left of an older day strip: the timed items from [now] on, in order, then the place moments. */
    private fun olderAhead(slots: List<DaySlotInfo>, now: LocalTime): List<LinePoint> {
        val nowMin = now.hour * 60 + now.minute
        val timed = mutableListOf<Pair<Int, LinePoint>>()
        val moments = mutableListOf<LinePoint>()
        slots.filter { it.items.isNotEmpty() }.forEach { slot ->
            val hour = slot.key.toIntOrNull()?.takeIf { it in 0..23 }
            if (hour == null) moments += LinePoint(
                slot.key, slot.items.map(::olderItem),
                label = when (slot.key) { "home" -> "When you get home"; "wake" -> "When you wake up"; else -> slot.label }
            ) else slot.items.forEachIndexed { i, item ->
                val at = minutesOf(item.time) ?: (hour * 60)
                if (at >= nowMin) timed += at to LinePoint("${slot.key}:$i", listOf(olderItem(item)), time = "%02d:%02d".format(at / 60, at % 60))
            }
        }
        return timed.sortedBy { it.first }.map { it.second } + moments
    }

    /** "19:30" → minutes since midnight; null when it isn't a time. */
    fun minutesOf(hhmm: String?): Int? {
        val m = Regex("""^(\d{1,2}):(\d{2})""").find(hhmm?.trim() ?: return null) ?: return null
        val h = m.groupValues[1].toInt()
        val min = m.groupValues[2].toInt()
        return if (h in 0..23 && min in 0..59) h * 60 + min else null
    }

    // --- The cards ---------------------------------------------------------------------------

    /** A held call's id in the queue. */
    const val HELD_ID = "held:"

    /**
     * The Now block's cards. [items] and [quiet] are what is left after the
     * taps not yet confirmed. A card the day so far already tells (an entry's
     * `act`) is left out; one the queue forgot waits (an approval asks: it is
     * never lost).
     */
    fun cards(line: TodayLine, held: List<HeldCall>, items: List<NowItem>, quiet: List<QuietEntry>): DayCards {
        val byId = items.associateBy { it.id }
        val told = line.earlier.entries.mapNotNullTo(HashSet()) { it.act?.id }
        val named = (line.queue.first + line.queue.rest).toSet()
        val (lost, forgotten) = items.filter { it.id !in named && it.id !in told }.partition(NowModel::isApproval)
        val (approvals, cards) = (line.queue.first.mapNotNull { byId[it] } + lost).partition(NowModel::isApproval)
        val (late, rest) = line.queue.rest.mapNotNull { byId[it] }.partition(NowModel::isApproval)
        return DayCards(held, approvals + late, cards, rest + forgotten, quiet)
    }

    /**
     * What needs the owner now: the server's one list, without what was just answered here ([hidden], and held calls no
     * longer among [held]). From an older server: the cards that ask and the live activities waiting ([liveWaiting]).
     */
    fun needs(line: TodayLine, cards: DayCards, hidden: Set<String>, held: List<HeldCall>? = null, liveWaiting: List<String> = emptyList()): List<String> {
        val list = line.needs ?: return cards.held.map { it.card.title } + (cards.approvals + cards.cards).map { it.title } + liveWaiting
        val calls = held?.mapTo(HashSet()) { HELD_ID + it.id }
        return list.filter { n ->
            if (n.key in hidden) return@filter false
            val card = n.card ?: return@filter true
            card !in hidden && (calls == null || !card.startsWith(HELD_ID) || card in calls)
        }.map { it.title }
    }

    // --- Words ---------------------------------------------------------------------------------

    private val DATE = DateTimeFormatter.ofPattern("EEEE d MMMM", Locale.ENGLISH)
    private val CLOCK = DateTimeFormatter.ofPattern("HH:mm", Locale.ENGLISH)

    /** The header's date: the line's own day (at one in the morning still the evening before), else [today]. */
    fun dateWords(line: TodayLine?, today: LocalDate): String =
        (line?.day?.let { runCatching { LocalDate.parse(it.take(10)) }.getOrNull() } ?: today).format(DATE)

    /** When it is time to leave for an event (its note says how long the way takes); a tap opens the event. */
    fun isLeave(i: LineItem): Boolean = i.kind == "leave"

    /** An item's one supporting line: "Until 18:00 · Room 4", "Dana does this" (not of a time to leave: she only worked it out). */
    fun itemLine(i: LineItem): String? = listOfNotNull(
        "Dana does this".takeIf { i.byDana && !isLeave(i) },
        i.until?.let { "Until $it" },
        i.note?.trim()?.takeIf { it.isNotEmpty() }
    ).joinToString(" · ").ifEmpty { null }

    /** What happened, on one line: "Dana · 120 ₪ from the shoe shop"; what Dana noticed says only its note. */
    fun entryLine(e: PastEntry): String? = listOfNotNull(
        "Dana".takeIf { e.byDana && e.note?.contains("Dana") != true && !(e.noticed && !e.note.isNullOrBlank()) },
        e.note?.trim()?.takeIf { it.isNotEmpty() }
    ).joinToString(" · ").ifEmpty { null }

    /** Tomorrow's item: what it waits for first ("When you wake up"), then [itemLine]. */
    fun tomorrowLine(i: LineItem): String? = listOfNotNull(i.whenLabel, itemLine(i)).joinToString(" · ").ifEmpty { null }

    /** A moment's heading: "When you leave Work · about 18:30"; null for a timed point (its time says it). */
    fun momentWords(p: LinePoint): String? = p.label?.let { l -> if (p.time != null) "$l · ${timeWords(p)}" else l }

    /** A point's time: "17:30", or "about 18:30" for a moment's usual one; "" when it has none. */
    fun timeWords(p: LinePoint): String = p.time?.let { if (p.about) "about $it" else it }.orEmpty()

    /** A point's when on one line: its time, else its moment. */
    fun whenWords(p: LinePoint): String = momentWords(p) ?: timeWords(p)

    fun briefingLine(b: LineBriefing): String = listOfNotNull(
        "Today's briefing",
        b.points.takeIf { it > 0 }?.let { if (it == 1) "1 point" else "$it points" }
    ).joinToString(" · ")

    /** Folded Tomorrow: the server's first thing, else how many there are. */
    fun tomorrowSummary(first: String, count: Int): String = when {
        first.isBlank() -> if (count == 1) "1 thing" else "$count things"
        count > 1 -> "${isolate(first)} · ${count - 1} more"
        else -> first
    }

    fun somedayLine(s: LineSomeday): String = listOfNotNull(
        s.count.takeIf { it > 0 }?.let { if (it == 1) "1 reminder" else "$it reminders" }, s.late.takeIf { it > 0 }?.let { "$it late" }
    ).joinToString(", ")

    fun somedayWords(count: Int): String = if (count == 1) "1 reminder without a time" else "$count reminders without a time"

    /** When a calendar event is: "Today 20:00 to 20:45", "Tomorrow, all day"; null when it has no time to read. */
    fun eventWhen(e: CalendarEvent, today: LocalDate): String? {
        val start = parseTriggerTime(e.start) ?: return null
        val end = parseTriggerTime(e.end)
        fun day(d: LocalDate) = when (d) {
            today -> "Today"
            today.plusDays(1) -> "Tomorrow"
            today.minusDays(1) -> "Yesterday"
            else -> d.format(DATE)
        }
        val from = start.toLocalDate()
        if (e.allDay) {
            // An all-day event ends on the day after its last one.
            val last = end?.toLocalDate()?.minusDays(1)?.takeIf { it.isAfter(from) }
            return if (last == null) "${day(from)}, all day" else "${day(from)} to ${day(last)}"
        }
        val until = end?.takeIf { it.isAfter(start) }?.let { if (it.toLocalDate() == from) " to ${it.format(CLOCK)}" else " to ${day(it.toLocalDate())} ${it.format(CLOCK)}" }
        return "${day(from)} ${start.format(CLOCK)}${until.orEmpty()}"
    }

    /** What the card [id] asks, one by one, when it is about several things. */
    fun holds(line: TodayLine?, id: String): List<String> =
        line?.needs.orEmpty().filter { it.card == id }.map { it.title }.takeIf { it.size > 1 }.orEmpty()

    /** [item] without what was just answered here: gone itself, or (the card of who waits) with the others left. */
    fun without(item: NowItem, hidden: Set<String>): NowItem? {
        if (item.id in hidden) return null
        if (item.loops.none { it.cardId in hidden }) return item
        return item.loops.filter { it.cardId !in hidden }.takeIf { it.isNotEmpty() }?.let { item.copy(loops = it) }
    }

    /** Of the card of who waits, the loops that ask now (all of them, when the line names none). */
    fun asking(line: TodayLine?, card: NowItem): List<Loop> {
        val keys = line?.needs.orEmpty().filter { it.card == card.id }.map { it.key }.toSet()
        return card.loops.filter { it.cardId in keys }.ifEmpty { card.loops }
    }

    /** The heading over what needs the owner: "1 thing needs you", "3 things need you" (the same words as the shade and the watch). */
    fun needWords(n: Int): String = if (n == 1) "1 thing needs you" else "$n things need you"

    fun waitWords(n: Int): String = "$n can wait"

    // --- To scale (server docs/day.md, "Track" and "Moment") -----------------------------------------

    /** The day to draw: the server's, else (an older server) the timed points of the line until 23:00. */
    fun track(line: TodayLine, now: LocalDateTime): DayTrackData {
        line.track?.let { return it }
        val from = now.withSecond(0).withNano(0)
        val blocks = line.ahead.flatMap { p ->
            val at = minutesOf(p.time)?.let { from.toLocalDate().atStartOfDay().plusMinutes(it.toLong()) }
            if (at == null || at.isBefore(from)) emptyList()
            else p.items.filter { !it.byDana || isLeave(it) }.mapIndexed { i, item ->
                val end = minutesOf(item.until)?.let { from.toLocalDate().atStartOfDay().plusMinutes(it.toLong()) }?.takeIf { it.isAfter(at) }
                TrackBlock("${p.key}:$i", item.title, item.kind, at, end, ref = item.ref, note = item.note, about = p.about, label = p.label)
            }
        }
        val last = blocks.maxOfOrNull { it.end ?: it.start } ?: from
        return DayTrackData(true, from, maxOf(from.toLocalDate().atTime(23, 0), last.plusMinutes(15), from.plusHours(1)), blocks, emptyList())
    }

    /**
     * The one sentence over the day: the server's while it is true (its time has not passed, what it is about was not
     * answered here), else what comes next, else the day's own words.
     */
    fun moment(line: TodayLine?, now: LocalDateTime, hidden: Set<String>, lede: String?): DayMoment {
        val said = line?.moment
        if (said != null && said.until?.isAfter(now) != false && (said.card == null || said.card !in hidden)) return said
        val tone = said?.tone.orEmpty()
        val scene = said?.scene.orEmpty()
        val next = line?.let { track(it, now) }?.takeIf { it.today }?.blocks?.firstOrNull { it.start.isAfter(now) && (it.kind == "event" || it.kind == "trip" || it.kind == "train") }
        return if (next != null) DayMoment(tone, scene, "Next at ${next.start.format(CLOCK)}", next.title, block = next.key)
        else DayMoment(tone, scene, "Today", lede?.trim()?.trimEnd('.').orEmpty())
    }

    /** Something of today that has no time to stand at: [moment] is what it waits for, if anything. */
    data class Untimed(val item: LineItem, val moment: String?)

    fun untimed(line: TodayLine): List<Untimed> =
        line.anytime.map { Untimed(it, null) } + line.ahead.filter { it.time == null }.flatMap { p -> p.items.filter { !it.byDana }.map { Untimed(it, p.label) } }

    /** Who or what waits, in a few words under how many: "Gal, Send the signed form". */
    fun needsLine(line: TodayLine?, cards: DayCards?): String {
        val asking = cards?.let { c -> (c.approvals + c.cards).mapTo(HashSet()) { it.id } }
        val needs = line?.needs?.filter { it.card == null || asking == null || it.card in asking || it.card.startsWith(HELD_ID) }
            ?: return cards?.let { c -> c.approvals + c.cards }.orEmpty().joinToString(", ") { isolate(it.title) }
        return needs.map { it.who ?: it.title }.distinct().joinToString(", ") { isolate(it) }
    }

    /** The first letter of each person who waits; "" for what is not from a person. */
    fun waiting(line: TodayLine?, hidden: Set<String>): List<String> =
        line?.needs.orEmpty().filter { it.card !in hidden }.map { n -> n.who?.trim()?.firstOrNull { it.isLetterOrDigit() }?.uppercase().orEmpty() }

    /** "17:00 to 18:00", "About 18:15 to 19:45". */
    fun blockWhen(b: TrackBlock): String =
        (if (b.about) "About " else "") + b.start.format(CLOCK) + b.end?.let { " to ${it.format(CLOCK)}" }.orEmpty()

    /** Whether a place's words lead somewhere on a map ("12 Harbour Street, Rivertown"), not to a room or a link. */
    fun isAddress(place: String): Boolean = "://" !in place && place.length > 8 && (',' in place || place.any { it.isDigit() } && place.trim().count { it == ' ' } >= 2)

    /** When a reminder dropped into [f] would be: its start, or the next quarter of an hour once it has begun; null when it is over. */
    fun placeAt(f: FreeTime, now: LocalDateTime): LocalDateTime? {
        val soonest = now.plusMinutes(5).withSecond(0).withNano(0)
        val at = if (f.from.isAfter(soonest)) f.from else soonest.plusMinutes(((15 - soonest.minute % 15) % 15).toLong())
        return at.takeIf { it.isBefore(f.to) }
    }

    /** A glance's moment on the user's own clock. */
    fun glanceAt(g: NowGlance): LocalDateTime? =
        runCatching { OffsetDateTime.parse(g.at).atZoneSameInstant(ZoneId.systemDefault()).toLocalDateTime() }.getOrNull()

    // --- Opening -------------------------------------------------------------------------------

    private val OPENS = setOf("task", "call", "watch", "shopping", "transaction", "action", "event")

    /** Whether tapping something about [ref] leads anywhere. */
    fun opens(ref: NowRef?): Boolean = ref != null && ref.type in OPENS

    // --- Short forms (the assistant sheet, the watch, the car, the TV) ----------------------------

    /** One line of the day for a small screen: [at] "18:00" / "about 18:30" / "" and, for a moment, its [moment]. */
    data class Glance(val key: String, val title: String, val at: String, val moment: String?, val note: String?, val byDana: Boolean, val kind: String)

    /** What is ahead, one row per thing, in the line's order; [anytime] first when asked for. */
    fun ahead(line: TodayLine, max: Int = Int.MAX_VALUE, anytime: Boolean = false): List<Glance> {
        val untimed = if (!anytime) emptyList() else line.anytime.mapIndexed { i, it -> glance("any:$i", it, "", null) }
        val points = line.ahead.flatMap { p -> p.items.mapIndexed { i, it -> glance("${p.key}:$i", it, timeWords(p), p.label) } }
        return (untimed + points).take(max)
    }

    fun happening(line: TodayLine): List<Glance> = line.happening.mapIndexed { i, it -> glance("now:$i", it, "", null) }

    fun tomorrow(line: TodayLine, max: Int = Int.MAX_VALUE): List<Glance> =
        line.tomorrow?.items.orEmpty().take(max).mapIndexed { i, it -> glance("tom:$i", it, it.time.orEmpty(), it.whenLabel) }

    /**
     * The assistant sheet's short Now block: what [asks] (its first titles), what is [happening], what is
     * [ahead]; and when nothing asks, the first [idea] of Dana's.
     */
    data class SheetNow(val asks: List<String>, val moreAsks: Int, val happening: Glance?, val ahead: List<Glance>, val idea: Idea? = null) {
        /** Nothing to say: the block is one quiet line. */
        val quiet: Boolean get() = asks.isEmpty() && happening == null && ahead.isEmpty() && idea == null
    }

    fun sheet(line: TodayLine, asks: List<String>): SheetNow {
        val shown = asks.take(SHEET_ASKS)
        return SheetNow(shown, asks.size - shown.size, happening(line).firstOrNull(), ahead(line, SHEET_AHEAD),
            line.ideas?.items?.firstOrNull()?.takeIf { asks.isEmpty() })
    }

    private const val SHEET_ASKS = 2
    private const val SHEET_AHEAD = 2

    private fun glance(key: String, i: LineItem, at: String, moment: String?) =
        Glance(key, i.title, at, moment, i.until?.let { "Until $it" } ?: i.note, i.byDana, i.kind)
}
