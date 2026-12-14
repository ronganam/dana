package io.github.ronganam.dana.ui.screens.now

import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.*
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.outlined.Check
import androidx.compose.material.icons.outlined.Settings
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableLongStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import io.github.ronganam.dana.data.models.DaySlotInfo
import io.github.ronganam.dana.data.models.NowItem
import io.github.ronganam.dana.ui.components.circuit.GroupedSection
import io.github.ronganam.dana.ui.components.circuit.SectionHeader
import io.github.ronganam.dana.ui.components.circuit.StepLineMini
import io.github.ronganam.dana.ui.theme.circuitColors
import io.github.ronganam.dana.ui.theme.tabular
import kotlinx.coroutines.delay
import java.time.LocalTime
import java.time.format.DateTimeFormatter

/*
 * Now's sections besides "Needs you" and "Home": Today (the rest of the day
 * as a timeline group), Going on (live activities), Earlier today (reminders
 * done), Can wait, Hidden and Dana's own setup. Each is an 18sp title and
 * one tonal group of joined rows; an empty one says so in one sentence.
 */

/** One plain sentence inside a section's group (its empty or calm state). */
@Composable
internal fun GroupSentence(text: String) {
    Text(
        text,
        style = MaterialTheme.typography.bodyLarge,
        color = circuitColors.inkSoft,
        modifier = Modifier.fillMaxWidth().padding(horizontal = 20.dp, vertical = 22.dp)
    )
}

/** A section: its header, then one tonal group. */
@Composable
internal fun NowSection(
    title: String,
    modifier: Modifier = Modifier,
    meta: String? = null,
    metaColor: Color = Color.Unspecified,
    action: (@Composable () -> Unit)? = null,
    content: io.github.ronganam.dana.ui.components.circuit.GroupedSectionScope.() -> Unit
) {
    Column(modifier.fillMaxWidth()) {
        SectionHeader(title, meta = meta, metaColor = metaColor, action = action)
        GroupedSection(content = content)
    }
}

/** "Going on": each running live activity as a row: its glyph in a violet circle, what it is, what it does in words, its steps / time at the end. */
@Composable
fun GoingOnSection(rows: List<NowLiveRow>, handlers: LiveHandlers, modifier: Modifier = Modifier) {
    val c = circuitColors
    val nowMs = rememberMinuteClock()
    NowSection("Going on", modifier) {
        if (rows.isEmpty()) item(key = "none") { GroupSentence("Nothing running.") }
        rows.forEach { r ->
            item(key = r.id) {
                NowRowLayout(
                    title = r.title,
                    supporting = liveLineShown(r.line),
                    leading = { IconCircle(r.glyph.vector(), c.accent) },
                    trailing = { LiveTrailingView(r.trailing, nowMs) },
                    onClick = { handlers.open(r) }
                )
            }
        }
    }
}

@Composable
private fun LiveTrailingView(t: LiveTrailing, nowMs: Long) {
    val c = circuitColors
    val style = MaterialTheme.typography.bodyMedium.tabular()
    when (t) {
        is LiveTrailing.Steps -> Column(horizontalAlignment = Alignment.End) {
            Text("${t.done} of ${t.total}", style = style, color = c.inkSoft)
            StepLineMini(t.done, t.total, Modifier.padding(top = 4.dp), width = (14 * t.total).coerceIn(40, 72).dp)
        }
        is LiveTrailing.Since -> Text(NowLive.elapsed(t.sinceMs, nowMs), style = style, color = c.inkSoft)
        is LiveTrailing.At -> Text(NowLive.clock(t.toMs), style = MaterialTheme.typography.titleMedium.tabular(), color = c.ink)
        LiveTrailing.None -> Unit
    }
}

/** The wall clock in ms, ticking once a minute (for "14 min"). */
@Composable
private fun rememberMinuteClock(): Long {
    var now by remember { mutableLongStateOf(System.currentTimeMillis()) }
    LaunchedEffect(Unit) {
        while (true) {
            delay(60_000L - now % 60_000L)
            now = System.currentTimeMillis()
        }
    }
    return now
}

/** A place slot's short name in the time column ("Wake", "Home"); an addon's own label as it is. */
internal fun placeLabel(e: DayEntry): String = when (e.placeKey) {
    "wake" -> "Wake"
    "home" -> "Home"
    else -> e.place.orEmpty()
}

