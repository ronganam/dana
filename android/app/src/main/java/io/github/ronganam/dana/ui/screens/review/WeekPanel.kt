package io.github.ronganam.dana.ui.screens.review

import androidx.compose.animation.core.animateDpAsState
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.selection.selectable
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.outlined.Payments
import androidx.compose.material.icons.outlined.TaskAlt
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.*
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.draw.drawWithContent
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.semantics.clearAndSetSemantics
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.selected
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.text.style.TextDirection
import androidx.compose.ui.unit.dp
import io.github.ronganam.dana.data.models.ReviewDay
import io.github.ronganam.dana.data.models.ReviewMoney
import io.github.ronganam.dana.data.models.WeeklyReview
import io.github.ronganam.dana.data.money.MoneyFormat
import io.github.ronganam.dana.ui.components.circuit.FoldRow
import io.github.ronganam.dana.ui.components.circuit.GroupedSection
import io.github.ronganam.dana.ui.components.circuit.SectionHeader
import io.github.ronganam.dana.ui.components.isolate
import io.github.ronganam.dana.ui.theme.circuitColors
import io.github.ronganam.dana.ui.theme.tabular

/** The week itself: what was finished, what it cost against a usual week, and how full the coming days are. */
@Composable
internal fun WeekPanel(r: WeeklyReview, modifier: Modifier = Modifier) {
    val stats = r.stats?.takeIf { it.done > 0 || it.created > 0 || it.open > 0 }
    val money = r.money?.takeIf { it.spent > 0 }
    val days = r.nextWeek?.days.orEmpty()
    Column(modifier.fillMaxWidth(), verticalArrangement = Arrangement.spacedBy(28.dp)) {
        if (stats != null || money != null) Column {
            SectionHeader("Your week")
            GroupedSection {
                if (stats != null) {
                    item(key = "done") { Finished(r) }
                }
                if (money != null) item(key = "money") { Spending(money) }
            }
        }
        if (days.isNotEmpty()) Column {
            SectionHeader("Next week", meta = ReviewWords.events(r.nextWeek?.events ?: 0))
            NextWeek(days)
        }
    }
}

