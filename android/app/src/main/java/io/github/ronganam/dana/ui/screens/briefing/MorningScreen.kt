package io.github.ronganam.dana.ui.screens.briefing

import androidx.compose.foundation.layout.*
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.outlined.Autorenew
import androidx.compose.material.icons.outlined.Inbox
import androidx.compose.material.icons.outlined.Lightbulb
import androidx.compose.material.icons.outlined.Payments
import androidx.compose.material.icons.outlined.WbSunny
import androidx.compose.material.icons.outlined.WarningAmber
import androidx.compose.material.icons.outlined.NotificationsNone
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.text.style.TextDirection
import androidx.compose.ui.unit.dp
import io.github.ronganam.dana.data.models.CallSuggestion
import io.github.ronganam.dana.data.models.MorningBriefing
import io.github.ronganam.dana.data.money.MoneyFormat
import io.github.ronganam.dana.ui.components.HueInitials
import io.github.ronganam.dana.ui.components.MenuEntry
import io.github.ronganam.dana.ui.components.OverflowMenu
import io.github.ronganam.dana.ui.components.circuit.GroupedSection
import io.github.ronganam.dana.ui.components.circuit.MomentColumn
import io.github.ronganam.dana.ui.components.circuit.MomentHeading
import io.github.ronganam.dana.ui.components.circuit.MomentLayout
import io.github.ronganam.dana.ui.components.circuit.MomentLead
import io.github.ronganam.dana.ui.components.circuit.MomentScaffold
import io.github.ronganam.dana.ui.components.circuit.SectionHeader
import io.github.ronganam.dana.ui.screens.common.LoadingLine
import io.github.ronganam.dana.ui.screens.now.FilledAction
import io.github.ronganam.dana.ui.screens.now.IconCircle
import io.github.ronganam.dana.ui.screens.now.NowRowLayout
import io.github.ronganam.dana.ui.screens.now.TonalAction
import io.github.ronganam.dana.ui.screens.review.PointLine
import io.github.ronganam.dana.ui.theme.circuitColors
import io.github.ronganam.dana.ui.theme.hues
import io.github.ronganam.dana.ui.theme.tabular
import io.github.ronganam.dana.ui.viewmodels.MainViewModel
import java.time.LocalDate
import java.time.LocalTime

/** What the Morning page's rows open (each closes the page first). */
class MorningHandlers(
    val inbox: () -> Unit,
    val loops: () -> Unit,
    val reminder: (String) -> Unit,
    val person: (String) -> Unit,
    val accept: (CallSuggestion) -> Unit,
    val dismiss: (CallSuggestion) -> Unit,
    val ask: () -> Unit,
)