/** A day row's supporting line: what it is and, for a place moment, when ("Reminder · when you get home"). */
internal fun dayLine(e: DayEntry): String {
    val kind = when (e.kind) {
        "event" -> "Calendar"
        "reminder" -> "Reminder"
        else -> e.kind.replaceFirstChar { it.uppercase() }
    }
    val at = when (e.placeKey) {
        "wake" -> "when you wake up"
        "home" -> "when you get home"
        null -> null
        else -> e.place?.lowercase()
    }
    return listOfNotNull(kind, at).joinToString(" · ")
}

/**
 * "Today": what is left today as a timeline group: the time in tabular
 * figures in the leading column ("All day", "Wake", "Home" for the untimed
 * and the place moments), the title, what it is. The next one's time is in
 * the accent. A row with a reminder behind it opens it.
 */
@Composable
fun TodaySection(
    slots: List<DaySlotInfo>,
    today: List<io.github.ronganam.dana.data.models.DaySlotItem>,
    now: LocalTime,
    calendarOk: Boolean,
    onOpen: (DayEntry) -> Unit,
    modifier: Modifier = Modifier
) {
    val c = circuitColors
    val upcoming = remember(slots, today, now.hour, now.minute) { NowDay.next(slots, today, now) }
    Column(modifier.fillMaxWidth()) {
        NowSection("Today", meta = upcoming.size.takeIf { it > 0 }?.let { if (it == 1) "1 left" else "$it left" }) {
            if (upcoming.isEmpty()) item(key = "none") { GroupSentence("Nothing else today.") }
            upcoming.forEachIndexed { i, e ->
                item(key = "d_$i") {
                    val time = when {
                        e.today -> "All day"
                        e.place != null -> placeLabel(e)
                        else -> e.time.orEmpty()
                    }
                    NowRowLayout(
                        title = e.title,
                        supporting = dayLine(e),
                        leadWidth = 64.dp,
                        leading = {
                            Text(
                                time,
                                style = (if (e.today || e.place != null) MaterialTheme.typography.bodyMedium else MaterialTheme.typography.titleMedium).tabular(),
                                color = if (e.next) c.accent else if (e.today || e.place != null) c.inkSoft else c.ink,
                                maxLines = 1
                            )
                        },
                        onClick = e.taskId?.let { { onOpen(e) } }
                    )
                }
            }
        }
        if (!calendarOk) Text(
            "Your calendar couldn't be read.",
            style = MaterialTheme.typography.bodyMedium,
            color = c.inkSoft,
            modifier = Modifier.padding(start = 4.dp, top = 8.dp)
        )
    }
}

private val HM = DateTimeFormatter.ofPattern("HH:mm")

/** "Earlier today": the reminders done today, a done check each, the time at the end. */
@Composable
fun EarlierSection(done: List<DoneEntry>, onOpen: (DoneEntry) -> Unit, modifier: Modifier = Modifier) {
    val c = circuitColors
    NowSection("Earlier today", modifier, meta = done.size.toString()) {
        done.forEach { d ->
            item(key = d.taskId) {
                NowRowLayout(
                    title = d.title,
                    supporting = "Done",
                    leading = { IconCircle(Icons.Outlined.Check, io.github.ronganam.dana.ui.theme.hues.sage) },
                    trailing = { Text(d.at.format(HM), style = MaterialTheme.typography.bodyMedium.tabular(), color = c.inkSoft) },
                    onClick = { onOpen(d) }
                )
            }
        }
    }
}

/** The calm line: the server's lede, else how many notifications Dana keeps quiet; null when neither. */
fun calmLine(lede: String?, noise: Int): String? =
    lede?.trim()?.takeIf { it.isNotEmpty() }
        ?: if (noise > 0) "Dana is keeping $noise notification${if (noise == 1) "" else "s"} quiet." else null

/** "Can wait": the quieter suggestions, one group; each row's primary as a text button at its end. */
@Composable
fun CanWaitSection(quiet: List<io.github.ronganam.dana.data.models.QuietEntry>, total: Int, act: (io.github.ronganam.dana.data.models.QuietEntry) -> Unit, modifier: Modifier = Modifier) {
    val c = circuitColors
    NowSection("Can wait", modifier, meta = total.toString()) {
        quiet.forEach { q ->
            item(key = q.id) {
                NowRowLayout(
                    title = q.title,
                    supporting = q.source.split(" · ").map { NowModel.shortWhen(it.trim()) }.filter { it.isNotEmpty() && !NowModel.looksLikePhone(it) }.joinToString(" · ").ifBlank { null },
                    trailing = q.primary?.let { p -> { TextAction(p.label, c.accent) { act(q) } } }
                )
            }
        }
    }
}

