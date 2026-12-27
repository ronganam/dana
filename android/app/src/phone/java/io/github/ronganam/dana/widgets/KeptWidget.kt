package io.github.ronganam.dana.widgets

import android.content.Context
import android.content.Intent
import androidx.compose.runtime.Composable
import androidx.compose.runtime.remember
import androidx.compose.ui.geometry.CornerRadius
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.Size
import androidx.compose.ui.graphics.Path
import androidx.compose.ui.graphics.PathEffect
import androidx.compose.ui.graphics.StrokeCap
import androidx.compose.ui.graphics.StrokeJoin
import androidx.compose.ui.graphics.drawscope.DrawScope
import androidx.compose.ui.graphics.drawscope.Stroke
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.DpSize
import androidx.compose.ui.unit.dp
import androidx.glance.GlanceModifier
import androidx.glance.LocalContext
import androidx.glance.LocalGlanceId
import androidx.glance.LocalSize
import androidx.glance.appwidget.GlanceAppWidgetManager
import androidx.glance.appwidget.provideContent
import androidx.glance.layout.Alignment
import androidx.glance.layout.Box
import androidx.glance.layout.Column
import androidx.glance.layout.Row
import androidx.glance.layout.Spacer
import androidx.glance.layout.fillMaxSize
import androidx.glance.layout.fillMaxWidth
import androidx.glance.layout.height
import androidx.glance.layout.padding
import androidx.glance.layout.width
import androidx.glance.text.Text
import io.github.ronganam.dana.data.answerui.AnswerBlock
import io.github.ronganam.dana.data.answerui.AnswerChart
import io.github.ronganam.dana.data.answerui.BarChartBlock
import io.github.ronganam.dana.data.answerui.FactsBlock
import io.github.ronganam.dana.data.answerui.ListBlock
import io.github.ronganam.dana.data.answerui.TableBlock
import io.github.ronganam.dana.ui.components.isolate
import io.github.ronganam.dana.ui.theme.ToneScheme

/**
 * A kept answer (server docs/kept.md): a question asked once, whose answer stays on the home screen and stays right. The
 * server found out once how to answer it; every refresh reads the same things again, without a model.
 */
class KeptWidget : DayGlance() {
    @Composable
    override fun Draw(s: WidgetState) {
        val context = LocalContext.current
        val glance = LocalGlanceId.current
        val id = remember(glance) { runCatching { GlanceAppWidgetManager(context).getAppWidgetId(glance) }.getOrDefault(0) }
        Show(s.kept["$id"], KeptSetupActivity.intent(context, id))
    }

    override val sample = DpSize(220.dp, 150.dp)

    @Composable
    override fun Preview(s: WidgetState) = androidx.compose.runtime.CompositionLocalProvider(LocalLook provides s.look) { Show(WidgetSample.kept, Intent(LocalContext.current, KeptSetupActivity::class.java)) }

    @Composable
    fun Show(k: Kept?, setup: Intent) {
        val size = LocalSize.current
        val width = size.width - 32.dp
        Card(onClick = setup) {
            Column(GlanceModifier.fillMaxSize()) {
                when {
                    k == null -> { Text("Keep an answer here", style = style(W.ink, LINE, bold = true), maxLines = 1); Muted("Tap to ask something once. The answer stays current.") }
                    k.state == Kept.FAILED -> { Text(isolate(k.ask), style = style(W.ink, LINE, bold = true), maxLines = 2); Muted(k.error.ifBlank { "Dana couldn't answer that." }) }
                    k.blocks.isEmpty() && k.state == Kept.READY -> { Text(isolate(k.title.ifBlank { k.ask }), style = style(W.ink, LINE, bold = true), maxLines = 2); Muted("Nothing right now.") }
                    k.blocks.isEmpty() -> { Text(isolate(k.ask), style = style(W.ink, LINE, bold = true), maxLines = 2); Muted("Dana is finding out…") }
                    else -> {
                        val head = if (size.height < 100.dp) 0.dp else 24.dp
                        if (head > 0.dp) Row(GlanceModifier.fillMaxWidth().height(head)) {
                            Text(isolate(k.title.ifBlank { k.ask }), style = style(W.inkSoft, LINE - 1, bold = true), maxLines = 1, modifier = GlanceModifier.defaultWeight())
                            k.atWords()?.let { Gap(); Text(it, style = style(W.mute, 12), maxLines = 1) }
                        }
                        val room = size.height - 24.dp - head
                        // The second block only where the first has had its room.
                        val shown = if (room >= 220.dp) k.blocks.take(2) else k.blocks.take(1)
                        shown.forEach { b -> Block(b, width, room / shown.size) }
                    }
                }
            }
        }
    }

