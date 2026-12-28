package io.github.ronganam.dana.ui.screens.briefing

import androidx.compose.foundation.layout.*
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.outlined.Reply
import androidx.compose.material.icons.outlined.*
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.unit.dp
import io.github.ronganam.dana.data.models.MorningBriefing
import io.github.ronganam.dana.ui.components.circuit.GroupedSection
import io.github.ronganam.dana.ui.components.circuit.MomentColumn
import io.github.ronganam.dana.ui.components.circuit.MomentHeader
import io.github.ronganam.dana.ui.components.circuit.MomentLayout
import io.github.ronganam.dana.ui.components.circuit.MomentRow
import io.github.ronganam.dana.ui.components.circuit.MomentScaffold
import io.github.ronganam.dana.ui.components.circuit.SectionHeader
import io.github.ronganam.dana.ui.screens.common.LoadingLine
import io.github.ronganam.dana.ui.screens.now.FilledAction
import io.github.ronganam.dana.ui.screens.now.TonalAction
import io.github.ronganam.dana.ui.theme.circuitColors
import io.github.ronganam.dana.ui.screens.ideas.kindIcon
import androidx.compose.material.icons.outlined.Info
import io.github.ronganam.dana.ui.viewmodels.MainViewModel
import java.time.LocalDate
import java.time.LocalDateTime

/** What the Morning page's rows do. Opening something closes the page first. */
class MorningHandlers(val act: (MorningAct) -> Unit, val ask: () -> Unit)

/**
 * Today's briefing as a full page over the shell: Dana's headline, up to three facts that open what they are about,
 * what she suggests (each opens on the ideas' page), then the day as a timeline. Wide (≥ 700dp): the day on the right.
 * The stored briefing shows at once, then its day is read again.
 */
@Composable
fun MorningScreen(viewModel: MainViewModel, onClose: () -> Unit) {
    val c = viewModel.briefingController
    val shell = viewModel.shellController
    val day by c.day.collectAsState()
    val loaded by c.loaded.collectAsState()
    val failed by c.failed.collectAsState()
    val making by c.making.collectAsState()
    LaunchedEffect(Unit) { c.load() }
    val handlers = remember(viewModel) {
        MorningHandlers(
            act = { a ->
                onClose()
                when (a) {
                    is MorningAct.Open -> viewModel.navigateTo(a.route)
                    is MorningAct.Reminder -> shell.openReminder(a.id)
                    is MorningAct.Person -> viewModel.openPerson(a.id)
                }
            },
            ask = { onClose(); shell.openThread(); shell.askFocus++ }
        )
    }
    MorningPage(day, loaded, failed, making, handlers, onClose, { c.load() }, { c.load(generate = true) })
}

@Composable
fun MorningPage(
    b: MorningBriefing?, loaded: Boolean, failed: Boolean, making: Boolean, handlers: MorningHandlers,
    onClose: () -> Unit, onRetry: () -> Unit, onMake: () -> Unit, at: LocalDateTime = LocalDateTime.now()
) {
    MomentScaffold(title = "Today's briefing", onClose = onClose, actions = { TonalAction("Ask Dana", handlers.ask) }) { layout ->
        val today = at.toLocalDate()
        if (b == null) {
            if (!loaded && !failed) LoadingLine()
            else NoBriefing(layout, failed, making, at.hour, today, onMake = onMake, onRetry = onRetry)
        } else {
            val facts = remember(b) { MorningPlanner.facts(b) }
            val dayPlan = remember(b, at.hour, at.minute) { MorningPlanner.day(b, at.hour * 60 + at.minute) }
            if (layout.wide) Row(Modifier.fillMaxSize().padding(horizontal = layout.gutter), horizontalArrangement = Arrangement.spacedBy(32.dp)) {
                Column(Modifier.weight(0.53f).fillMaxHeight().verticalScroll(rememberScrollState()).padding(top = 8.dp, bottom = 32.dp), verticalArrangement = Arrangement.spacedBy(28.dp)) {
                    Header(b, at.hour, today)
                    Facts(facts, b, handlers)
                    Ideas(b, handlers)
                }
                Column(Modifier.weight(0.47f).fillMaxHeight().verticalScroll(rememberScrollState()).padding(top = 8.dp, bottom = 32.dp)) { Day(b, dayPlan, handlers) }
            } else MomentColumn(layout) {
                Column(Modifier.padding(top = 4.dp), verticalArrangement = Arrangement.spacedBy(28.dp)) {
                    Header(b, at.hour, today)
                    Facts(facts, b, handlers)
                    Ideas(b, handlers)
                    Day(b, dayPlan, handlers)
                }
            }
        }
    }
}

