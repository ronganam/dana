package io.github.ronganam.dana.widgets

import io.github.ronganam.dana.data.models.DayMoment
import io.github.ronganam.dana.data.models.DayTrackData
import io.github.ronganam.dana.data.models.LineNeed
import io.github.ronganam.dana.data.models.NowBlock
import io.github.ronganam.dana.data.models.NowGlance
import io.github.ronganam.dana.data.models.NowPayload
import io.github.ronganam.dana.data.models.TodayLine
import io.github.ronganam.dana.data.models.TrackBlock
import io.github.ronganam.dana.ui.components.isolate
import io.github.ronganam.dana.ui.screens.day.DayModel
import io.github.ronganam.dana.ui.theme.Tone
import java.time.Duration
import java.time.LocalDate
import java.time.LocalDateTime
import java.time.format.DateTimeFormatter

/**
 * What the home-screen widgets say at a given minute, from the last day the phone heard (`GET /api/now`; server
 * docs/day.md). A home screen is looked at long after it was drawn and often without a network, so nothing here is
 * "as of the last refresh": what has passed is gone, what begins soon counts down, and a day that was read yesterday
 * goes on with its own "tomorrow". Pure rules (WidgetDayTest); docs/widgets.md.
 */
object WidgetDay {
    private val HM = DateTimeFormatter.ofPattern("HH:mm")
    /** The hour the day turns (server docs/day.md). */
    private const val DAY_TURNS = 4L
    /** What takes time is what matters from this long before it starts. */
    const val SOON_MIN = 60L
    /** A reminder is a point: it only takes over just before. */
    private const val SOON_POINT_MIN = 10L
    private const val DAY_END = 23
    /** The server's tone says nothing about now after this long. */
    private const val TONE_MIN = 90L

    enum class Act { NAVIGATE, JOIN, OPEN }

    /**
     * The one thing that matters now. [countTo]: it begins then (a running countdown); [from] / [to]: it is on, drawn as
     * how much of it has passed. [act] with its [target]: the one thing to do about it.
     */
    data class Moment(
        val tone: Tone, val scene: String, val title: String, val text: String,
        val countTo: LocalDateTime? = null, val from: LocalDateTime? = null, val to: LocalDateTime? = null,
        val act: Act? = null, val target: String = "", val open: String = "now"
    )

    /** The day it is at [now]: it turns at four in the morning. */
    fun dayOf(now: LocalDateTime): LocalDate = now.minusHours(DAY_TURNS).toLocalDate()

    /**
     * What is on from [now] on: the server's track without what has passed; on the day after it was read, that day's
     * "tomorrow". Null: nothing is known about today.
     */
    fun track(line: TodayLine?, now: LocalDateTime): DayTrackData? {
        line ?: return null
        val today = dayOf(now)
        val said = DayModel.track(line, now)
        val read = line.day?.let { runCatching { LocalDate.parse(it) }.getOrNull() } ?: today
        val blocks = when {
            read == today && said.today -> said.blocks
            read == today -> return cut(said, said.from)            // the day is over: tomorrow, whole
            said.from.toLocalDate() == today -> said.blocks           // it was tomorrow when it was read
            line.tomorrow?.date == today.toString() -> tomorrowBlocks(line, today)
            else -> return null
        }
        val free = if (read == today || said.from.toLocalDate() == today) said.free else emptyList()
        val from = now.withSecond(0).withNano(0)
        val left = blocks.filter { (it.end ?: it.start.plusMinutes(1)).isAfter(from) }
        val end = maxOf(today.atTime(DAY_END, 0), left.maxOfOrNull { it.end ?: it.start }?.plusMinutes(15) ?: from, from.plusHours(1))
        return cut(DayTrackData(true, from, end, left, free), from)
    }

    /** [t] from [from] on: what is under way begins there, free time that is nearly over is not free time. */
    private fun cut(t: DayTrackData, from: LocalDateTime) = t.copy(
        from = from,
        blocks = t.blocks.map { b -> if (b.start.isBefore(from) && b.end != null) b.copy(start = from, on = true) else b },
        free = t.free.mapNotNull { f ->
            val start = maxOf(f.from, from)
            val min = Duration.between(start, f.to).toMinutes()
            if (min < 45) null else if (start == f.from) f else f.copy(from = start, words = freeWords(min))
        }
    )

    private fun tomorrowBlocks(line: TodayLine, day: LocalDate): List<TrackBlock> = line.tomorrow?.items.orEmpty().mapIndexedNotNull { i, item ->
        fun at(hm: String?) = DayModel.minutesOf(hm)?.let { day.atStartOfDay().plusMinutes(it.toLong()) }
        val start = at(item.time) ?: return@mapIndexedNotNull null
        if (item.byDana) return@mapIndexedNotNull null
        TrackBlock("tomorrow:$i", item.title, item.kind, start, at(item.until)?.takeIf { it.isAfter(start) }, ref = item.ref, note = item.note)
    }