/**
 * Today's briefing as a full page over the shell (also the evening edition,
 * titled for tomorrow): the greeting and the date big, the weather as one
 * quiet line, Dana's headline as the lead sentence and its points; then the
 * day as a timeline, what needs you (the Inbox, late reminders, open loops,
 * suggestions to accept), people and money, and any add-on's section as its
 * lines. Wide (≥ 700dp): the lead on the left, the day on the right. No
 * briefing yet: "Make today's briefing" (`?generate=1`).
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
    LaunchedEffect(edition) { c.loadDay(edition) }
    val evening = edition == "evening"
    val b = day?.takeIf { it.edition == edition }

    val leave: (() -> Unit) -> () -> Unit = { f -> { onClose(); f() } }
    val handlers = remember(viewModel) {
        MorningHandlers(
            inbox = leave { viewModel.navigateTo("inbox") },
            loops = leave { viewModel.navigateTo("loops") },
            reminder = { id -> onClose(); shell.go(io.github.ronganam.dana.ui.viewmodels.Place.REMINDERS); shell.openReminder(id) },
            person = { id -> onClose(); viewModel.openPerson(id) },
            accept = c::acceptSuggestion,
            dismiss = c::dismissSuggestion,
            ask = { onClose(); shell.openThread(); shell.askFocus++ },
        )
    }

    MomentScaffold(
        title = if (evening) "Tomorrow's briefing" else "Today's briefing",
        onClose = onClose,
        actions = {
            OverflowMenu(
                listOf(
                    if (evening) MenuEntry("This morning's briefing") { onEdition("morning") }
                    else MenuEntry("Tomorrow (the evening briefing)") { onEdition("evening") }
                ),
                label = "More for the briefing"
            )
        }
    ) { layout ->
        val now = LocalTime.now()
        val today = LocalDate.now()
        when {
            b == null && !loaded && !failed -> LoadingLine()
            b == null -> NoBriefing(layout, evening, failed, making, now.hour, today, onMake = { c.loadDay("morning", generate = true) }, onMorning = { onEdition("morning") }, onRetry = { c.loadDay(edition) })
            layout.wide -> Row(Modifier.fillMaxSize().padding(horizontal = layout.gutter), horizontalArrangement = Arrangement.spacedBy(40.dp)) {
                Column(Modifier.weight(0.44f).widthIn(max = 520.dp).fillMaxHeight().verticalScroll(rememberScrollState()).padding(bottom = 32.dp)) {
                    Lead(b, evening, now.hour, today, handlers)
                }
                Column(Modifier.weight(0.56f).fillMaxHeight().verticalScroll(rememberScrollState()).padding(top = 8.dp, bottom = 32.dp)) {
                    DaySections(b, suggestions, evening, now, today, handlers, first = true)
                }
            }
            else -> MomentColumn(layout) {
                Lead(b, evening, now.hour, today, handlers)
                DaySections(b, suggestions, evening, now, today, handlers, first = false)
            }
        }
    }
}

/** The greeting, the date, the weather line, the headline and its points, and the one filled action. */
@Composable
private fun Lead(b: MorningBriefing, evening: Boolean, hour: Int, today: LocalDate, h: MorningHandlers) {
    val c = circuitColors
    Column(Modifier.fillMaxWidth().padding(top = 8.dp)) {
        MomentHeading(MorningWords.title(b, evening, hour), MorningWords.dateLine(b, today, evening))
        MorningWords.weatherLine(b.weather)?.let { w ->
            Row(Modifier.padding(top = 14.dp), verticalAlignment = Alignment.CenterVertically) {
                Icon(Icons.Outlined.WbSunny, contentDescription = null, tint = c.inkSoft, modifier = Modifier.size(18.dp))
                Text(w, style = MaterialTheme.typography.bodyLarge, color = c.inkSoft, modifier = Modifier.padding(start = 8.dp))
            }
        }
        if (b.headline.isNotBlank()) Text(
            b.headline, style = MomentLead, color = c.ink,
            modifier = Modifier.fillMaxWidth().padding(top = 28.dp)
        )
        val points = b.points.filter { it.isNotBlank() && it.trim() != b.headline.trim() }
        if (points.isNotEmpty()) Column(Modifier.padding(top = 20.dp), verticalArrangement = Arrangement.spacedBy(12.dp)) {
            points.forEach { PointLine(it) }
        }
        Box(Modifier.padding(top = 28.dp)) { FilledAction(if (evening) "Ask Dana about tomorrow" else "Ask Dana about today", h.ask) }
    }
}

private val GAP = 32.dp

