package io.github.ronganam.dana.widgets

import androidx.compose.runtime.Composable
import androidx.compose.ui.unit.DpSize
import androidx.compose.ui.unit.dp
import androidx.glance.GlanceModifier
import androidx.glance.LocalContext
import androidx.glance.LocalSize
import androidx.glance.layout.Alignment
import androidx.glance.layout.Column
import androidx.glance.layout.Row
import androidx.glance.layout.Spacer
import androidx.glance.layout.fillMaxSize
import androidx.glance.layout.padding
import androidx.glance.text.Text
import io.github.ronganam.dana.ui.components.isolate
import java.time.Duration

/**
 * Coming up: the next thing to be in time for, with the time left running by itself: an add-on's departures (the trains
 * home) while they matter, else the day's next. It goes on to the one after it by itself, also without a network.
 */
class NextWidget : DayGlance() {
    override val sample = DpSize(140.dp, 150.dp)

    @Composable
    override fun Draw(s: WidgetState) {
        val size = LocalSize.current
        val list = WidgetDay.next(s.payload, s.now)
        val n = list.firstOrNull()
        val low = size.height < 110.dp
        val accent = W.scheme().circuit.accent
        Card(onClick = screen(LocalContext.current, n?.open ?: "now"), padding = 14.dp) {
            if (n == null) Column(GlanceModifier.fillMaxSize(), verticalAlignment = Alignment.CenterVertically) { Muted("Nothing more today") }
            else {
                val soon = Duration.between(s.now, n.at).toHours() < 10
                val later = list.drop(1).take(if (size.width < 200.dp) 2 else 3).joinToString("   ") { it.at.format(HM) }
                if (low) Row(GlanceModifier.fillMaxSize(), verticalAlignment = Alignment.CenterVertically) {
                    Text(n.at.format(HM), style = style(W.ink, BIG, bold = true), maxLines = 1)
                    Gap(10.dp)
                    Column(GlanceModifier.defaultWeight()) {
                        Row { Text(isolate(n.title), style = style(W.ink, LINE - 1, bold = true), maxLines = 1); Gap(6.dp); if (soon && size.width >= 230.dp) Countdown(n.at, accent, LINE - 1) }
                        if (size.width < 230.dp) { if (soon) Countdown(n.at, accent, SMALL) }
                        else Text(isolate(n.note.ifBlank { later }), style = style(W.inkSoft, SMALL), maxLines = 1)
                    }
                } else Column(GlanceModifier.fillMaxSize()) {
                    Text(isolate(n.title.replaceFirstChar { it.uppercase() }), style = style(W.inkSoft, LINE, bold = true), maxLines = 1)
                    Text(n.at.format(HM), style = style(W.ink, 34, bold = true), maxLines = 1)
                    if (soon) Countdown(n.at, accent, LINE)
                    Spacer(GlanceModifier.defaultWeight())
                    if (n.note.isNotBlank()) Text(isolate(if (size.width < 200.dp) n.note.substringBefore(" · ") else n.note), style = style(W.ink, SMALL), maxLines = 1)
                    if (later.isNotEmpty()) Text("Then $later", style = style(W.inkSoft, SMALL), maxLines = 1, modifier = GlanceModifier.padding(top = 1.dp))
                }
            }
        }
    }
}
