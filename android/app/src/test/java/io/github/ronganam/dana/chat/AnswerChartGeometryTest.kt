package io.github.ronganam.dana.chat

import io.github.ronganam.dana.data.answerui.AnswerChartGeometry
import io.github.ronganam.dana.data.answerui.AnswerChartGeometry.Frame
import io.github.ronganam.dana.data.answerui.AnswerChartGeometry.Range
import io.github.ronganam.dana.data.answerui.BarChartBlock
import io.github.ronganam.dana.data.answerui.ChartPoint
import io.github.ronganam.dana.data.answerui.ChartReference
import io.github.ronganam.dana.data.answerui.ChartTick
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

/** Where an answer's charts put their bars, points and labels ([AnswerChartGeometry]). */
class AnswerChartGeometryTest {
    private val frame = Frame(left = 40f, top = 20f, right = 340f, bottom = 170f)

    private fun chart(vararg values: Double, max: Double = 0.0, ticks: List<Double> = emptyList(), reference: Double? = null) = BarChartBlock(
        points = values.map { ChartPoint(label = "x", value = it) },
        max = max,
        ticks = ticks.map { ChartTick(it, "") },
        reference = reference?.let { ChartReference(it) }
    )

    @Test
    fun theAxisRunsFromZeroToTheServersMax() {
        assertEquals(Range(0.0, 3000.0), AnswerChartGeometry.range(chart(2310.0, 2960.0, max = 3000.0, ticks = listOf(0.0, 1500.0, 3000.0), reference = 2480.0)))
    }

    @Test
    fun theAxisStretchesToWhatItMustShow() {
        assertEquals("a value or reference over max", Range(0.0, 120.0), AnswerChartGeometry.range(chart(80.0, max = 100.0, reference = 120.0)))
        assertEquals("a negative value", Range(-50.0, 100.0), AnswerChartGeometry.range(chart(-50.0, 100.0, max = 100.0)))
        assertEquals("all zero is never empty", Range(0.0, 1.0), AnswerChartGeometry.range(chart(0.0, 0.0)))
    }

    @Test
    fun valuesMapToYAndTicksLineUp() {
        val range = Range(0.0, 3000.0)
        assertEquals(170f, AnswerChartGeometry.y(0.0, range, frame), 0.01f)
        assertEquals(20f, AnswerChartGeometry.y(3000.0, range, frame), 0.01f)
        assertEquals(95f, AnswerChartGeometry.y(1500.0, range, frame), 0.01f)
        assertEquals("clamped into the plot", 20f, AnswerChartGeometry.y(9000.0, range, frame), 0.01f)
    }

    @Test
    fun barsSitCentredInTheirSlotsFromZero() {
        val range = Range(0.0, 3000.0)
        // Six slots of 50px: bars 31px wide (62%).
        val first = AnswerChartGeometry.bar(0, 6, 1500.0, range, frame, maxWidth = 100f)
        assertEquals(65f, (first.left + first.right) / 2, 0.01f)
        assertEquals(31f, first.right - first.left, 0.01f)
        assertEquals(95f, first.top, 0.01f)
        assertEquals(170f, first.bottom, 0.01f)
        assertFalse(first.down)
        val capped = AnswerChartGeometry.bar(5, 6, 3000.0, range, frame, maxWidth = 20f)
        assertEquals(20f, capped.right - capped.left, 0.01f)
        assertEquals(315f, (capped.left + capped.right) / 2, 0.01f)
    }

    @Test
    fun aNegativeBarHangsBelowZero() {
        val range = Range(-100.0, 100.0)
        val bar = AnswerChartGeometry.bar(0, 2, -50.0, range, frame, maxWidth = 100f)
        assertTrue(bar.down)
        assertEquals(95f, bar.top, 0.01f)
        assertEquals(132.5f, bar.bottom, 0.01f)
    }

    @Test
    fun aTapPicksTheSlotUnderIt() {
        assertEquals(0, AnswerChartGeometry.indexAt(0f, 6, frame))
        assertEquals(0, AnswerChartGeometry.indexAt(89f, 6, frame))
        assertEquals(1, AnswerChartGeometry.indexAt(91f, 6, frame))
        assertEquals(5, AnswerChartGeometry.indexAt(999f, 6, frame))
    }

    @Test
    fun xLabelsThinOutSoTheyNeverTouchAndTheLastStays() {
        // 24 slots of 12.5px; labels 30px wide with 8px between need every 4th.
        assertEquals(1, AnswerChartGeometry.labelStride(30f, 6, frame, gap = 8f))
        val stride = AnswerChartGeometry.labelStride(30f, 24, frame, gap = 8f)
        assertEquals(4, stride)
        val shown = (0 until 24).filter { AnswerChartGeometry.labelShown(it, 24, stride) }
        assertEquals(23, shown.last())
        assertTrue(shown.zipWithNext().all { (a, b) -> (b - a) * 12.5f >= 38f })
    }

    @Test
    fun labelsStayInsideTheCanvas() {
        assertEquals(0f, AnswerChartGeometry.labelLeft(10f, 40f, 300f), 0.01f)
        assertEquals(260f, AnswerChartGeometry.labelLeft(295f, 40f, 300f), 0.01f)
        assertEquals(130f, AnswerChartGeometry.labelLeft(150f, 40f, 300f), 0.01f)
        assertEquals(46f, AnswerChartGeometry.labelAbove(80f, 30f, 4f), 0.01f)
        assertEquals("never above the top", 0f, AnswerChartGeometry.labelAbove(10f, 30f, 4f), 0.01f)
    }
}