/** "Good morning · Wednesday 9 December", the headline, the weather with its own icon. */
@Composable
private fun Header(b: MorningBriefing, hour: Int, today: LocalDate, modifier: Modifier = Modifier) {
    val c = circuitColors
    Column(modifier.fillMaxWidth()) {
        MomentHeader(MorningWords.kicker(hour, today), b.headline.ifBlank { "Your day" })
        MorningWords.weatherLine(b.weather)?.let { w ->
            Row(Modifier.padding(top = 12.dp), verticalAlignment = Alignment.Top) {
                Icon(weatherIcon(b.weather?.condition.orEmpty()), contentDescription = null, tint = c.accent, modifier = Modifier.size(24.dp))
                Text(w, style = MaterialTheme.typography.bodyLarge, color = c.inkSoft, modifier = Modifier.padding(start = 10.dp))
            }
        }
    }
}

/** What to know about the day, a few lines; each opens what it is about. */
@Composable
private fun Facts(facts: List<MorningFact>, b: MorningBriefing, h: MorningHandlers) {
    if (facts.isNotEmpty()) GroupedSection {
        facts.forEachIndexed { i, f ->
            item(key = i) { MomentRow(f.text, icon = if (f.section == "weather") weatherIcon(b.weather?.condition.orEmpty()) else sectionIcon(f.section), onClick = f.open?.let { a -> { h.act(a) } }) }
        }
    }
}

/** What Dana suggests after the morning's look: what and why, opened on the ideas' page where it can be done. */
@Composable
private fun Ideas(b: MorningBriefing, h: MorningHandlers) {
    if (b.ideas.isNotEmpty()) Column {
        SectionHeader("Dana suggests")
        GroupedSection {
            b.ideas.forEach { i ->
                item(key = i.id) {
                    MomentRow(i.title, supporting = i.why, supportingLines = 3, icon = kindIcon(i.kind), iconTint = circuitColors.accent, onClick = { h.act(MorningAct.Open("ideas/${i.id}")) })
                }
            }
        }
    }
}

@Composable
private fun Day(b: MorningBriefing, plan: DayPlan, h: MorningHandlers) {
    Column {
        SectionHeader("Today")
        DayTimeline(
            plan, empty = if (!b.calendarOk) "Your calendar couldn't be read." else "Nothing on the calendar today.",
            onReminder = { h.act(MorningAct.Reminder(it)) }
        )
    }
}

private fun sectionIcon(section: String): ImageVector = when (section) {
    "events" -> Icons.Outlined.Event
    "tasks" -> Icons.Outlined.NotificationsNone
    "loops" -> Icons.AutoMirrored.Outlined.Reply
    "inbox" -> Icons.Outlined.Inbox
    "people" -> Icons.Outlined.PersonOutline
    "money" -> Icons.Outlined.Payments
    "watches" -> Icons.Outlined.Visibility
    "jobs" -> Icons.Outlined.WorkOutline
    "calls" -> Icons.Outlined.Call
    else -> if (Regex("train|rail|commute").containsMatchIn(section)) Icons.Outlined.Train else Icons.Outlined.Info
}

/** The real sky for a condition in the server's words ("partly cloudy", "clear-night", "rainy"). */
internal fun weatherIcon(condition: String): ImageVector = condition.lowercase().let { w ->
    when {
        "thunder" in w || "lightning" in w || "storm" in w -> Icons.Outlined.Thunderstorm
        "snow" in w || "hail" in w || "sleet" in w -> Icons.Outlined.AcUnit
        "rain" in w || "pour" in w || "shower" in w || "drizzle" in w -> Icons.Outlined.WaterDrop
        "fog" in w || "mist" in w || "haze" in w || "dust" in w -> Icons.Outlined.Dehaze
        "wind" in w -> Icons.Outlined.Air
        "partly" in w -> Icons.Outlined.WbCloudy
        "cloud" in w || "overcast" in w -> Icons.Outlined.Cloud
        "night" in w -> Icons.Outlined.NightsStay
        else -> Icons.Outlined.WbSunny
    }
}

/** No briefing (yet): the greeting and date, one sentence, and "Make today's briefing". */
@Composable
private fun NoBriefing(layout: MomentLayout, failed: Boolean, making: Boolean, hour: Int, today: LocalDate, onMake: () -> Unit, onRetry: () -> Unit) {
    val c = circuitColors
    MomentColumn(layout) {
        Column(Modifier.padding(top = 8.dp)) {
            MomentHeader(MorningWords.kicker(hour, today), if (failed) "Couldn't reach Dana for the briefing." else "Dana hasn't put today's briefing together yet.")
            Box(Modifier.padding(top = 28.dp)) {
                when {
                    making -> Row(verticalAlignment = Alignment.CenterVertically) {
                        CircularProgressIndicator(Modifier.size(20.dp), strokeWidth = 2.dp)
                        Text("Putting your day together…", style = MaterialTheme.typography.bodyLarge, color = c.inkSoft, modifier = Modifier.padding(start = 12.dp))
                    }
                    failed -> FilledAction("Try again", onClick = onRetry)
                    else -> FilledAction("Make today's briefing", onClick = onMake)
                }
            }
        }
    }
}