/** The day itself: the timeline, what needs you, suggestions, people, money, and add-ons' sections. */
@Composable
private fun DaySections(
    b: MorningBriefing, suggestions: List<CallSuggestion>, evening: Boolean, now: LocalTime, today: LocalDate,
    h: MorningHandlers, first: Boolean
) {
    val c = circuitColors
    var top = if (first) 0.dp else GAP
    fun nextTop(): Dp { val t = top; top = GAP; return t }

    // The day as a timeline (events and timed reminders).
    val lines = remember(b) { MorningWords.dayLines(b) }
    val next = if (evening) null else MorningWords.nextIndex(lines, now.hour * 60 + now.minute)
    Column(Modifier.fillMaxWidth().padding(top = nextTop())) {
        SectionHeader(if (evening) "Tomorrow" else "Your day", meta = lines.size.takeIf { it > 0 }?.let { MorningWords.count(it, "thing") })
        GroupedSection {
            if (lines.isEmpty()) item(key = "none") {
                Sentence(if (!b.calendarOk) "Your calendar couldn't be read." else if (evening) "Nothing on the calendar tomorrow." else "Nothing on the calendar today.")
            }
            lines.forEachIndexed { i, l ->
                item(key = "l$i") {
                    NowRowLayout(
                        title = l.title,
                        supporting = l.supporting,
                        leadWidth = 64.dp,
                        leading = {
                            Text(
                                l.time,
                                style = (if (l.allDay) MaterialTheme.typography.bodyMedium else MaterialTheme.typography.titleMedium).tabular(),
                                color = when { i == next -> c.accent; l.allDay -> c.inkSoft; else -> c.ink },
                                maxLines = 1
                            )
                        }
                    )
                }
            }
        }
    }

    // Needs you: the Inbox, reminders due or late, open loops.
    val late = b.due.filter { it.overdue }
    val dueToday = b.due.filter { !it.overdue }
    val needs = b.inboxNeedsYou > 0 || b.due.isNotEmpty() || b.loops.isNotEmpty() || b.loopsOnMe > 0
    if (needs) Column(Modifier.fillMaxWidth().padding(top = nextTop())) {
        val count = b.inboxNeedsYou.coerceAtLeast(0) + b.due.size + b.loopsOnMe
        SectionHeader("Needs you", meta = count.takeIf { it > 0 }?.toString(), metaColor = c.warm)
        GroupedSection {
            if (b.inboxNeedsYou > 0) item(key = "inbox") {
                NowRowLayout(
                    title = if (b.inboxNeedsYou == 1) "1 notification needs you" else "${b.inboxNeedsYou} notifications need you",
                    supporting = MorningWords.inboxLine(b).takeIf { b.inboxActive > b.inboxNeedsYou } ?: "In your Inbox",
                    leading = { IconCircle(Icons.Outlined.Inbox, c.warm) },
                    trailing = { TonalAction("Open Inbox", h.inbox) },
                    onClick = h.inbox
                )
            }
            (dueToday.take(3) + late.take(3)).forEach { t ->
                item(key = "t_" + t.id + t.title) {
                    NowRowLayout(
                        title = t.title,
                        supporting = MorningWords.dueLine(t, today),
                        supportingColor = if (t.overdue) c.warm else c.inkSoft,
                        leading = { IconCircle(if (t.overdue) Icons.Outlined.WarningAmber else Icons.Outlined.NotificationsNone, if (t.overdue) c.warm else hues.amber) },
                        onClick = t.id.takeIf { it.isNotBlank() }?.let { id -> { h.reminder(id) } }
                    )
                }
            }
            val hiddenDue = b.due.size - dueToday.take(3).size - late.take(3).size
            if (hiddenDue > 0) item(key = "t_more") {
                Sentence("And $hiddenDue more in Reminders.")
            }
            b.loops.take(4).forEachIndexed { i, l ->
                item(key = "loop$i") {
                    NowRowLayout(
                        title = l.title,
                        supporting = MorningWords.loopLine(l),
                        leading = { IconCircle(Icons.Outlined.Autorenew, if (l.direction == "waiting_on_them") c.accent else c.warm) },
                        onClick = h.loops
                    )
                }
            }
        }
    }

    // Suggestions waiting (live: they can be accepted or dismissed here).
    if (suggestions.isNotEmpty()) Column(Modifier.fillMaxWidth().padding(top = nextTop())) {
        SectionHeader("Suggestions", meta = suggestions.size.toString())
        GroupedSection {
            suggestions.take(5).forEach { s ->
                item(key = "s_" + s.id) {
                    NowRowLayout(
                        title = s.title,
                        supporting = listOfNotNull(
                            if (s.kind == "event") "Event" else "Reminder",
                            s.source?.let { src -> src.contact?.takeIf { it.isNotBlank() } ?: src.title?.takeIf { it.isNotBlank() } }
                        ).joinToString(" · "),
                        leading = { IconCircle(Icons.Outlined.Lightbulb, c.accent) },
                        trailing = {
                            Row(verticalAlignment = Alignment.CenterVertically) {
                                TonalAction("Add") { h.accept(s) }
                                OverflowMenu(listOf(MenuEntry("Dismiss") { h.dismiss(s) }))
                            }
                        }
                    )
                }
            }
        }
    }

    // People: birthdays, someone to reach out to.
    if (b.birthdays.isNotEmpty() || b.reachOut.isNotEmpty()) Column(Modifier.fillMaxWidth().padding(top = nextTop())) {
        SectionHeader("People")
        GroupedSection {
            b.birthdays.forEach { p ->
                item(key = "b_" + p.id + p.name) {
                    NowRowLayout(
                        title = p.name, supporting = MorningWords.birthdayLine(p),
                        leading = { HueInitials(p.name, size = 40.dp) },
                        onClick = p.id.takeIf { it.isNotBlank() }?.let { id -> { h.person(id) } }
                    )
                }
            }
            b.reachOut.forEach { p ->
                item(key = "r_" + p.id + p.name) {
                    NowRowLayout(
                        title = p.name, supporting = MorningWords.reachLine(p),
                        leading = { HueInitials(p.name, size = 40.dp) },
                        onClick = p.id.takeIf { it.isNotBlank() }?.let { id -> { h.person(id) } }
                    )
                }
            }
        }
    }

    // Money: bills due, unusual charges.
    if (b.moneyDue.isNotEmpty() || b.moneyUnusual.isNotEmpty()) Column(Modifier.fillMaxWidth().padding(top = nextTop())) {
        SectionHeader("Money")
        GroupedSection {
            b.moneyDue.forEachIndexed { i, bill ->
                item(key = "m$i") {
                    NowRowLayout(
                        title = bill.label, supporting = if (bill.estimated) "Due today · estimated" else "Due today",
                        leading = { IconCircle(Icons.Outlined.Payments, hues.sage) },
                        trailing = {
                            Text(
                                (if (bill.estimated) "≈ " else "") + MoneyFormat.amount(bill.amount, cents = false),
                                style = MaterialTheme.typography.titleMedium.tabular(), color = c.ink, maxLines = 1
                            )
                        }
                    )
                }
            }
            b.moneyUnusual.forEachIndexed { i, u ->
                item(key = "u$i") {
                    NowRowLayout(title = u.title, supporting = u.why.ifBlank { "Unusual" }, leading = { IconCircle(Icons.Outlined.WarningAmber, c.warm) })
                }
            }
        }
    }

    // Add-ons' sections the page has no layout for: their lines.
    b.otherSections.forEach { (key, points) ->
        Column(Modifier.fillMaxWidth().padding(top = nextTop())) {
            SectionHeader(MorningWords.sectionTitle(key))
            GroupedSection {
                points.forEachIndexed { i, p -> item(key = "$key$i") { Sentence(p, ink = true) } }
            }
        }
    }
}

/** One plain line inside a group (an empty state, an add-on's point). */
@Composable
private fun Sentence(text: String, ink: Boolean = false) {
    Text(
        text,
        style = MaterialTheme.typography.bodyLarge.copy(textDirection = TextDirection.Content),
        color = if (ink) circuitColors.ink else circuitColors.inkSoft,
        modifier = Modifier.fillMaxWidth().padding(horizontal = 20.dp, vertical = 20.dp)
    )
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
            MomentHeading(MorningWords.title(null, evening, hour), MorningWords.dateLine(null, today, evening))
            Text(
                when {
                    failed -> "Couldn't reach Dana for the briefing."
                    evening -> "No evening briefing yet. Dana writes one each evening once its time is set in Settings on the web."
                    else -> "Dana hasn't put today's briefing together yet."
                },
                style = MomentLead, color = if (failed) c.ink else c.inkSoft,
                modifier = Modifier.padding(top = 28.dp)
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

private typealias Dp = androidx.compose.ui.unit.Dp
