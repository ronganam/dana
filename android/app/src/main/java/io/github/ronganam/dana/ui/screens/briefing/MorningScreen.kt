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
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.unit.dp
import io.github.ronganam.dana.data.models.CallSuggestion
import io.github.ronganam.dana.data.models.MorningBriefing
import io.github.ronganam.dana.data.money.MoneyFormat
import io.github.ronganam.dana.ui.components.HueInitials
import io.github.ronganam.dana.ui.components.MenuEntry
import io.github.ronganam.dana.ui.components.OverflowMenu
import io.github.ronganam.dana.ui.components.circuit.FoldRow
import io.github.ronganam.dana.ui.components.circuit.GroupedSection
import io.github.ronganam.dana.ui.components.circuit.GroupedSectionScope
import io.github.ronganam.dana.ui.components.circuit.MomentColumn
import io.github.ronganam.dana.ui.components.circuit.MomentHeader
import io.github.ronganam.dana.ui.components.circuit.MomentLayout
import io.github.ronganam.dana.ui.components.circuit.MomentRow
import io.github.ronganam.dana.ui.components.circuit.MomentScaffold
import io.github.ronganam.dana.ui.components.circuit.SectionHeader
import io.github.ronganam.dana.ui.screens.common.LoadingLine
import io.github.ronganam.dana.ui.screens.now.FilledAction
import io.github.ronganam.dana.ui.screens.now.TextAction
import io.github.ronganam.dana.ui.screens.now.TonalAction
import io.github.ronganam.dana.ui.theme.circuitColors
import io.github.ronganam.dana.ui.theme.tabular
import io.github.ronganam.dana.ui.viewmodels.MainViewModel
import java.time.LocalDate
import java.time.LocalDateTime

/** What the Morning page's rows do. Opening something closes the page first; finishing something stays on it. */
class MorningHandlers(
    val act: (MorningAct) -> Unit,
    val accept: (CallSuggestion) -> Unit,
    val dismiss: (CallSuggestion) -> Unit,
    val ask: () -> Unit,
    /** Take back what was finished on this page (a row's ref). */
    val undo: (String) -> Unit = {},
)

/**
 * Today's briefing as a full page over the shell (also the evening edition,
 * for tomorrow). Dana's headline is the title; her points are rows that open
 * or finish what they are about; then the day as a timeline, what else needs
 * you (a few, the rest on demand, the Inbox last), and what can wait, folded.
 * Nothing is said twice ([MorningPlanner]). Wide (≥ 700dp): the headline and
 * the day on the left, the rest on the right, each scrolling on its own. The
 * stored briefing shows at once, then its sections are read again.
 */
@Composable
fun MorningScreen(viewModel: MainViewModel, edition: String, onEdition: (String) -> Unit, onClose: () -> Unit) {
    val c = viewModel.reviewController
    val shell = viewModel.shellController
    val day by c.day.collectAsState()
    val loaded by c.dayLoaded.collectAsState()
    val failed by c.dayFailed.collectAsState()
    val making by c.making.collectAsState()
    val suggestions by c.suggestions.collectAsState()
    val handled by c.handled.collectAsState()
    LaunchedEffect(edition) { c.loadDay(edition) }
    val b = day?.takeIf { it.edition == edition }

    val handlers = remember(viewModel) {
        MorningHandlers(
            act = { a ->
                when (a) {
                    is MorningAct.Open -> { onClose(); viewModel.navigateTo(a.route) }
                    is MorningAct.Reminder -> { onClose(); shell.go(io.github.ronganam.dana.ui.viewmodels.Place.REMINDERS); shell.openReminder(a.id) }
                    is MorningAct.Person -> { onClose(); viewModel.openPerson(a.id) }
                    is MorningAct.DoneTask -> c.finishTask(a.id, a.title, viewModel.tasksController)
                    is MorningAct.DoneLoop -> c.finishLoop(a.id, a.title)
                }
            },
            accept = c::acceptSuggestion,
            dismiss = c::dismissSuggestion,
            ask = { onClose(); shell.openThread(); shell.askFocus++ },
            undo = c::undoFinished,
        )
    }

    MorningPage(b, suggestions, edition == "evening", loaded, failed, making, handlers, onEdition, onClose, { c.loadDay(edition) }, { c.loadDay("morning", generate = true) }, handled)
}

