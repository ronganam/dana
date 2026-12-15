package io.github.ronganam.dana.ui.screens.money.charts

import androidx.compose.foundation.Canvas
import androidx.compose.foundation.gestures.awaitEachGesture
import androidx.compose.foundation.gestures.awaitFirstDown
import androidx.compose.foundation.gestures.calculateCentroid
import androidx.compose.foundation.gestures.calculatePan
import androidx.compose.foundation.gestures.calculateZoom
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.material3.MaterialTheme
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.rememberUpdatedState
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clipToBounds
import androidx.compose.ui.geometry.CornerRadius
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.Size
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.Path
import androidx.compose.ui.graphics.StrokeJoin
import androidx.compose.ui.graphics.drawscope.DrawScope
import androidx.compose.ui.graphics.drawscope.Fill
import androidx.compose.ui.graphics.drawscope.Stroke
import androidx.compose.ui.hapticfeedback.HapticFeedbackType
import androidx.compose.ui.input.pointer.PointerEventTimeoutCancellationException
import androidx.compose.ui.input.pointer.pointerInput
import androidx.compose.ui.input.pointer.positionChange
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.platform.LocalHapticFeedback
import androidx.compose.ui.semantics.CustomAccessibilityAction
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.customActions
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.TextMeasurer
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.drawText
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.rememberTextMeasurer
import androidx.compose.ui.text.style.TextDirection
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.Constraints
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import io.github.ronganam.dana.data.money.FlowLayout
import io.github.ronganam.dana.data.money.FlowZoom
import io.github.ronganam.dana.data.money.MoneyFormat
import kotlin.math.abs
import kotlin.math.max

/** The sizes a [FlowLayout] is made with, in px: a bar's width, the gap between two, a label's height. */
data class FlowSizes(val bar: Double, val gap: Double, val label: Double, val right: Double, val base: Double)

@Composable
fun flowSizes(narrow: Boolean): FlowSizes = with(LocalDensity.current) {
    FlowSizes(10.dp.toPx().toDouble(), 8.dp.toPx().toDouble(), (30.sp.toPx() + 6.dp.toPx()).toDouble(), (if (narrow) 92.dp else 150.dp).toPx().toDouble(), 260.dp.toPx().toDouble())
}

private enum class Start { TAP, HOLD, MOVE, GONE }

/**
 * The Flow chart (a Sankey). A tap opens a part ([onTap]; -1 = beside everything), a hold picks one
 * ([onHold]: its money is lit, the rest fades), two fingers zoom and one finger then moves the chart;
 * where it can't move any further, and while it isn't zoomed, the page scrolls as usual. Text keeps its
 * size in a zoom, so longer names fit.
 */
