package io.github.ronganam.dana.ui.components.answerui

import androidx.compose.foundation.Canvas
import androidx.compose.foundation.gestures.detectTapGestures
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.geometry.CornerRadius
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.RoundRect
import androidx.compose.ui.geometry.Size
import androidx.compose.ui.graphics.BlendMode
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.CompositingStrategy
import androidx.compose.ui.graphics.Path
import androidx.compose.ui.graphics.PathEffect
import androidx.compose.ui.graphics.StrokeCap
import androidx.compose.ui.graphics.StrokeJoin
import androidx.compose.ui.graphics.drawscope.DrawScope
import androidx.compose.ui.graphics.drawscope.Stroke
import androidx.compose.ui.graphics.graphicsLayer
import androidx.compose.ui.graphics.luminance
import androidx.compose.ui.input.pointer.pointerInput
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.TextMeasurer
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.drawText
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.rememberTextMeasurer
import androidx.compose.ui.unit.dp
import io.github.ronganam.dana.data.answerui.AnswerChart
import io.github.ronganam.dana.data.answerui.AnswerChartGeometry
import io.github.ronganam.dana.data.answerui.AnswerChartGeometry.Frame
import io.github.ronganam.dana.data.answerui.BarChartBlock
import io.github.ronganam.dana.data.answerui.LineChartBlock
import io.github.ronganam.dana.ui.components.content
import io.github.ronganam.dana.ui.theme.circuitColors
import kotlin.math.max
import kotlin.math.min

/** A bar chart: the highlighted bar (and a tapped one) in the accent with its value above, the others muted. */
@Composable
internal fun AnswerBarChart(block: BarChartBlock, style: AnswerUiStyle) = AnswerChartBlock(block, style, bars = true)

/** A line chart: the line in the accent, the last point marked; a tap shows a point's value. */
@Composable
internal fun AnswerLineChart(block: LineChartBlock, style: AnswerUiStyle) = AnswerChartBlock(block, style, bars = false)

/** What a chart is painted with, from the theme. */
private class ChartPaint(
    val accent: Color,
    val muted: Color,
    val grid: Color,
    val reference: Color,
    val axis: TextStyle,
    val axisStrong: TextStyle,
    val value: TextStyle
)

/**
 * The chart, its title above and the reference's legend below (a dashed
 * swatch, its words and value: a legend never collides with the bars).
 * Gridlines at the server's `ticks` with their words at the start, x labels
 * thinned so they never touch. A tap or a long press on a slot shows that
 * point's value; again hides it. Screen readers read the server's `summary`.
 */