@Composable
fun MorningPage(
    b: MorningBriefing?, suggestions: List<CallSuggestion>, evening: Boolean, loaded: Boolean, failed: Boolean, making: Boolean,
    handlers: MorningHandlers, onEdition: (String) -> Unit, onClose: () -> Unit, onRetry: () -> Unit, onMake: () -> Unit,
    handled: Set<String> = emptySet(), at: LocalDateTime = LocalDateTime.now()
) {
    MomentScaffold(
        title = if (evening) "Tomorrow's briefing" else "Today's briefing",
        onClose = onClose,
        actions = {
            TonalAction("Ask Dana", handlers.ask)
            OverflowMenu(
                listOf(
                    if (evening) MenuEntry("This morning's briefing") { onEdition("morning") }
                    else MenuEntry("Tomorrow (the evening briefing)") { onEdition("evening") }
                ),
                label = "More for the briefing"
            )
        }
    ) { layout ->
        val today = at.toLocalDate()
        val hour = at.hour
        if (b == null) {
            if (!loaded && !failed) LoadingLine()
            else NoBriefing(layout, evening, failed, making, hour, today, onMake = onMake, onMorning = { onEdition("morning") }, onRetry = onRetry)
            return@MomentScaffold
        }
        val plan = remember(b, suggestions, handled, today) { MorningPlanner.plan(b, suggestions, today, handled) }
        val dayPlan = remember(b, evening, at.hour, at.minute) { MorningPlanner.day(b, if (evening) null else at.hour * 60 + at.minute) }
        if (layout.wide) Row(Modifier.fillMaxSize().padding(horizontal = layout.gutter), horizontalArrangement = Arrangement.spacedBy(32.dp)) {
            Column(Modifier.weight(0.47f).fillMaxHeight().verticalScroll(rememberScrollState()).padding(top = 8.dp, bottom = 32.dp)) {
                Header(b, evening, hour, today)
                Day(b, dayPlan, evening, handlers, Modifier.padding(top = 28.dp))
            }
            Column(Modifier.weight(0.53f).fillMaxHeight().verticalScroll(rememberScrollState()).padding(top = 8.dp, bottom = 32.dp), verticalArrangement = Arrangement.spacedBy(28.dp)) {
                Matters(plan, b, evening, layout.wide, handlers)
                Needs(plan, handlers)
                Also(plan, handlers)
            }
        } else MomentColumn(layout) {
            Header(b, evening, hour, today, Modifier.padding(top = 4.dp))
            Column(Modifier.padding(top = 28.dp), verticalArrangement = Arrangement.spacedBy(28.dp)) {
                Matters(plan, b, evening, layout.wide, handlers)
                Day(b, dayPlan, evening, handlers)
                Needs(plan, handlers)
                Also(plan, handlers)
            }
        }
    }
}

/** "Good morning · Wednesday 9 December", the headline, the weather with its own icon. */
@Composable
private fun Header(b: MorningBriefing, evening: Boolean, hour: Int, today: LocalDate, modifier: Modifier = Modifier) {
    val c = circuitColors
    Column(modifier.fillMaxWidth()) {
        MomentHeader(MorningWords.kicker(b, evening, hour, today), b.headline.ifBlank { MorningWords.title(b, evening, hour) })
        MorningWords.weatherLine(b.weather)?.let { w ->
            Row(Modifier.padding(top = 12.dp), verticalAlignment = Alignment.Top) {
                Icon(weatherIcon(b.weather?.condition.orEmpty()), contentDescription = null, tint = c.accent, modifier = Modifier.size(24.dp))
                Text(w, style = MaterialTheme.typography.bodyLarge, color = c.inkSoft, modifier = Modifier.padding(start = 10.dp))
            }
        }
    }
}