@Composable
private fun Finished(r: WeeklyReview) {
    val s = r.stats ?: return
    val c = circuitColors
    var open by rememberSaveable(r.id) { mutableStateOf(false) }
    Column {
        FoldRow(
            if (s.done == 0) "Nothing finished" else if (s.done == 1) "1 thing finished" else "${s.done} things finished",
            ReviewWords.countsLine(s), Icons.Outlined.TaskAlt, open
        ) { open = !open }
        if (open) Column(Modifier.padding(start = 58.dp, end = 16.dp, bottom = 16.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
            s.doneTitles.forEach {
                Text(it, style = MaterialTheme.typography.bodyMedium.copy(textDirection = TextDirection.Content, textAlign = TextAlign.Left), color = c.ink, modifier = Modifier.fillMaxWidth())
            }
            val more = s.done - s.doneTitles.size
            Text(
                listOfNotNull("and $more more".takeIf { more > 0 && s.doneTitles.isNotEmpty() }, ReviewWords.countsLine(s).takeIf { it.isNotBlank() }).joinToString(" · "),
                style = MaterialTheme.typography.bodyMedium, color = c.inkSoft
            )
        }
    }
}

/** What was spent, a bar with a usual week marked on it, and where most of it went. */
@Composable
private fun Spending(m: ReviewMoney) {
    val c = circuitColors
    val amount = { v: Long -> MoneyFormat.amount(v, cents = false) }
    Row(Modifier.fillMaxWidth().padding(16.dp)) {
        Box(Modifier.width(28.dp), contentAlignment = Alignment.TopCenter) { Icon(Icons.Outlined.Payments, contentDescription = null, tint = c.inkSoft, modifier = Modifier.size(24.dp)) }
        Column(Modifier.padding(start = 14.dp).weight(1f)) {
            Text("${amount(m.spent)} spent", style = MaterialTheme.typography.titleMedium.tabular(), color = c.ink)
            ReviewWords.spendLine(m, amount)?.let { Text(it, style = MaterialTheme.typography.bodyMedium, color = c.inkSoft, modifier = Modifier.padding(top = 2.dp)) }
            if (m.usual > 0) {
                val top = maxOf(m.spent, m.usual).toFloat()
                val ink = c.ink
                Box(
                    Modifier.padding(top = 12.dp).fillMaxWidth().height(16.dp).drawWithContent {
                        drawContent()
                        val x = (size.width * (m.usual / top)).coerceAtMost(size.width - 2.dp.toPx())
                        drawLine(ink, Offset(x, 0f), Offset(x, size.height), 2.dp.toPx())
                    }, contentAlignment = Alignment.CenterStart
                ) {
                    Box(Modifier.fillMaxWidth().height(8.dp).clip(RoundedCornerShape(4.dp)).background(MaterialTheme.colorScheme.outlineVariant))
                    Box(Modifier.fillMaxWidth((m.spent / top).coerceIn(0.01f, 1f)).height(8.dp).clip(RoundedCornerShape(4.dp)).background(c.accent))
                }
            }
            if (m.top.isNotEmpty()) Text(
                m.top.take(3).joinToString(" · ") { "${isolate(it.label)} ${amount(it.total)}" },
                style = MaterialTheme.typography.bodyMedium.tabular(), color = c.inkSoft, modifier = Modifier.padding(top = 8.dp)
            )
        }
    }
}

/** The coming days as bars (how many events each holds); the picked one lists them. The busiest starts picked. */
@Composable
private fun NextWeek(days: List<ReviewDay>) {
    val c = circuitColors
    val max = days.maxOf { it.count }.coerceAtLeast(1)
    var picked by rememberSaveable { mutableStateOf(days.maxBy { it.count }.date) }
    val day = days.firstOrNull { it.date == picked } ?: days[0]
    Column(Modifier.fillMaxWidth().clip(RoundedCornerShape(24.dp)).background(MaterialTheme.colorScheme.surfaceContainerLow).padding(16.dp)) {
        Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(6.dp), verticalAlignment = Alignment.Bottom) {
            days.forEach { d ->
                val on = d.date == day.date
                val height by animateDpAsState(4.dp + 52.dp * (d.count / max.toFloat()), label = "day")
                Column(
                    Modifier.weight(1f).clip(RoundedCornerShape(12.dp)).selectable(on, role = Role.Tab) { picked = d.date }
                        .clearAndSetSemantics { contentDescription = "${ReviewWords.weekday(d)}, ${ReviewWords.events(d.count)}"; selected = on }
                        .padding(vertical = 4.dp),
                    horizontalAlignment = Alignment.CenterHorizontally
                ) {
                    Text(d.count.toString(), style = MaterialTheme.typography.labelLarge.tabular(), color = if (on) c.ink else c.inkSoft)
                    Box(Modifier.padding(top = 4.dp).fillMaxWidth().height(height).clip(RoundedCornerShape(if (d.count == 0) 2.dp else 8.dp)).background(if (on) c.accent else c.accentTonal))
                    Text(d.weekday.take(3), style = MaterialTheme.typography.labelLarge, color = if (on) c.ink else c.inkSoft, maxLines = 1, modifier = Modifier.padding(top = 6.dp))
                }
            }
        }
        Text(ReviewWords.weekday(day) + if (day.count == max && days.count { it.count == max } == 1) " · the busiest" else "", style = MaterialTheme.typography.titleMedium, color = c.ink, modifier = Modifier.padding(top = 16.dp))
        if (day.titles.isEmpty()) Text("Nothing planned", style = MaterialTheme.typography.bodyMedium, color = c.inkSoft, modifier = Modifier.padding(top = 4.dp))
        day.titles.forEach {
            Text(it, style = MaterialTheme.typography.bodyMedium.copy(textDirection = TextDirection.Content, textAlign = TextAlign.Left), color = c.inkSoft, modifier = Modifier.fillMaxWidth().padding(top = 4.dp))
        }
        val more = day.count - day.titles.size
        if (more > 0 && day.titles.isNotEmpty()) Text("and $more more", style = MaterialTheme.typography.bodyMedium, color = c.inkSoft, modifier = Modifier.padding(top = 4.dp))
    }
}
