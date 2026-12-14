package io.github.ronganam.dana.data.answerui

import kotlin.math.ceil
import kotlin.math.max
import kotlin.math.min

/**
 * Where an answer's bar and line charts put things (pixels, y down), apart
 * from Compose so it is unit-tested. One slot per point across the plot;
 * bars sit centred in their slot, a line's points on the slot centres, so x
 * labels line up for both.
 */
object AnswerChartGeometry {

    /** The plot inside the canvas (the gutter for the tick labels and the x labels left out). */
    data class Frame(val left: Float, val top: Float, val right: Float, val bottom: Float) {
        val width: Float get() = right - left
        val height: Float get() = bottom - top
    }

    /** The values the axis spans: [low] at the bottom (0 unless something is below it), [high] at the top. */
    data class Range(val low: Double, val high: Double)

    /** One bar's rectangle; its rounded end is [top] (the end away from zero when [down] is false). */
    data class BarRect(val left: Float, val top: Float, val right: Float, val bottom: Float, val down: Boolean)

    /** A bar's share of its slot. */
    const val BAR_FILL = 0.62f

    /**
     * The axis: from 0 (or the lowest tick or value below it) to the server's
     * `max` (or the highest tick, value or reference above it). Never empty.
     */
    fun range(chart: AnswerChart): Range {
        val values = chart.points.map { it.value } + chart.ticks.map { it.value } + listOfNotNull(chart.reference?.value)
        val finite = values.filter { it.isFinite() }
        val low = min(0.0, finite.minOrNull() ?: 0.0)
        val high = max(chart.max.takeIf { it.isFinite() } ?: 0.0, finite.maxOrNull() ?: 0.0)
        return if (high > low) Range(low, high) else Range(low, low + 1.0)
    }

    /** The y of [value] on [frame] (clamped into the plot). */
    fun y(value: Double, range: Range, frame: Frame): Float {
        val share = ((value - range.low) / (range.high - range.low)).takeIf { it.isFinite() }?.coerceIn(0.0, 1.0) ?: 0.0
        return (frame.bottom - share * frame.height).toFloat()
    }

    /** The width of one point's slot. */
    fun slot(count: Int, frame: Frame): Float = frame.width / count.coerceAtLeast(1)

    /** The centre x of slot [index]. */
    fun centre(index: Int, count: Int, frame: Frame): Float = frame.left + (index + 0.5f) * slot(count, frame)

    /** Bar [index] of [count] with [value]: [BAR_FILL] of its slot, at most [maxWidth] wide, from zero to the value. */
    fun bar(index: Int, count: Int, value: Double, range: Range, frame: Frame, maxWidth: Float): BarRect {
        val w = min(slot(count, frame) * BAR_FILL, maxWidth)
        val cx = centre(index, count, frame)
        val zero = y(0.0, range, frame)
        val v = y(value, range, frame)
        return BarRect(cx - w / 2, min(zero, v), cx + w / 2, max(zero, v), down = value < 0)
    }

    /** The slot under [x] (a tap), clamped to the points. */
    fun indexAt(x: Float, count: Int, frame: Frame): Int =
        ((x - frame.left) / slot(count, frame)).toInt().coerceIn(0, (count - 1).coerceAtLeast(0))

    /**
     * Every how many x labels one is shown so the widest ([widest], px) never
     * touches its neighbour ([gap] between them): 1 when all fit.
     */
    fun labelStride(widest: Float, count: Int, frame: Frame, gap: Float): Int {
        val slot = slot(count, frame)
        if (slot <= 0f) return count.coerceAtLeast(1)
        return ceil((widest + gap) / slot).toInt().coerceIn(1, count.coerceAtLeast(1))
    }

    /** Which x labels are shown with [stride]: counted back from the last (usually the newest), so it always shows. */
    fun labelShown(index: Int, count: Int, stride: Int): Boolean = (count - 1 - index) % stride.coerceAtLeast(1) == 0

    /**
     * The left of a label [width] wide centred on [centre], kept inside
     * 0…[canvasWidth] (the first and last labels shift in instead of
     * being cut).
     */
    fun labelLeft(centre: Float, width: Float, canvasWidth: Float): Float =
        (centre - width / 2).coerceIn(0f, max(0f, canvasWidth - width))

    /** The top of a value label [height] tall above [barTop] with [gap] between, never above the canvas. */
    fun labelAbove(barTop: Float, height: Float, gap: Float): Float = max(0f, barTop - gap - height)
}