@Composable
private fun Matters(plan: MorningPlan, b: MorningBriefing, evening: Boolean, wide: Boolean, h: MorningHandlers) {
    if (plan.matters.isEmpty()) return
    var all by rememberSaveable { mutableStateOf(false) }
    // One column: the day starts on the first screen; the rest of the points are a tap away.
    val shown = if (all || wide || plan.matters.size <= MorningPlanner.POINTS_SHOWN + 1) plan.matters else plan.matters.take(MorningPlanner.POINTS_SHOWN)
    Column {
        SectionHeader(if (evening) "What matters tomorrow" else "What matters today")
        GroupedSection {
            shown.forEach { r -> item(key = r.key) { PlanRow(r, h, b.weather?.condition) } }
            if (shown.size < plan.matters.size) item(key = "more") { ShowMore(plan.matters.size - shown.size) { all = true } }
        }
    }
}

@Composable
private fun Day(b: MorningBriefing, plan: DayPlan, evening: Boolean, h: MorningHandlers, modifier: Modifier = Modifier) {
    Column(modifier) {
        SectionHeader(if (evening) "Tomorrow" else "Today")
        DayTimeline(
            plan,
            empty = if (!b.calendarOk) "Your calendar couldn't be read." else if (evening) "Nothing on the calendar tomorrow." else "Nothing on the calendar today.",
            onReminder = { h.act(MorningAct.Reminder(it)) }
        )
    }
}

@Composable
private fun ShowMore(count: Int, onClick: () -> Unit) {
    Box(Modifier.fillMaxWidth().padding(start = 46.dp, top = 4.dp, bottom = 4.dp)) { TextAction("Show $count more", circuitColors.accent, onClick) }
}

/** What else waits on you: the first few, the rest on demand, the Inbox last with what it is about. */
@Composable
private fun Needs(plan: MorningPlan, h: MorningHandlers) {
    if (plan.needs.isEmpty() && plan.inbox == null && plan.moreLoops == 0) return
    var all by rememberSaveable { mutableStateOf(false) }
    // One row over the cap isn't worth a button.
    val shown = if (all || plan.needs.size <= MorningPlanner.NEEDS_SHOWN + 1) plan.needs else plan.needs.take(MorningPlanner.NEEDS_SHOWN)
    Column {
        SectionHeader("Needs you")
        GroupedSection {
            shown.forEach { r -> item(key = r.key) { PlanRow(r, h) } }
            if (shown.size < plan.needs.size) item(key = "more") { ShowMore(plan.needs.size - shown.size) { all = true } }
            if (plan.moreLoops > 0) item(key = "loops") {
                MomentRow(MorningWords.count(plan.moreLoops, if (plan.needs.any { it.ref.startsWith("loops/") }) "more open loop" else "open loop"), icon = Icons.AutoMirrored.Outlined.Reply, supporting = "Waiting on you", onClick = { h.act(MorningAct.Open("loops")) })
            }
            plan.inbox?.let { r -> item(key = "inbox") { PlanRow(r, h) } }
        }
    }
}

/** What can wait: one line per kind, unfolding in place; a kind with a single row is that row. */
@Composable
private fun Also(plan: MorningPlan, h: MorningHandlers) {
    if (plan.also.isEmpty()) return
    var open by rememberSaveable { mutableStateOf(listOf<String>()) }
    Column {
        SectionHeader("Can wait")
        GroupedSection {
            plan.also.forEach { g ->
                if (g.rows.size == 1) item(key = g.key) { PlanRow(g.rows[0], h) }
                else fold(g, g.key in open, h) { open = if (g.key in open) open - g.key else open + g.key }
            }
        }
    }
}

private fun GroupedSectionScope.fold(g: AlsoGroup, open: Boolean, h: MorningHandlers, onToggle: () -> Unit) {
    item(key = g.key) { FoldRow(g.title, g.supporting, kindIcon(g.kind), open, onToggle = onToggle) }
    if (open) g.rows.forEach { r -> item(key = g.key + r.key) { Box(Modifier.padding(start = 16.dp)) { PlanRow(r, h) } } }
}