@Composable
private fun AnswerChartBlock(chart: AnswerChart, style: AnswerUiStyle, bars: Boolean) {
    val c = circuitColors
    val cs = MaterialTheme.colorScheme
    val light = cs.background.luminance() > 0.5f
    val axis = style.axis.content().copy(color = c.inkSoft)
    val paint = ChartPaint(
        accent = cs.primary,
        // About 3:1 against the canvas in both themes, so the other bars still read.
        muted = cs.primary.copy(alpha = if (light) 0.62f else 0.5f),
        grid = cs.outlineVariant,
        reference = c.inkSoft,
        axis = axis,
        axisStrong = axis.copy(color = c.ink, fontWeight = FontWeight.Medium),
        value = axis.copy(color = cs.primary, fontWeight = FontWeight.SemiBold)
    )
    val measurer = rememberTextMeasurer()
    var picked by remember(chart) { mutableStateOf<Int?>(null) }
    val count = chart.points.size
    val range = remember(chart) { AnswerChartGeometry.range(chart) }
    val described = chart.summary.ifBlank { chart.title }

    Column(Modifier.fillMaxWidth()) {
        BlockTitle(chart.title, style)
        Canvas(
            Modifier
                .fillMaxWidth()
                .height(style.chartHeight)
                // Its own layer, so a value's backing and a point's ring can clear what is under them to whatever the chart sits on.
                .graphicsLayer { compositingStrategy = CompositingStrategy.Offscreen }
                .semantics { contentDescription = described }
                .pointerInput(chart) {
                    fun pick(x: Float) {
                        val frame = chartFrame(measurer, chart, paint.axis, size.width.toFloat(), size.height.toFloat(), 6.dp.toPx())
                        val i = AnswerChartGeometry.indexAt(x, count, frame)
                        picked = if (picked == i) null else i
                    }
                    detectTapGestures(onTap = { pick(it.x) }, onLongPress = { pick(it.x) })
                }
        ) {
            val frame = chartFrame(measurer, chart, paint.axis, size.width, size.height, 6.dp.toPx())
            grid(measurer, chart, range, frame, paint)
            chart.reference?.let { ref ->
                val y = AnswerChartGeometry.y(ref.value, range, frame)
                drawLine(
                    paint.reference, Offset(frame.left, y), Offset(frame.right, y), 1.5.dp.toPx(),
                    pathEffect = PathEffect.dashPathEffect(floatArrayOf(6.dp.toPx(), 4.dp.toPx()))
                )
            }
            val shown = picked ?: if (bars) chart.points.indexOfFirst { it.highlight }.takeIf { it >= 0 } else null
            if (bars) bars(chart, range, frame, paint, shown) else line(chart, range, frame, paint, picked)
            xLabels(measurer, chart, frame, paint, shown)
            shown?.let { i -> valueLabel(measurer, chart, range, frame, paint, i, bars) }
        }
        chart.reference?.takeIf { it.label.isNotBlank() || it.display.isNotBlank() }?.let { ref ->
            Row(Modifier.padding(top = 8.dp), verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                Canvas(Modifier.size(width = 18.dp, height = 2.dp)) {
                    drawLine(
                        paint.reference, Offset(0f, size.height / 2), Offset(size.width, size.height / 2), size.height,
                        pathEffect = PathEffect.dashPathEffect(floatArrayOf(6.dp.toPx(), 4.dp.toPx()))
                    )
                }
                if (ref.label.isNotBlank()) Text(ref.label, style = style.supporting.content(), color = c.inkSoft, maxLines = 1)
                if (ref.display.isNotBlank()) Text(ref.display, style = style.supporting.value(), color = c.ink, maxLines = 1)
            }
        }
    }
}

/**
 * The plot: a gutter at the start as wide as the widest tick label, room
 * above for a value and below for the x labels; [gap] (px) between a label
 * and the plot.
 */
private fun chartFrame(measurer: TextMeasurer, chart: AnswerChart, axis: TextStyle, width: Float, height: Float, gap: Float): Frame {
    val lineHeight = measurer.measure("0", axis).size.height.toFloat()
    val widestTick = chart.ticks.maxOfOrNull { measurer.measure(it.display, axis).size.width }?.toFloat() ?: 0f
    val gutter = if (widestTick > 0f) widestTick + 2 * gap else 0f
    return Frame(left = gutter, top = lineHeight + gap, right = width, bottom = height - lineHeight - gap)
}

/** Gridlines at the ticks (the zero line a little stronger), their words right-aligned in the gutter. */
private fun DrawScope.grid(measurer: TextMeasurer, chart: AnswerChart, range: AnswerChartGeometry.Range, frame: Frame, paint: ChartPaint) {
    chart.ticks.forEach { t ->
        val y = AnswerChartGeometry.y(t.value, range, frame)
        drawLine(paint.grid, Offset(frame.left, y), Offset(frame.right, y), if (t.value == 0.0) 1.5.dp.toPx() else 1.dp.toPx())
        if (t.display.isBlank()) return@forEach
        val m = measurer.measure(t.display, paint.axis)
        val top = (y - m.size.height / 2f).coerceIn(0f, max(0f, size.height - m.size.height))
        drawText(m, topLeft = Offset(frame.left - 6.dp.toPx() - m.size.width, top))
    }
}

/** Bars with rounded ends away from zero: [shown] (the highlight or the tapped one) in the accent, the rest muted. */
private fun DrawScope.bars(chart: AnswerChart, range: AnswerChartGeometry.Range, frame: Frame, paint: ChartPaint, shown: Int?) {
    val count = chart.points.size
    chart.points.forEachIndexed { i, p ->
        val r = AnswerChartGeometry.bar(i, count, p.value, range, frame, maxWidth = 40.dp.toPx())
        val h = r.bottom - r.top
        if (h <= 0f) return@forEachIndexed
        val radius = CornerRadius(min(6.dp.toPx(), min((r.right - r.left) / 2, h)))
        val round = RoundRect(
            r.left, r.top, r.right, r.bottom,
            topLeftCornerRadius = if (r.down) CornerRadius.Zero else radius,
            topRightCornerRadius = if (r.down) CornerRadius.Zero else radius,
            bottomLeftCornerRadius = if (r.down) radius else CornerRadius.Zero,
            bottomRightCornerRadius = if (r.down) radius else CornerRadius.Zero
        )
        drawPath(Path().apply { addRoundRect(round) }, if (i == shown || p.highlight) paint.accent else paint.muted)
    }
}