    @Composable
    private fun Block(b: AnswerBlock, width: Dp, height: Dp) {
        when (b) {
            // Words along the axis (categories, shops) are read as rows; months and days as a shape.
            is BarChartBlock if b.points.any { it.label.length > 5 } -> Breakdown(b, width, height)
            is AnswerChart -> Chart(b, width, height)
            is FactsBlock -> Facts(b.facts.map { it.label to it.value }, height)
            is ListBlock -> Rows(b.items.map { it.title to it.value.ifBlank { it.supporting } }, height)
            is TableBlock -> Rows(b.rows.map { r -> r.first() to if (r.size > 1) r.last() else "" }, height)
            else -> {}
        }
    }

    /** The first fact is the answer; the others go with it. */
    @Composable
    private fun Facts(facts: List<Pair<String, String>>, height: Dp) {
        val first = facts.first()
        Column(GlanceModifier.fillMaxWidth().height(height)) {
            Text(isolate(first.second), style = style(W.ink, if (height >= 60.dp) 28 else 20, bold = true), maxLines = 1)
            Text(isolate(first.first), style = style(W.inkSoft, SMALL), maxLines = 1)
            val more = ((height.value - 62) / ROW).toInt().coerceIn(0, 8)
            if (more > 0) { Spacer(GlanceModifier.height(6.dp)); Rows(facts.drop(1), (more * ROW).dp) }
        }
    }

    @Composable
    private fun Rows(rows: List<Pair<String, String>>, height: Dp) {
        val fit = (height.value / ROW).toInt().coerceIn(1, 10)
        val shown = if (rows.size > fit && fit > 1) rows.take(fit - 1) else rows.take(fit)
        Column(GlanceModifier.fillMaxWidth()) {
            shown.forEach { (a, v) ->
                Row(GlanceModifier.fillMaxWidth().height(ROW.dp), verticalAlignment = Alignment.CenterVertically) {
                    Text(isolate(a), style = style(W.ink, LINE - 1), maxLines = 1, modifier = GlanceModifier.defaultWeight())
                    if (v.isNotBlank()) { Gap(); Text(isolate(v), style = style(W.accent, LINE - 1, bold = true), maxLines = 1) }
                }
            }
            if (shown.size < rows.size) Text("${rows.size - shown.size} more", style = style(W.inkSoft, SMALL), maxLines = 1)
        }
    }

    /** A part of the whole in each row: its name, its amount and, behind them, how much of the largest it is. */
    @Composable
    private fun Breakdown(c: BarChartBlock, width: Dp, height: Dp) {
        val row = 26f
        val shown = c.points.take((height.value / row).toInt().coerceIn(1, 9))
        val top = c.points.maxOf { it.value }.coerceAtLeast(1e-9)
        val scheme = W.scheme()
        Box(GlanceModifier.fillMaxWidth().height((shown.size * row).dp)) {
            Picture(picture(LocalContext.current, width, (shown.size * row).dp) { w, _ ->
                shown.forEachIndexed { i, p ->
                    drawRoundRect(scheme.circuit.accent.copy(alpha = if (p.highlight) 0.32f else 0.16f), Offset(0f, i * row + 1.5f), Size(maxOf(6f, (p.value / top).toFloat() * w), row - 3), CornerRadius(7f))
                }
            }, c.summary)
            Column(GlanceModifier.fillMaxSize()) {
                shown.forEach { p ->
                    Row(GlanceModifier.fillMaxWidth().height(row.dp).padding(horizontal = 8.dp), verticalAlignment = Alignment.CenterVertically) {
                        Text(isolate(p.label), style = style(W.ink, LINE - 1), maxLines = 1, modifier = GlanceModifier.defaultWeight())
                        Gap(6.dp)
                        Text(p.display, style = style(W.ink, LINE - 1, bold = true), maxLines = 1)
                    }
                }
            }
        }
    }