/** One row: its icon (a person's initials), its words, and "Done", a suggestion's "Add", an amount or a chevron. */
@Composable
private fun PlanRow(r: MorningRow, h: MorningHandlers, condition: String? = null) {
    val c = circuitColors
    val tap = r.open.takeIf { !r.handled }?.let { a -> { h.act(a) } }
    val done = r.done.takeIf { !r.handled }
    val suggestion = r.suggestion
    MomentRow(
        r.title,
        supporting = if (r.here) "Done" else if (r.handled) "Dealt with" else r.supporting,
        icon = if (r.handled) Icons.Outlined.Check else if (r.kind == MorningKind.WEATHER) weatherIcon(condition.orEmpty()) else kindIcon(r.kind),
        iconTint = if (r.warm) c.warm else c.inkSoft,
        supportingColor = if (r.warm) c.warm else c.inkSoft,
        lead = if (r.kind == MorningKind.PERSON && !r.key.startsWith("p")) ({ HueInitials(r.title, size = 28.dp) }) else null,
        dim = r.handled,
        trailing = when {
            r.here -> ({ TextAction("Undo", c.accent) { h.undo(r.ref) } })
            done != null -> ({ TonalAction("Done") { h.act(done) } })
            suggestion != null -> ({
                Row(verticalAlignment = Alignment.CenterVertically) {
                    TonalAction("Add") { h.accept(suggestion) }
                    OverflowMenu(listOf(MenuEntry("Dismiss") { h.dismiss(suggestion) }))
                }
            })
            r.amount != null -> ({
                Text(
                    (if (r.estimated) "≈ " else "") + MoneyFormat.amount(r.amount, cents = false),
                    style = MaterialTheme.typography.titleMedium.tabular(), color = c.ink, maxLines = 1, modifier = Modifier.padding(end = 8.dp)
                )
            })
            else -> null
        },
        onClick = tap
    )
}

private fun kindIcon(k: MorningKind): ImageVector = when (k) {
    MorningKind.EVENT -> Icons.Outlined.Event
    MorningKind.WEATHER -> Icons.Outlined.WbSunny
    MorningKind.REMINDER -> Icons.Outlined.NotificationsNone
    MorningKind.LATE -> Icons.Outlined.NotificationsActive
    MorningKind.REPLY -> Icons.AutoMirrored.Outlined.Reply
    MorningKind.WAITING -> Icons.Outlined.HourglassEmpty
    MorningKind.INBOX -> Icons.Outlined.Inbox
    MorningKind.SUGGESTION -> Icons.Outlined.Lightbulb
    MorningKind.BIRTHDAY -> Icons.Outlined.Cake
    MorningKind.PERSON -> Icons.Outlined.PersonOutline
    MorningKind.BILL -> Icons.Outlined.ReceiptLong
    MorningKind.MONEY -> Icons.Outlined.Payments
    MorningKind.UNUSUAL -> Icons.Outlined.WarningAmber
    MorningKind.WATCH, MorningKind.WATCH_OK -> Icons.Outlined.Visibility
    MorningKind.JOB -> Icons.Outlined.WorkOutline
    MorningKind.CALL -> Icons.Outlined.Call
    MorningKind.TRAIN -> Icons.Outlined.Train
    MorningKind.ADDON -> Icons.Outlined.Extension
    MorningKind.DANA -> Icons.Outlined.AutoAwesome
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

/** No briefing (yet): the greeting and date, one sentence, and "Make today's briefing" (the evening edition can't be made on demand). */
@Composable
private fun NoBriefing(
    layout: MomentLayout, evening: Boolean, failed: Boolean, making: Boolean, hour: Int, today: LocalDate,
    onMake: () -> Unit, onMorning: () -> Unit, onRetry: () -> Unit
) {
    val c = circuitColors
    MomentColumn(layout) {
        Column(Modifier.padding(top = 8.dp)) {
            MomentHeader(MorningWords.kicker(null, evening, hour, today), 
                when {
                    failed -> "Couldn't reach Dana for the briefing."
                    evening -> "No evening briefing yet. Dana writes one each evening once its time is set in Settings on the web."
                    else -> "Dana hasn't put today's briefing together yet."
                }
            )
            Box(Modifier.padding(top = 28.dp)) {
                when {
                    making -> Row(verticalAlignment = Alignment.CenterVertically) {
                        CircularProgressIndicator(Modifier.size(20.dp), strokeWidth = 2.dp)
                        Text("Putting your day together…", style = MaterialTheme.typography.bodyLarge, color = c.inkSoft, modifier = Modifier.padding(start = 12.dp))
                    }
                    failed -> FilledAction("Try again", onRetry)
                    evening -> TonalAction("This morning's briefing", onMorning)
                    else -> FilledAction("Make today's briefing", onMake)
                }
            }
        }
    }
}

