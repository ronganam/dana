package io.github.ronganam.dana.ui.screens.day

import io.github.ronganam.dana.data.models.DayTrackData
import io.github.ronganam.dana.data.models.FreeTime
import io.github.ronganam.dana.data.models.TrackBlock
import java.time.Duration
import java.time.LocalDateTime

/** One line beside the track: a block, or the points of one minute together ([blocks] in the server's order). */
class TrackEntry(val blocks: List<TrackBlock>) {
    val first: TrackBlock get() = blocks.first()
    val key: String get() = first.key
}

/**
 * Where everything of the day's track stands, in dp from its top (server docs/day.md, "Track"): an hour is always
 * [perHour] tall, so a gap is as long as it looks. Only the words move: a line is never on another, it is pushed down
 * and a wire shows what it belongs to.
 */
class TrackLayout(private val track: DayTrackData, val perHour: Float, line: Float) {
    class Row(val entry: TrackEntry, val top: Float, val bottom: Float, val lineTop: Float)
    class Gap(val free: FreeTime, val top: Float, val bottom: Float)
    class Hour(val hour: Int, val y: Float)

    val height: Float = y(track.to) + PAD
    val rows: List<Row>
    val gaps: List<Gap>
    val hours: List<Hour>

    fun y(at: LocalDateTime): Float = PAD + Duration.between(track.from, at).toMinutes().coerceAtLeast(0) / 60f * perHour

    init {
        val entries = mutableListOf<MutableList<TrackBlock>>()
        track.blocks.sortedBy { it.start }.forEach { b ->
            val last = entries.lastOrNull()?.last()
            if (b.end == null && last != null && last.end == null && last.start == b.start) entries.last() += b else entries += mutableListOf(b)
        }
        var free = -1000f
        rows = entries.map { list ->
            val b = list.first()
            val top = y(b.start)
            val bottom = maxOf(b.end?.let(::y) ?: top, top + POINT)
            // A short one's words stand at its middle, a long one's at its start.
            val want = if (bottom - top < line + 14) (top + bottom) / 2 - line / 2 else top + 3
            val at = maxOf(want, free, 0f)
            free = at + line
            Row(TrackEntry(list), top, bottom, at)
        }
        gaps = track.free.mapNotNull { f ->
            var a = y(f.from) + 2
            var b = y(f.to) - 2
            // The words of what stands next to it take from the end they are at.
            val middle = (a + b) / 2
            rows.forEach { r ->
                val end = r.lineTop + line
                if (r.lineTop < b && end > a) { if (r.lineTop + line / 2 < middle) a = maxOf(a, end + 2) else b = minOf(b, r.lineTop - 2) }
            }
            if (b - a >= MIN_GAP) Gap(f, a, b) else null
        }
        hours = generateSequence(track.from.withMinute(0).plusHours(if (track.from.minute == 0) 0 else 1)) { it.plusHours(1) }
            .takeWhile { !it.isAfter(track.to) }.map { Hour(it.hour, y(it)) }.toList()
    }

    companion object {
        const val PAD = 8f
        const val POINT = 7f
        const val MIN_GAP = 12f
        /** An hour's height: as much as shows the whole day in [room], never so little that it can't be read nor so much that it is only air. */
        fun perHour(track: DayTrackData, room: Float): Float =
            ((room - PAD * 2) / (Duration.between(track.from, track.to).toMinutes() / 60f)).coerceIn(34f, 68f)
    }
}