/**
 * Dana's own setup (the server's `setup` checks: no wake signal, no push…) as
 * one row at the end of Now, never mixed into Needs you: the first check in
 * words, a tap opens where they are listed (About you → Self-check).
 */
@Composable
fun SetupSection(setup: List<NowItem>, open: () -> Unit, modifier: Modifier = Modifier) {
    val c = circuitColors
    GroupedSection(modifier) {
        item(key = "setup") {
            NowRowLayout(
                title = "Dana needs setup",
                supporting = setupLine(setup),
                leading = { IconCircle(Icons.Outlined.Settings, c.accent) },
                onClick = open
            )
        }
    }
}

/** "No wake signal" or "No wake signal and 2 more". */
fun setupLine(setup: List<NowItem>): String? {
    val first = setup.firstOrNull()?.title?.trim()?.takeIf { it.isNotEmpty() } ?: return null
    return if (setup.size > 1) "$first and ${setup.size - 1} more" else first
}

/** How many hidden cards show before "Show N more". */
private const val HIDDEN_SHOWN = 5

/**
 * "Hidden", at the end of Now: the cards the owner took off it (snoozed,
 * scheduled, dismissed, ignored), newest first, each with Bring back, then
 * the kinds seen fewer of ("Fewer like this"), each with Show all. Nothing
 * hidden is gone for good: it stays listed here until it is back.
 */
@Composable
fun HiddenSection(
    hidden: io.github.ronganam.dana.data.models.NowHidden,
    now: java.time.LocalDateTime,
    restore: (io.github.ronganam.dana.data.models.HiddenCard) -> Unit,
    showAll: (io.github.ronganam.dana.data.models.FewerKind) -> Unit,
    modifier: Modifier = Modifier
) {
    val c = circuitColors
    var expanded by androidx.compose.runtime.saveable.rememberSaveable { androidx.compose.runtime.mutableStateOf(false) }
    val shown = if (expanded) hidden.items else hidden.items.take(HIDDEN_SHOWN)
    val more = hidden.items.size - shown.size
    NowSection("Hidden", modifier, meta = (hidden.items.size + hidden.fewer.size).toString()) {
        shown.forEach { h ->
            item(key = "h_" + h.id) {
                NowRowLayout(
                    title = h.title,
                    supporting = NowModel.hiddenLine(h, now).ifBlank { null },
                    titleColor = c.inkSoft,
                    trailing = { TextAction("Bring back", c.accent) { restore(h) } }
                )
            }
        }
        if (more > 0) item(key = "h_more") {
            NowRowLayout(title = "Show $more more", titleColor = c.accent, onClick = { expanded = true })
        }
        hidden.fewer.forEach { f ->
            item(key = "f_" + f.kind) {
                NowRowLayout(
                    title = f.label,
                    supporting = NowModel.fewerLine(f, now),
                    titleColor = c.inkSoft,
                    trailing = { TextAction("Show all", c.accent) { showAll(f) } }
                )
            }
        }
    }
}

/**
 * "Dana is on it" (server docs/jobs.md, "Now"): the active jobs, one row
 * each (the briefcase, the title, the state line, the chip as the server
 * sends it), at most five, then "All jobs · N"; a tap opens the job.
 */
@Composable
fun JobsOnItSection(jobs: io.github.ronganam.dana.data.jobs.NowJobs, onOpen: (String) -> Unit, onAll: () -> Unit, modifier: Modifier = Modifier) {
    val c = circuitColors
    NowSection("Dana is on it", modifier, meta = jobs.total.toString()) {
        jobs.rows.forEach { j ->
            item(key = "job:" + j.id) {
                NowRowLayout(
                    title = j.title,
                    supporting = j.state.ifBlank { null },
                    leading = { io.github.ronganam.dana.ui.screens.jobs.JobLead(needs = j.chip.kind == io.github.ronganam.dana.data.jobs.JobTone.NEEDS) },
                    trailing = { io.github.ronganam.dana.ui.screens.jobs.JobChipView(j.chip) },
                    onClickLabel = "Open the job",
                    onClick = { onOpen(j.id) }
                )
            }
        }
        jobs.more?.let { more ->
            item(key = "jobs:all") {
                Text(
                    more,
                    style = MaterialTheme.typography.labelLarge,
                    color = c.accent,
                    modifier = Modifier.fillMaxWidth().clickable(role = androidx.compose.ui.semantics.Role.Button, onClick = onAll)
                        .heightIn(min = 52.dp).padding(horizontal = 20.dp, vertical = 16.dp)
                )
            }
        }
    }
}
