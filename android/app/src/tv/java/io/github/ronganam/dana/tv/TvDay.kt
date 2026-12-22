package io.github.ronganam.dana.tv

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.text.style.TextDirection
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import io.github.ronganam.dana.data.models.NowPayload
import io.github.ronganam.dana.ui.screens.day.DayModel
import io.github.ronganam.dana.ui.theme.circuitColors
import java.time.LocalTime

/**
 * The day as the TV's home says it (server docs/day.md): titles only, as anyone in the room can read
 * them; what asks is a count, answered on the phone. [tomorrow]: its first thing, "" for none.
 */
data class TvDay(val asks: Int, val now: List<DayModel.Glance>, val ahead: List<DayModel.Glance>, val more: Int, val tomorrow: String) {
    companion object {
        /** Rows that fit beside the tiles without scrolling. */
        private const val ROWS = 5
        private const val UNTIMED = 2

        fun of(p: NowPayload, time: LocalTime): TvDay {
            val line = DayModel.line(p, time)
            val now = DayModel.happening(line).take(2)
            val timed = DayModel.ahead(line)
            // What has no set time comes first, as everywhere, but never crowds out what has one.
            val shown = (DayModel.ahead(line, anytime = true).dropLast(timed.size).take(UNTIMED) + timed).take(ROWS - now.size)
            return TvDay(
                asks = DayModel.cards(line, p.held, p.items, emptyList()).asks,
                now = now, ahead = shown, more = line.anytime.size + timed.size - shown.size,
                tomorrow = line.tomorrow?.let { DayModel.tomorrowSummary(it.first, it.count) }.orEmpty()
            )
        }
    }
}

/** The home screen's side column: Now, what is ahead, Tomorrow. Nothing here takes focus. */
@Composable
fun TvDayColumn(day: TvDay, modifier: Modifier = Modifier) {
    val c = circuitColors
    Column(modifier) {
        TvSection("Today")
        Column(verticalArrangement = Arrangement.spacedBy(10.dp)) {
            if (day.asks > 0) Entry(if (day.asks == 1) "1 thing needs you" else "${day.asks} things need you", "On your phone", c.warm)
            day.now.forEach { Entry(it.title, "Now", c.accent) }
            day.ahead.forEach { Entry(it.title, it.moment ?: it.at) }
            if (day.more > 0) Text("+${day.more} later today", style = TvType.small, color = c.inkSoft)
            if (day.asks == 0 && day.now.isEmpty() && day.ahead.isEmpty()) Text("Nothing more today.", style = TvType.body, color = c.inkSoft)
        }
        if (day.tomorrow.isNotEmpty()) {
            Spacer(Modifier.height(14.dp))
            TvSection("Tomorrow")
            Text(day.tomorrow, style = TvType.small.copy(textDirection = TextDirection.Content, textAlign = TextAlign.Left), color = c.inkSoft,
                maxLines = 2, overflow = TextOverflow.Ellipsis, modifier = Modifier.fillMaxWidth())
        }
    }
}

@Composable
private fun Entry(title: String, end: String, endColor: Color = circuitColors.inkSoft) {
    Column(Modifier.fillMaxWidth().padding(end = 4.dp)) {
        Text(title, style = TvType.name.copy(textDirection = TextDirection.Content, textAlign = TextAlign.Left), color = circuitColors.ink,
            maxLines = 1, overflow = TextOverflow.Ellipsis, modifier = Modifier.fillMaxWidth())
        if (end.isNotEmpty()) Text(end, style = TvType.small, color = endColor, maxLines = 1, overflow = TextOverflow.Ellipsis)
    }
}
