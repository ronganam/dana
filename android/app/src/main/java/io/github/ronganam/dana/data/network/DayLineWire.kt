package io.github.ronganam.dana.data.network

import io.github.ronganam.dana.data.models.DayMoment
import io.github.ronganam.dana.data.models.DayTrackData
import io.github.ronganam.dana.data.models.FreeTime
import io.github.ronganam.dana.data.models.LineBriefing
import io.github.ronganam.dana.data.models.LineEarlier
import io.github.ronganam.dana.data.models.LineItem
import io.github.ronganam.dana.data.models.LineKnow
import io.github.ronganam.dana.data.models.LineNeed
import io.github.ronganam.dana.data.models.LinePoint
import io.github.ronganam.dana.data.models.LineQueue
import io.github.ronganam.dana.data.models.LineSomeday
import io.github.ronganam.dana.data.models.LineTomorrow
import io.github.ronganam.dana.data.models.PastEntry
import io.github.ronganam.dana.data.models.TodayLine
import io.github.ronganam.dana.data.models.TrackBlock
import kotlinx.serialization.SerialName
import kotlinx.serialization.Serializable
import java.time.LocalDateTime
import java.time.OffsetDateTime

/*
 * The wire shape of `/api/now`'s `line` (server docs/day.md). Everything is
 * optional: an entry or an item without a title, and a point without items,
 * is dropped.
 */

@Serializable
internal data class LineItemWire(
    val title: OptString = null,
    val kind: OptString = null,
    val ref: NowRefWire? = null,
    val note: OptString = null,
    val until: OptString = null,
    val by: OptString = null,
    val time: OptString = null,
    @SerialName("when") val whenLabel: OptString = null
) {
    fun toModel(): LineItem? = title?.let {
        LineItem(it, kind.orEmpty(), ref?.toModel(), note, until, by == DANA, time, whenLabel)
    }
}

@Serializable
internal data class LinePointWire(
    val key: OptString = null,
    val items: LenientList<LineItemWire> = emptyList(),
    val label: OptString = null,
    val time: OptString = null,
    val about: Boolean = false
) {
    fun toModel(): LinePoint? = items.mapNotNull { it.toModel() }.takeIf { it.isNotEmpty() }?.let {
        LinePoint(key ?: "${label.orEmpty()}@${time.orEmpty()}:${it.first().title}", it, label, time, about)
    }
}

@Serializable
internal data class EntryUndoWire(val id: OptString = null, val label: OptString = null)

@Serializable
internal data class EntryActWire(val id: OptString = null, val action: OptString = null, val label: OptString = null) {
    fun toModel(): PastEntry.Act? = id?.let { i -> action?.let { a -> PastEntry.Act(i, a, label ?: "Undo") } }
}

@Serializable
internal data class PastEntryWire(
    val time: OptString = null,
    val title: OptString = null,
    val kind: OptString = null,
    val by: OptString = null,
    val note: OptString = null,
    val ref: NowRefWire? = null,
    val undo: EntryUndoWire? = null,
    val act: EntryActWire? = null,
    val answers: LenientList<EntryActWire> = emptyList(),
    val open: OptString = null
) {
    fun toModel(): PastEntry? = title?.let {
        PastEntry(
            time.orEmpty(), it, kind.orEmpty(), by == DANA, note, ref?.toModel(),
            undo = undo?.id?.let { id -> PastEntry.Undo(id, undo.label ?: "Undo") },
            act = act?.toModel(),
            answers = answers.filter { a -> !a.label.isNullOrBlank() }.mapNotNull { a -> a.toModel() },
            open = open?.takeIf { p -> p.isNotBlank() }
        )
    }
}

@Serializable
internal data class EarlierWire(val count: Int? = null, val summary: OptString = null, val entries: LenientList<PastEntryWire> = emptyList()) {
    fun toModel(): LineEarlier = entries.mapNotNull { it.toModel() }.let { LineEarlier(count ?: it.size, summary.orEmpty(), it) }
}

@Serializable
internal data class LineQueueWire(val first: TextList = emptyList(), val rest: TextList = emptyList())

@Serializable
internal data class LineBriefingWire(val edition: OptString = null, val headline: OptString = null, val points: Int = 0) {
    fun toModel(): LineBriefing? = headline?.let { LineBriefing(edition ?: "morning", it, points) }
}

@Serializable
internal data class LineTomorrowWire(
    val date: OptString = null,
    val count: Int? = null,
    val items: LenientList<LineItemWire> = emptyList(),
    val first: OptString = null,
    val open: Boolean = false
) {
    fun toModel(): LineTomorrow? = items.mapNotNull { it.toModel() }.takeIf { it.isNotEmpty() }?.let {
        LineTomorrow(date, count ?: it.size, it, first.orEmpty(), open)
    }
}

@Serializable
internal data class LineSomedayWire(val count: Int = 0, val late: Int = 0, val suggestion: NowItemWire? = null) {
    fun toModel(): LineSomeday? = suggestion?.toModel().let { s -> if (count > 0 || s != null) LineSomeday(count, late, s) else null }
}