    /** The number to read is the last one (or the one that stands out); the shape is how it came there. */
    @Composable
    private fun Chart(c: AnswerChart, width: Dp, height: Dp) {
        val key = c.points.firstOrNull { it.highlight } ?: c.points.last()
        val scheme = W.scheme()
        val head = 48f
        val room = height.value - head - 18
        Column(GlanceModifier.fillMaxWidth().height(height)) {
            Text(isolate(key.display), style = style(W.ink, BIG, bold = true), maxLines = 1)
            Text(isolate(key.label) + (c.reference?.let { " · ${isolate(it.label)} ${it.display}" } ?: ""), style = style(W.inkSoft, SMALL), maxLines = 1)
            if (room >= 24) {
                Picture(picture(LocalContext.current, width, room.dp) { w, h -> if (c is BarChartBlock) bars(c, key, scheme, w, h) else line(c, scheme, w, h) }, c.summary, GlanceModifier.width(width).height(room.dp))
                Row(GlanceModifier.width(width)) {
                    Text(isolate(c.points.first().label), style = style(W.mute, 12), maxLines = 1, modifier = GlanceModifier.defaultWeight())
                    Text(isolate(c.points.last().label), style = style(W.mute, 12), maxLines = 1)
                }
            }
        }
    }

    private fun DrawScope.top(c: AnswerChart) = maxOf(c.points.maxOf { it.value }, c.reference?.value ?: 0.0, 1e-9).toFloat()

    private fun DrawScope.reference(c: AnswerChart, s: ToneScheme, w: Float, y: Float) =
        drawLine(s.circuit.mute, Offset(0f, y), Offset(w, y), 1.2f, pathEffect = PathEffect.dashPathEffect(floatArrayOf(4f, 4f)))

    private fun DrawScope.bars(c: BarChartBlock, key: io.github.ronganam.dana.data.answerui.ChartPoint, s: ToneScheme, w: Float, h: Float) {
        val top = top(c)
        val slot = w / c.points.size
        val bar = minOf(slot * 0.68f, 34f)
        c.points.forEachIndexed { i, p ->
            val tall = ((p.value / top).toFloat() * (h - 6)).coerceAtLeast(2f)
            drawRoundRect(if (p === key) s.circuit.accent else s.circuit.accent.copy(alpha = 0.38f), Offset(slot * i + (slot - bar) / 2, h - tall), Size(bar, tall), CornerRadius(minOf(5f, bar / 3)))
        }
        c.reference?.let { reference(c, s, w, h - (it.value / top).toFloat() * (h - 6)) }
    }

    private fun DrawScope.line(c: AnswerChart, s: ToneScheme, w: Float, h: Float) {
        val low = c.points.minOf { it.value }.toFloat().let { if (it > top(c) * 0.5f) it - (top(c) - it) * 0.3f else 0f }
        val span = (top(c) - low).coerceAtLeast(1e-6f)
        fun at(i: Int) = Offset(5 + (w - 10) * i / (c.points.size - 1), 5 + (h - 10) * (1 - (c.points[i].value.toFloat() - low) / span))
        val path = Path().apply { c.points.indices.forEach { i -> at(i).let { if (i == 0) moveTo(it.x, it.y) else lineTo(it.x, it.y) } } }
        c.reference?.takeIf { it.value >= low }?.let { reference(c, s, w, 5 + (h - 10) * (1 - (it.value.toFloat() - low) / span)) }
        drawPath(path, s.circuit.accent, style = Stroke(2.5f, cap = StrokeCap.Round, join = StrokeJoin.Round))
        drawCircle(s.circuit.accent, 4.5f, at(c.points.lastIndex))
    }

    private companion object { const val ROW = 22f }
}
