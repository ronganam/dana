package io.github.ronganam.dana.day

import io.github.ronganam.dana.data.models.DayTrackData
import io.github.ronganam.dana.data.models.FreeTime
import io.github.ronganam.dana.data.models.TrackBlock
import io.github.ronganam.dana.ui.screens.day.TrackLayout
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test
import java.time.LocalDateTime

/** The day's track (server docs/day.md, "Track"): time is always to scale and words never cover each other. */
class TrackLayoutTest {
    private fun at(h: Int, m: Int = 0) = LocalDateTime.of(2026, 12, 15, h, m)
    private fun block(key: String, from: LocalDateTime, to: LocalDateTime?) = TrackBlock(key, key, "event", from, to)

    private val layout = TrackLayout(
        DayTrackData(
            true, at(8), at(22),
            listOf(block("a", at(9), at(9, 15)), block("b", at(9, 15), at(9, 30)), block("c", at(9, 30), null), block("d", at(9, 30), null), block("e", at(18), at(20))),
            listOf(FreeTime(at(9, 30), at(18), "8 hours free"), FreeTime(at(20), at(22), "2 hours free"))
        ), perHour = 40f, line = 28f
    )

    @Test
    fun `an hour is as tall in the evening as in the morning`() {
        assertEquals(40f, layout.y(at(9)) - layout.y(at(8)), 0.01f)
        assertEquals(40f, layout.y(at(21)) - layout.y(at(20)), 0.01f)
        val evening = layout.rows.last()
        assertEquals(80f, evening.bottom - evening.top, 0.01f)
    }

    @Test
    fun `lines are pushed apart, points of one minute share one, and free time starts under the words`() {
        assertEquals(listOf(1, 1, 2, 1), layout.rows.map { it.entry.blocks.size })
        layout.rows.zipWithNext { a, b -> assertTrue(b.lineTop >= a.lineTop + 28f) }
        assertTrue(layout.gaps.first().top >= layout.rows[2].lineTop + 28f)
    }
}