@Serializable
internal data class LineNeedWire(
    val key: OptString = null,
    val title: OptString = null,
    val card: OptString = null,
    val text: OptString = null,
    val acts: LenientList<EntryActWire> = emptyList(),
    val who: OptString = null,
    val urgent: Boolean = false
) {
    fun toModel(): LineNeed? = key?.let { k ->
        title?.let { LineNeed(k, it, card, text.orEmpty(), acts.filter { a -> !a.label.isNullOrBlank() }.mapNotNull { a -> a.toModel() }, who, urgent) }
    }
}

@Serializable
internal data class LineNeedsWire(val items: LenientList<LineNeedWire> = emptyList())

@Serializable
internal data class LineKnowWire(
    val count: Int = 0,
    val ids: TextList = emptyList(),
    val open: OptString = null,
    val lines: LenientList<LineItemWire> = emptyList()
) {
    fun toModel(): LineKnow? = if (count <= 0) null else LineKnow(count, ids, lines.mapNotNull { it.title }, open ?: "/")
}

/** An ISO time with its offset as the user's own clock reads it there. */
private fun clock(iso: String?): LocalDateTime? = iso?.let { runCatching { OffsetDateTime.parse(it).toLocalDateTime() }.getOrNull() }

@Serializable
internal data class TrackBlockWire(
    val key: OptString = null,
    val title: OptString = null,
    val kind: OptString = null,
    val start: OptString = null,
    val end: OptString = null,
    val lane: Int = 0,
    val lanes: Int = 1,
    val ref: NowRefWire? = null,
    val note: OptString = null,
    val on: Boolean = false,
    val about: Boolean = false,
    val label: OptString = null,
    val open: OptString = null
) {
    fun toModel(): TrackBlock? = title?.let { t ->
        clock(start)?.let { s ->
            val count = lanes.coerceAtLeast(1)
            TrackBlock(key ?: "$start:$t", t, kind.orEmpty(), s, clock(end)?.takeIf { it.isAfter(s) }, lane.coerceIn(0, count - 1), count, ref?.toModel(), note, on, about, label, open?.takeIf { it.isNotBlank() })
        }
    }
}

@Serializable
internal data class FreeTimeWire(
    val from: OptString = null, val to: OptString = null, val words: OptString = null, val fits: LenientList<LineItemWire> = emptyList()
) {
    fun toModel(): FreeTime? = clock(from)?.let { a -> clock(to)?.takeIf { it.isAfter(a) }?.let { b -> FreeTime(a, b, words ?: "Free", fits.mapNotNull { it.toModel() }) } }
}

@Serializable
internal data class DayTrackWire(
    val today: Boolean = true, val from: OptString = null, val to: OptString = null,
    val blocks: LenientList<TrackBlockWire> = emptyList(), val free: LenientList<FreeTimeWire> = emptyList()
) {
    fun toModel(): DayTrackData? = clock(from)?.let { a ->
        clock(to)?.takeIf { it.isAfter(a) }?.let { b -> DayTrackData(today, a, b, blocks.mapNotNull { it.toModel() }, free.mapNotNull { it.toModel() }) }
    }
}

@Serializable
internal data class DayMomentWire(
    val tone: OptString = null, val scene: OptString = null, val title: OptString = null, val text: OptString = null,
    val until: OptString = null, val card: OptString = null, val block: OptString = null
) {
    fun toModel(): DayMoment? = title?.let { DayMoment(tone.orEmpty(), scene.orEmpty(), it, text.orEmpty(), clock(until), card, block) }
}

@Serializable
internal data class TodayLineWire(
    val day: OptString = null,
    val queue: LineQueueWire = LineQueueWire(),
    val briefing: LineBriefingWire? = null,
    val earlier: EarlierWire = EarlierWire(),
    val happening: LenientList<LineItemWire> = emptyList(),
    val ahead: LenientList<LinePointWire> = emptyList(),
    val anytime: LenientList<LineItemWire> = emptyList(),
    val tomorrow: LineTomorrowWire? = null,
    val someday: LineSomedayWire? = null,
    val calendar: Boolean = true,
    val needs: LineNeedsWire? = null,
    val know: LineKnowWire? = null,
    val track: DayTrackWire? = null,
    val moment: DayMomentWire? = null
) {
    fun toModel() = TodayLine(
        day = day, queue = LineQueue(queue.first, queue.rest), briefing = briefing?.toModel(), earlier = earlier.toModel(),
        happening = happening.mapNotNull { it.toModel() }, ahead = ahead.mapNotNull { it.toModel() },
        anytime = anytime.mapNotNull { it.toModel() }, tomorrow = tomorrow?.toModel(), someday = someday?.toModel(),
        calendarOk = calendar, needs = needs?.items?.mapNotNull { it.toModel() }, know = know?.toModel(),
        track = track?.toModel(), moment = moment?.toModel()
    )
}

private const val DANA = "dana"