/** The line through the slot centres, dots on few points, the last point (and a tapped one with its guide) marked. */
private fun DrawScope.line(chart: AnswerChart, range: AnswerChartGeometry.Range, frame: Frame, paint: ChartPaint, picked: Int?) {
    val count = chart.points.size
    val pts = chart.points.mapIndexed { i, p -> Offset(AnswerChartGeometry.centre(i, count, frame), AnswerChartGeometry.y(p.value, range, frame)) }
    picked?.let { i -> drawLine(paint.grid, Offset(pts[i].x, frame.top), Offset(pts[i].x, frame.bottom), 1.dp.toPx()) }
    val path = Path().apply { pts.forEachIndexed { i, o -> if (i == 0) moveTo(o.x, o.y) else lineTo(o.x, o.y) } }
    drawPath(path, paint.accent, style = Stroke(width = 2.5.dp.toPx(), cap = StrokeCap.Round, join = StrokeJoin.Round))
    if (count <= 12) pts.forEach { drawCircle(paint.accent, 3.dp.toPx(), it) }
    listOfNotNull(pts.lastIndex, picked).distinct().forEach { i ->
        drawCircle(Color.Black, 6.5.dp.toPx(), pts[i], blendMode = BlendMode.Clear)
        drawCircle(paint.accent, 4.5.dp.toPx(), pts[i])
    }
}

/** The x labels under their slots, as many as fit without touching (the last always); [shown]'s in ink. */
private fun DrawScope.xLabels(measurer: TextMeasurer, chart: AnswerChart, frame: Frame, paint: ChartPaint, shown: Int?) {
    val count = chart.points.size
    val measured = chart.points.mapIndexed { i, p -> measurer.measure(p.label, if (i == shown) paint.axisStrong else paint.axis) }
    val widest = measured.maxOfOrNull { it.size.width }?.toFloat() ?: 0f
    val stride = AnswerChartGeometry.labelStride(widest, count, frame, gap = 8.dp.toPx())
    val top = frame.bottom + 6.dp.toPx()
    measured.forEachIndexed { i, m ->
        if (!AnswerChartGeometry.labelShown(i, count, stride) || chart.points[i].label.isBlank()) return@forEachIndexed
        drawText(m, topLeft = Offset(AnswerChartGeometry.labelLeft(AnswerChartGeometry.centre(i, count, frame), m.size.width.toFloat(), size.width), top))
    }
}

/** Point [i]'s value in the accent above its bar or point, kept inside the canvas. */
private fun DrawScope.valueLabel(
    measurer: TextMeasurer, chart: AnswerChart, range: AnswerChartGeometry.Range, frame: Frame, paint: ChartPaint, i: Int, bars: Boolean
) {
    val p = chart.points.getOrNull(i) ?: return
    val text = p.display.ifBlank { return }
    val m = measurer.measure(text, paint.value)
    val count = chart.points.size
    val anchor = if (bars) AnswerChartGeometry.bar(i, count, p.value, range, frame, maxWidth = 40.dp.toPx()).top
    else AnswerChartGeometry.y(p.value, range, frame) - 6.dp.toPx()
    val left = AnswerChartGeometry.labelLeft(AnswerChartGeometry.centre(i, count, frame), m.size.width.toFloat(), size.width)
    val top = AnswerChartGeometry.labelAbove(anchor, m.size.height.toFloat(), 4.dp.toPx())
    val pad = 4.dp.toPx()
    // Cleared behind the words, so a gridline or the reference passing there never cuts through them.
    drawRoundRect(Color.Black, Offset(left - pad, top), Size(m.size.width + 2 * pad, m.size.height.toFloat()), CornerRadius(pad), blendMode = BlendMode.Clear)
    drawText(m, topLeft = Offset(left, top))
}