    /** "3½ hours free", as the server says it. */
    fun freeWords(minutes: Long): String {
        if (minutes < 60) return "$minutes min free"
        val halves = Math.round(minutes / 30.0)
        val whole = halves / 2
        return if (halves % 2 == 1L) "${whole}½ hours free" else if (whole == 1L) "An hour free" else "$whole hours free"
    }

    /** "1 h 25 min", "2 h": to the five minutes the widgets are drawn at. */
    fun hours(minutes: Long): String {
        val m = Math.round(minutes / 5.0) * 5
        return if (m % 60 == 0L) "${m / 60} h" else "${m / 60} h ${m % 60} min"
    }

    /** What is on today without a time ("Gal's holiday"), for the line over the track. */
    fun allDay(line: TodayLine?, now: LocalDateTime): List<String> {
        line ?: return emptyList()
        return when (dayOf(now).toString()) {
            line.day -> line.anytime.map { it.title }
            line.tomorrow?.date -> line.tomorrow?.items.orEmpty().filter { it.time == null && it.whenLabel == null }.map { it.title }
            else -> emptyList()
        }
    }

    private fun takesTime(b: TrackBlock) = b.kind == "event" || b.kind == "trip" || b.kind == "train" || b.end != null

    fun moment(p: NowPayload?, now: LocalDateTime, readAt: LocalDateTime?): Moment {
        val line = p?.line
        val said = line?.moment
        val fresh = readAt != null && Duration.between(readAt, now).toMinutes() in 0..TONE_MIN
        val tone = Tone.of(said?.tone)?.takeIf { fresh } ?: Tone.at(now.hour)
        val track = track(line, now)?.takeIf { it.today }
        val holds = said != null && dayOf(now).toString() == line.day && said.until?.isAfter(now) != false &&
            (said.card == null || line.needs == null || line.needs.any { it.card == said.card }) && (fresh || said.until != null)
        // Someone urgent goes first, as the server says.
        if (holds && said!!.card != null && line!!.needs.orEmpty().any { it.card == said.card && it.urgent }) return of(said, tone)
        val blocks = track?.blocks.orEmpty().filter { !it.about }
        val whole = line?.let { DayModel.track(it, now).blocks }.orEmpty().associateBy { it.key }
        // What begins within the hour, then what is on.
        blocks.filter { it.start.isAfter(now) && Duration.between(now, it.start).toMinutes() < if (takesTime(it)) SOON_MIN else SOON_POINT_MIN }
            .minByOrNull { it.start }?.let { b ->
                val (act, target) = actOf(b)
                return Moment(
                    if (tone == Tone.NIGHT) tone else Tone.EVENT, sceneOf(b, "event"), isolate(b.title),
                    listOfNotNull("At ${b.start.format(HM)}", b.note?.let(::placeWords)).joinToString(" · "), countTo = b.start, act = act, target = target
                )
            }
        blocks.filter { it.on && it.end != null }.minByOrNull { it.end!! }?.let { b ->
            val start = whole[b.key]?.start ?: b.start
            val (act, target) = actOf(b)
            return Moment(
                tone, sceneOf(b, "event"), isolate(b.title),
                listOfNotNull(if (b.kind == "train") "Arrives ${b.end!!.format(HM)}" else "Until ${b.end!!.format(HM)}", b.note?.let(::placeWords)).joinToString(" · "),
                from = start, to = b.end, act = act.takeIf { it == Act.JOIN }, target = target
            )
        }
        if (holds) return of(said!!, tone)
        track?.blocks?.firstOrNull { it.start.isAfter(now) }?.let { b ->
            return Moment(tone, sceneAt(tone), "Free until ${b.start.format(HM)}", "Then ${isolate(b.title)}")
        }
        val next = track(line, now)?.takeIf { !it.today }?.blocks?.firstOrNull()
        return when {
            line == null -> Moment(tone, sceneAt(tone), "Hello", "Open Dana to see your day here")
            next != null -> Moment(tone, sceneAt(tone), "That's it for today", "Tomorrow ${next.start.format(HM)} · ${isolate(next.title)}")
            // The day has nothing to say: what Dana suggests does.
            else -> line.ideas?.items?.firstOrNull()?.takeIf { fresh }?.let { Moment(tone, sceneAt(tone), isolate(it.title), "Dana suggests", open = "ideas/${it.id}") }
                ?: Moment(tone, sceneAt(tone), "Nothing more today", "")
        }
    }

    private fun of(m: DayMoment, tone: Tone) = Moment(tone, m.scene, m.title, m.text)
    private fun sceneAt(tone: Tone) = when (tone) { Tone.NIGHT -> "night"; Tone.WEEKEND -> "park"; else -> "home" }
    private fun sceneOf(b: TrackBlock, other: String) = when (b.kind) { "train" -> "train"; "trip" -> "road"; else -> other }