@Composable
fun FlowChart(
    layout: FlowLayout,
    zoom: FlowZoom,
    lit: Int?,
    description: String,
    onZoom: (FlowZoom) -> Unit,
    onTap: (Int) -> Unit,
    onHold: (Int) -> Unit,
    modifier: Modifier = Modifier
) {
    val g = layout.graph
    val tm = rememberTextMeasurer(cacheSize = 256)
    val ink = chartInk()
    val paper = MaterialTheme.colorScheme.surfaceContainerLow
    val name = MaterialTheme.typography.labelMedium.copy(fontSize = 12.sp, lineHeight = 15.sp, fontWeight = FontWeight.Medium, color = ink.ink, textDirection = TextDirection.Content)
    val sub = MaterialTheme.typography.labelSmall.copy(fontSize = 11.sp, lineHeight = 14.sp, color = ink.axis, textDirection = TextDirection.Ltr, fontFeatureSettings = "tnum")
    val haptic = LocalHapticFeedback.current
    val z by rememberUpdatedState(zoom)
    val setZoom by rememberUpdatedState(onZoom)
    val tap by rememberUpdatedState(onTap)
    val hold by rememberUpdatedState(onHold)
    val slack = with(LocalDensity.current) { 8.dp.toPx() }
    val height = with(LocalDensity.current) { layout.h.toFloat().toDp() }
    val trace = lit?.let { g.trace(it) }

    /** The part at a point: a bar with its label first, else the ribbon there (where it goes to, or came from at Income). */
    fun hit(p: Offset): Int {
        layout.spots.forEachIndexed { i, s ->
            val x = z.px(s.x)
            val mid = z.py(s.mid)
            val top = z.py(s.y); val bottom = z.py(s.y + s.h)
            val room = layout.labelRoom(s.x, z.scale.toDouble()).toFloat() * 0.6f
            if (p.x >= x - slack && p.x <= x + layout.bar + slack && p.y >= top - slack / 2 && p.y <= bottom + slack / 2) return i
            // Right of the last column there's nothing but its labels: all of a bar's height is its own.
            if (s.x == layout.columns.last() && p.x >= x && p.y in top..bottom) return i
            if (p.x >= x && p.x <= x + layout.bar + room && abs(p.y - mid) <= slack * 2) return i
        }
        layout.ribbons.forEachIndexed { i, r ->
            val x0 = z.px(r.x0 - layout.bar) + layout.bar.toFloat(); val x1 = z.px(r.x1)
            if (p.x < x0 || p.x > x1) return@forEachIndexed
            val t = (p.x - x0) / (x1 - x0)
            // The ribbon's cubic, close enough to its smoothstep.
            val e = t * t * (3 - 2 * t)
            val y = z.py(r.y0 + (r.y1 - r.y0) * e)
            if (p.y >= y - slack / 2 && p.y <= y + r.h * z.scale + slack / 2) {
                val l = g.links[i]
                return if (g.nodes[l.to].type == "income") l.from else l.to
            }
        }
        return -1
    }

    Canvas(
        modifier
            .fillMaxWidth()
            .height(height)
            .clipToBounds()
            .semantics {
                contentDescription = description
                customActions = g.nodes.mapIndexedNotNull { i, n ->
                    if (n.go == null) null
                    else CustomAccessibilityAction("Open ${n.label}, ${MoneyFormat.whole(n.amount)}") { tap(i); true }
                }
            }
            .pointerInput(layout) {
                awaitEachGesture {
                    val down = awaitFirstDown(requireUnconsumed = false)
                    var moved = Offset.Zero
                    val start = try {
                        withTimeout(viewConfiguration.longPressTimeoutMillis) {
                            var out: Start? = null
                            while (out == null) {
                                val ev = awaitPointerEvent()
                                moved += ev.changes.firstOrNull { it.id == down.id }?.positionChange() ?: Offset.Zero
                                out = when {
                                    ev.changes.count { it.pressed } > 1 -> Start.MOVE
                                    ev.changes.any { it.isConsumed } -> Start.GONE
                                    ev.changes.none { it.pressed } -> Start.TAP
                                    moved.getDistance() > viewConfiguration.touchSlop -> Start.MOVE
                                    else -> null
                                }
                            }
                            out
                        }
                    } catch (_: PointerEventTimeoutCancellationException) { Start.HOLD }
                    when (start) {
                        Start.GONE -> return@awaitEachGesture
                        Start.TAP -> { currentEvent.changes.forEach { it.consume() }; tap(hit(down.position)); return@awaitEachGesture }
                        Start.HOLD -> {
                            haptic.performHapticFeedback(HapticFeedbackType.LongPress)
                            hold(hit(down.position))
                            do { val ev = awaitPointerEvent(); ev.changes.forEach { it.consume() } } while (ev.changes.any { it.pressed })
                            return@awaitEachGesture
                        }
                        Start.MOVE -> Unit
                    }
                    // From here it's a pinch or a drag; the event that said so counts too.
                    var now = z
                    var first = true
                    var ours = false
                    var ev = currentEvent
                    while (ev.changes.any { it.pressed }) {
                        val next = if (ev.changes.count { it.pressed } > 1) {
                            ours = true
                            val c = ev.calculateCentroid(useCurrent = true)
                            val p = ev.calculatePan()
                            now.by(ev.calculateZoom(), c.x, c.y).pan(p.x, p.y)
                        } else {
                            if (!ours && ev.changes.any { it.isConsumed }) return@awaitEachGesture   // the page has it
                            val p = if (first) moved else ev.calculatePan()
                            // Along the page, only what the chart can still move: at its edge the page scrolls.
                            val to = now.pan(p.x, p.y)
                            if (!ours && (if (abs(p.y) > abs(p.x)) to.y == now.y else to.x == now.x)) now else to
                        }
                        if (next != now) { ours = true; now = next; setZoom(next) }
                        else if (!ours) return@awaitEachGesture
                        if (ours) ev.changes.forEach { it.consume() }
                        first = false
                        ev = awaitPointerEvent()
                    }
                }
            }
    ) {
        val bar = layout.bar.toFloat()
        layout.ribbons.forEachIndexed { i, r ->
            val x0 = zoom.px(r.x0 - layout.bar) + bar; val x1 = zoom.px(r.x1)
            if (x1 < 0 || x0 > size.width) return@forEachIndexed
            val y0 = zoom.py(r.y0); val y1 = zoom.py(r.y1); val th = max(1f, (r.h * zoom.scale).toFloat()); val xm = (x0 + x1) / 2
            val p = Path().apply {
                moveTo(x0, y0); cubicTo(xm, y0, xm, y1, x1, y1); lineTo(x1, y1 + th); cubicTo(xm, y1 + th, xm, y0 + th, x0, y0 + th); close()
            }
            val alpha = if (trace == null) 0.32f else if (i in trace.links) 0.6f else 0.07f
            drawPath(p, MoneyPalette.flowSlot(g.nodes[g.links[i].to].slot).copy(alpha = alpha))
        }
        layout.spots.forEachIndexed { i, s ->
            val n = g.nodes[i]
            val x = zoom.px(s.x)
            val h = max(1.dp.toPx(), (s.h * zoom.scale).toFloat())
            val alpha = if (trace == null || i in trace.nodes) 1f else 0.35f
            drawRoundRect(MoneyPalette.flowSlot(n.slot).copy(alpha = alpha), Offset(x, zoom.py(s.y)), Size(bar, h), CornerRadius(2.dp.toPx()))
            val room = (layout.labelRoom(s.x, zoom.scale.toDouble()) - 10.dp.toPx()).toFloat()
            flowLabel(tm, n.label, MoneyFormat.whole(n.amount), x + bar + 6.dp.toPx(), zoom.py(s.mid), room, name, sub, paper, alpha)
        }
    }
}

/** A bar's name over its amount, beside it, with a halo of the [paper] so it reads over the ribbons. */
private fun DrawScope.flowLabel(tm: TextMeasurer, name: String, amount: String, x: Float, y: Float, room: Float, style: TextStyle, sub: TextStyle, paper: Color, alpha: Float) {
    if (x > size.width || x + room < 0 || y < -40.dp.toPx() || y > size.height + 40.dp.toPx() || room < 12.dp.toPx()) return
    val fit = Constraints(maxWidth = room.toInt())
    val a = tm.measure(name, style, TextOverflow.Ellipsis, softWrap = false, maxLines = 1, constraints = fit)
    val b = tm.measure(amount, sub, TextOverflow.Ellipsis, softWrap = false, maxLines = 1, constraints = fit)
    var top = y - (a.size.height + b.size.height) / 2f
    for (t in listOf(a, b)) {
        drawText(t, paper.copy(alpha = alpha), Offset(x, top), drawStyle = Stroke(3.dp.toPx(), join = StrokeJoin.Round))
        drawText(t, t.layoutInput.style.color.copy(alpha = alpha), Offset(x, top), drawStyle = Fill)
        top += t.size.height
    }
}