    private val LINK = Regex("""https?://\S+""")

    /** The one thing to do about [b]: join its call, or go to its place. */
    fun actOf(b: TrackBlock): Pair<Act?, String> {
        val note = b.note.orEmpty()
        LINK.find(note)?.let { return Act.JOIN to it.value }
        return when {
            DayModel.isAddress(note) -> Act.NAVIGATE to note
            b.open != null -> Act.OPEN to b.open!!
            else -> null to ""
        }
    }

    /** A place in the few words a widget has: "Beit al Hayam ; Russlan St 1, Tel Aviv" is "Beit al Hayam"; a link is not words. */
    fun placeWords(note: String): String? =
        note.replace(LINK, "").split(';', '\n', '|').map { it.trim().trim(',') }.firstOrNull { it.isNotEmpty() }?.let(::isolate)

    /** What is worth redrawing for between [before] and [now]: something began, ended, or came near. */
    fun changed(p: NowPayload?, before: LocalDateTime, now: LocalDateTime): Boolean {
        val line = p?.line ?: return false
        val blocks = DayModel.track(line, before).blocks
        val times = blocks.flatMap { b -> listOfNotNull(b.start, b.end, b.start.minusMinutes(if (takesTime(b)) SOON_MIN else SOON_POINT_MIN)) } +
            listOfNotNull(line.moment?.until) + p.glances.mapNotNull(DayModel::glanceAt)
        return times.any { it.isAfter(before) && !it.isAfter(now) }
    }

    // --- Coming up ----------------------------------------------------------------------------

    /** One thing to be in time for: an add-on's glance (the next train), or the day's next block. */
    data class Next(val at: LocalDateTime, val title: String, val note: String, val source: String, val open: String?)

    /** The soonest line of departures, then its later ones; without any, what the day holds next. */
    fun next(p: NowPayload?, now: LocalDateTime, max: Int = 4): List<Next> {
        val glances = p?.glances.orEmpty().mapNotNull { g -> DayModel.glanceAt(g)?.takeIf { it.isAfter(now) }?.let { it to g } }.sortedBy { it.first }
        glances.firstOrNull()?.let { (at, first) ->
            // Only while it is something to be in time for; at night the first train of the morning is not.
            if (Duration.between(now, at).toHours() < 3) return glances.filter { it.second.source == first.source }.take(max).map { (t, g) -> of(t, g) }
        }
        return track(p?.line, now)?.takeIf { it.today }?.blocks.orEmpty().filter { it.start.isAfter(now) && !it.about }.take(max)
            .map { Next(it.start, it.title, it.note?.let(::placeWords).orEmpty(), "", it.open) }
    }

    private fun of(at: LocalDateTime, g: NowGlance) = Next(at, g.text, g.note, g.source, null)

    // --- Needs you ----------------------------------------------------------------------------

    /** One thing that needs the owner, with the answer Dana wrote to it when it can be sent from here. */
    data class Need(val need: LineNeed, val draft: NowBlock.Draft?, val source: String, val notificationKey: String?) {
        val key: String get() = need.key
        val who: String? get() = need.who
        /** Approvals are given on their card, where all of their words are. */
        val approval: Boolean get() = need.key.startsWith("approval:") || need.key.startsWith("held:")
    }

    /** What needs the owner, without what was just answered here ([gone]). */
    fun needs(p: NowPayload?, gone: Set<String> = emptySet()): List<Need> {
        val items = p?.items.orEmpty().associateBy { it.id }
        return p?.line?.needs.orEmpty().filter { it.key !in gone }.map { n ->
            val item = n.card?.let { items[it] }
            val loop = n.key.takeIf { it.startsWith("loop:") }?.removePrefix("loop:")
            val drafts = item?.blocks.orEmpty().flatMap { b ->
                when (b) {
                    is NowBlock.Draft -> listOf(b)
                    is NowBlock.Checks -> b.options.mapNotNull { it.draft }
                    else -> emptyList()
                }
            }
            val draft = if (loop != null) drafts.firstOrNull { it.loopId == loop } else item?.notification?.draft ?: drafts.firstOrNull()
            Need(n, draft, item?.source.orEmpty(), item?.notification?.key)
        }
    }

    /** The words a tap may send: one answer that needs nothing added, and that [fits] on the widget whole. */
    fun sendable(n: Need, fits: (String) -> Boolean): String? {
        val d = n.draft ?: return null
        val text = d.options.singleOrNull()?.text?.trim() ?: return null
        if (n.approval || d.missing.isNotEmpty()) return null
        return text.takeIf { it.isNotEmpty() && fits(it) }
    }
}
