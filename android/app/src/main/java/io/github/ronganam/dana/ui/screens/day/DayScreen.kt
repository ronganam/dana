package io.github.ronganam.dana.ui.screens.day

import androidx.compose.animation.animateContentSize
import androidx.compose.foundation.ExperimentalFoundationApi
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.combinedClickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.BoxWithConstraints
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ExperimentalLayoutApi
import androidx.compose.foundation.layout.FlowRow
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.offset
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.widthIn
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.outlined.KeyboardArrowRight
import androidx.compose.material.icons.outlined.DirectionsCar
import androidx.compose.material.icons.outlined.Event
import androidx.compose.material.icons.outlined.ExpandLess
import androidx.compose.material.icons.outlined.ExpandMore
import androidx.compose.material.icons.outlined.GridView
import androidx.compose.material.icons.outlined.Info
import androidx.compose.material.icons.outlined.WbSunny
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.material3.pulltorefresh.PullToRefreshBox
import androidx.compose.material3.pulltorefresh.PullToRefreshDefaults
import androidx.compose.material3.pulltorefresh.rememberPullToRefreshState
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.key
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.alpha
import androidx.compose.ui.draw.clip
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.LiveRegionMode
import androidx.compose.ui.semantics.heading
import androidx.compose.ui.semantics.liveRegion
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.semantics.stateDescription
import androidx.compose.ui.semantics.toggleableState
import androidx.compose.ui.state.ToggleableState
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.text.style.TextDirection
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import io.github.ronganam.dana.data.chat.ApprovalReading
import io.github.ronganam.dana.data.connector.HeldCall
import io.github.ronganam.dana.data.connector.HeldRefusal
import io.github.ronganam.dana.data.jobs.JobTone
import io.github.ronganam.dana.data.jobs.NowJobs
import io.github.ronganam.dana.data.models.HomeControls
import io.github.ronganam.dana.data.models.HomeTile
import io.github.ronganam.dana.data.models.LineKnow
import io.github.ronganam.dana.data.models.LineSomeday
import io.github.ronganam.dana.data.models.LineTomorrow
import io.github.ronganam.dana.data.models.NowAction
import io.github.ronganam.dana.data.models.NowRef
import io.github.ronganam.dana.data.models.PastEntry
import io.github.ronganam.dana.data.models.QuietEntry
import io.github.ronganam.dana.data.models.TodayLine
import io.github.ronganam.dana.push.LiveActivities
import io.github.ronganam.dana.ui.components.HeldCallCard
import io.github.ronganam.dana.ui.components.arrive
import io.github.ronganam.dana.ui.components.circuit.HeaderSlot
import io.github.ronganam.dana.ui.components.riseIn
import io.github.ronganam.dana.ui.screens.jobs.JobChipView
import io.github.ronganam.dana.ui.screens.jobs.JobLead
import io.github.ronganam.dana.ui.screens.now.HomeHandlers
import io.github.ronganam.dana.ui.screens.now.HomeModel
import io.github.ronganam.dana.ui.screens.now.IconCircle
import io.github.ronganam.dana.ui.screens.now.ItemDraft
import io.github.ronganam.dana.ui.screens.now.LiveHandlers
import io.github.ronganam.dana.ui.screens.now.LiveRow
import io.github.ronganam.dana.ui.screens.now.LiveWaitingRow
import io.github.ronganam.dana.ui.screens.now.NOW_GUTTER
import io.github.ronganam.dana.ui.screens.now.NewCards
import io.github.ronganam.dana.ui.screens.now.NowHandlers
import io.github.ronganam.dana.ui.screens.now.NowLive
import io.github.ronganam.dana.ui.screens.now.NowLiveRow
import io.github.ronganam.dana.ui.screens.now.NowModel
import io.github.ronganam.dana.ui.screens.now.NowRowLayout
import io.github.ronganam.dana.ui.screens.now.TextAction
import io.github.ronganam.dana.ui.screens.now.vector
import io.github.ronganam.dana.ui.theme.Motion
import io.github.ronganam.dana.ui.theme.PlaceTitle
import io.github.ronganam.dana.ui.theme.circuitColors
import io.github.ronganam.dana.ui.theme.hues
import io.github.ronganam.dana.ui.viewmodels.HeldController
import java.time.LocalDateTime
import java.time.format.DateTimeFormatter

/** Everything the Day shows, read once by the destination ([line] and [cards] null until the first answer). */
class DayState(
    val line: TodayLine?,
    val cards: DayCards?,
    /** How many things need the owner: the same number as in the shade and on the watch. */
    val needs: Int,
    val someday: LineSomeday?,
    val lede: String?,
    /** Running live activities (waiting first). */
    val live: List<NowLiveRow>,
    /** The jobs Dana is on (at most five). */
    val jobs: NowJobs?,
    /** The pinned home controls with the taps laid over them (null without Home Assistant). */
    val home: HomeControls?,
    val drafts: Map<String, ItemDraft>,
    /** The card the owner opened (besides the first, which is open by itself). */
    val openId: String?,
    /** The entries being taken back right now ([PastEntry.back]). */
    val undoing: Set<String>,
    val failed: Boolean,
    val loading: Boolean,
    val now: LocalDateTime,
    /** When the shown answer came from the server (epoch ms; null = never). */
    val updatedAt: Long?,
    /** The held calls answered here, by id, while their outcome shows. */
    val heldAnswers: Map<String, HeldController.Answer> = emptyMap(),
    /** Every connected app is paused: the held cards say so and offer only their no. */
    val heldPaused: HeldRefusal? = null,
    /** A held card whose yes the server refused (`read_first`), by id: its sentence shows on it. */
    val heldRefusals: Map<String, HeldRefusal> = emptyMap()
)

/** What the Day does besides its cards ([NowHandlers]) and live rows ([LiveHandlers]). */
class DayActions(
    val refresh: () -> Unit,
    /** The briefing's page (`morning` | `evening`). */
    val openBriefing: (String) -> Unit = {},
    /** Something on the line tapped: where it lives. */
    val openRef: (title: String, NowRef) -> Unit = { _, _ -> },
    /** An entry's Undo / "Not done". */
    val undo: (PastEntry) -> Unit = {},
    /** One of the answers of something Dana noticed. */
    val answer: (PastEntry.Act) -> Unit = {},
    /** A path inside Dana an entry leads to ("/money"). */
    val openPath: (String) -> Unit = {},
    /** The things good to know, opened: seen from now on. */
    val openKnow: (LineKnow) -> Unit = {},
    val quietAct: (QuietEntry, NowAction) -> Unit = { _, _ -> },
    val home: HomeHandlers? = null,
    /** Every pinned home control (a page). */
    val allHome: () -> Unit = {},
    val openReminders: () -> Unit = {},
    val openJob: (String) -> Unit = {},
    val allJobs: () -> Unit = {},
    /** A held call's yes, with its card's proof it was read. */
    val approveHeld: (HeldCall, ApprovalReading.Read) -> Unit = { _, _ -> },
    /** A held call's no. */
    val denyHeld: (HeldCall) -> Unit = {}
)

/** The widest the line reads at. */
private val COLUMN_MAX = 640.dp
private val HM = DateTimeFormatter.ofPattern("HH:mm")

/**
 * The Day (server docs/day.md, "On screen"): the header, then one line
 * through the day in an order that never changes: Earlier (folded), Now (the
 * one raised block), what is ahead, Tomorrow, Someday. Pull to refresh. Only
 * the first load's rows arrive staggered; later only new cards rise in.
 */
@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun DayPane(state: DayState, handlers: NowHandlers, live: LiveHandlers, actions: DayActions) {
    val pull = rememberPullToRefreshState()
    var pullRefreshing by remember { mutableStateOf(false) }
    LaunchedEffect(state.loading) { if (!state.loading) pullRefreshing = false }

    PullToRefreshBox(
        isRefreshing = pullRefreshing, onRefresh = { pullRefreshing = true; actions.refresh() }, state = pull, modifier = Modifier.fillMaxSize(),
        indicator = {
            PullToRefreshDefaults.Indicator(
                state = pull, isRefreshing = pullRefreshing, modifier = Modifier.align(Alignment.TopCenter),
                containerColor = MaterialTheme.colorScheme.surfaceContainerHigh, color = MaterialTheme.colorScheme.primary
            )
        }
    ) {
        Column(
            Modifier.fillMaxSize().verticalScroll(rememberScrollState()).padding(bottom = 24.dp)
        ) {
            // At the start of a wide pane, where every place has its title: opening the conversation beside it moves nothing.
            Column(Modifier.widthIn(max = COLUMN_MAX + NOW_GUTTER * 2).fillMaxWidth().padding(horizontal = NOW_GUTTER)) {
                Header(state)
                val line = state.line
                if (line != null && line.earlier.entries.isNotEmpty()) Earlier(line, state, actions, Modifier.padding(top = 8.dp).arrive("day", 0))
                NowPart(state, handlers, live, actions, Modifier.padding(top = if (line?.earlier?.entries.isNullOrEmpty()) 8.dp else 0.dp).arrive("day", 1))
                if (line != null) {
                    Ahead(line, actions, last = line.tomorrow == null && state.someday == null)
                    line.tomorrow?.let { Tomorrow(it, line.day, actions, last = state.someday == null) }
                    state.someday?.let { Someday(it, state, handlers, actions) }
                }
            }
        }
    }
}

/** "Today", then the line's date and the server's lede; how old the data is when the last refresh failed. */
@Composable
private fun Header(state: DayState) {
    val c = circuitColors
    val lede = state.lede?.trim()?.trimEnd('.')?.takeIf { it.isNotEmpty() }
    val at = state.updatedAt
    val stale = if (state.line != null && state.failed && at != null) NowModel.updatedAgo(at, System.currentTimeMillis()) else null
    Column(Modifier.fillMaxWidth().padding(top = HeaderSlot.top)) {
        Box(Modifier.heightIn(min = HeaderSlot.row), contentAlignment = Alignment.CenterStart) {
            Text("Today", style = PlaceTitle, color = c.ink, maxLines = 1, modifier = Modifier.semantics { heading() })
        }
        Text(
            listOfNotNull(DayModel.dateWords(state.line, state.now.toLocalDate()), lede, stale).joinToString(" · "),
            style = MaterialTheme.typography.bodyLarge.copy(textDirection = TextDirection.Content, textAlign = TextAlign.Left),
            color = c.inkSoft,
            maxLines = 3,
            overflow = TextOverflow.Ellipsis,
            modifier = Modifier.fillMaxWidth().padding(top = 2.dp)
        )
    }
}

// --- Earlier -----------------------------------------------------------------------------------

/** The day so far: one row with its summary; opened, every entry with its note and its way back. */
@Composable
private fun Earlier(line: TodayLine, state: DayState, actions: DayActions, modifier: Modifier = Modifier) {
    var open by rememberSaveable { mutableStateOf(false) }
    val c = circuitColors
    Column(modifier.fillMaxWidth().animateContentSize(Motion.base())) {
        LineRow("", LineNodeKind.PAST, first = true) {
            LineFold("Earlier", line.earlier.summary, open, { open = !open })
        }
        if (open) line.earlier.entries.forEachIndexed { i, e ->
            key("e$i${e.time}${e.title}") {
                if (e.noticed) Noticed(e, state, actions)
                else LineRow(e.time, LineNodeKind.PAST) {
                    LineContent(
                        e.title,
                        supporting = DayModel.entryLine(e),
                        past = true,
                        titleColor = if (e.failed) MaterialTheme.colorScheme.error else c.inkSoft,
                        onClick = e.ref?.takeIf(DayModel::opens)?.let { r -> { actions.openRef(e.title, r) } },
                        trailing = (e.undo?.label ?: e.act?.label)?.takeIf { e.back !in state.undoing }?.let { label ->
                            { TextAction(label, c.accent) { actions.undo(e) } }
                        }
                    )
                }
            }
        }
    }
}

/** Something Dana noticed: a line like the others; opened, all it says, its answers and where it leads. */
@OptIn(ExperimentalLayoutApi::class)
@Composable
private fun Noticed(e: PastEntry, state: DayState, actions: DayActions) {
    var open by rememberSaveable { mutableStateOf(false) }
    val c = circuitColors
    val path = e.open?.takeIf { LiveActivities.inApp(it) != null }
    LineRow(e.time, LineNodeKind.PAST) {
        LineContent(
            e.title, supporting = DayModel.entryLine(e), past = true,
            supportingLines = if (open) Int.MAX_VALUE else 2, titleLines = if (open) Int.MAX_VALUE else 2,
            onClickLabel = if (open) "Close" else "Open",
            onClick = { open = !open },
            modifier = Modifier.semantics { stateDescription = if (open) "Open" else "Closed" }
        )
        if (open) {
            if (path != null) Row(
                Modifier.fillMaxWidth().clip(RoundedCornerShape(12.dp)).clickable(role = Role.Button, onClickLabel = "Open") { actions.openPath(path) }
                    .heightIn(min = 48.dp),
                verticalAlignment = Alignment.CenterVertically
            ) {
                Text("See it in Dana", style = MaterialTheme.typography.bodyLarge, color = c.ink, modifier = Modifier.weight(1f))
                Icon(Icons.AutoMirrored.Outlined.KeyboardArrowRight, contentDescription = null, tint = c.inkSoft, modifier = Modifier.padding(horizontal = 8.dp).size(24.dp))
            }
            // The text buttons' own padding goes outside the text edge, so their words line up with the title.
            if (e.answers.none { it.id in state.undoing }) FlowRow(Modifier.offset(x = (-12).dp)) {
                e.answers.forEach { a -> TextAction(a.label, c.accent, spoken = "${a.label}: ${e.title}") { actions.answer(a) } }
            }
        }
    }
}

// --- Now ------------------------------------------------------------------------------------------

/**
 * Now: the current time on the line and the day's one raised block, in the
 * fixed order: what needs the owner (how many, then each with its buttons),
 * the briefing, what is happening, what runs, what is good to know, what can
 * wait, the jobs, the home controls.
 */
@Composable
private fun NowPart(state: DayState, handlers: NowHandlers, live: LiveHandlers, actions: DayActions, modifier: Modifier = Modifier) {
    val line = state.line
    Column(modifier.fillMaxWidth()) {
        LineRow(
            state.now.format(HM), LineNodeKind.NOW,
            first = line == null || line.earlier.entries.isEmpty(), last = line == null
        ) {
            Text("Now", style = lineHeading(), color = circuitColors.ink, modifier = Modifier.padding(vertical = ROW_PAD).semantics { heading() })
        }
        Column(
            Modifier.fillMaxWidth().clip(RoundedCornerShape(24.dp)).background(MaterialTheme.colorScheme.surfaceContainerLow)
                .animateContentSize(Motion.base()).padding(4.dp),
            verticalArrangement = Arrangement.spacedBy(4.dp)
        ) {
            val cards = state.cards
            if (line == null || cards == null) BlockSentence(if (state.failed) "Can't reach Dana. Pull to try again." else "Looking…")
            else {
                val waiting = state.live.filter { it.waiting }
                if (state.needs == 0 && cards.asks == 0 && waiting.isEmpty()) BlockSentence("Nothing needs you right now.")
                else {
                    if (state.needs > 0) NeedsHeading(state.needs)
                    waiting.forEach { r -> key("l" + r.id) { LiveWaitingRow(r, live) } }
                    Queue(cards, state, handlers, actions)
                }
                GoingOn(line, state, live, actions)
                line.know?.let { GoodToKnow(it, actions) }
                if (cards.waits > 0) CanWait(cards, state, handlers, actions)
                state.jobs?.let { Jobs(it, actions) }
                state.home?.takeIf { it.pinned.isNotEmpty() }?.let { h -> actions.home?.let { HomeRow(h, it, actions.allHome) } }
            }
        }
    }
}

/** "3 things need you", over what does: the first words of the block, so a glance is enough. */
@Composable
private fun NeedsHeading(count: Int) {
    Text(
        DayModel.needWords(count), style = MaterialTheme.typography.titleMedium, color = circuitColors.warm,
        modifier = Modifier.fillMaxWidth().padding(start = 12.dp, end = 12.dp, top = 12.dp, bottom = 4.dp)
            .semantics { heading(); liveRegion = LiveRegionMode.Polite }
    )
}

/** What Dana told quietly since the owner last looked: one row, gone once opened. */
@Composable
private fun GoodToKnow(know: LineKnow, actions: DayActions) {
    NowRowLayout(
        title = "${know.count} good to know", supporting = know.titles.joinToString(" · ").ifBlank { null },
        leading = { IconCircle(Icons.Outlined.Info, circuitColors.inkSoft) },
        onClickLabel = "See them", onClick = { actions.openKnow(know) }, dense = true
    )
}

@Composable
private fun BlockSentence(text: String) {
    Text(
        text, style = MaterialTheme.typography.bodyLarge, color = circuitColors.inkSoft,
        modifier = Modifier.fillMaxWidth().padding(horizontal = 12.dp, vertical = 14.dp)
    )
}

/** The briefing's row, what is happening and what only runs (past two, "N more going on"). */
@Composable
private fun GoingOn(line: TodayLine, state: DayState, live: LiveHandlers, actions: DayActions) {
    val c = circuitColors
    line.briefing?.let { b ->
        NowRowLayout(
            title = b.headline, supporting = DayModel.briefingLine(b),
            leading = { IconCircle(Icons.Outlined.WbSunny, c.accent) },
            onClickLabel = "Read the briefing", onClick = { actions.openBriefing(b.edition) }, dense = true
        )
    }
    line.happening.forEachIndexed { i, h ->
        key("h$i${h.title}") {
            NowRowLayout(
                title = h.title, supporting = DayModel.itemLine(h),
                leading = { IconCircle(Icons.Outlined.Event, hues.sky) },
                onClick = h.ref?.takeIf(DayModel::opens)?.let { r -> { actions.openRef(h.title, r) } }, dense = true
            )
        }
    }
    var all by rememberSaveable { mutableStateOf(false) }
    val running = state.live.filterNot { it.waiting }
    val (first, more) = NowLive.strip(running)
    (if (all) running else first).forEach { r -> key("l" + r.id) { LiveRow(r, live) } }
    if (more > 0) Box(Modifier.padding(start = 4.dp)) { TextAction(if (all) "Show fewer" else "$more more going on", c.accent) { all = !all } }
}

/** The jobs Dana is on. */
@Composable
private fun Jobs(jobs: NowJobs, actions: DayActions) {
    jobs.rows.forEach { j ->
        key("j" + j.id) {
            NowRowLayout(
                title = j.title, supporting = j.state.ifBlank { null },
                leading = { JobLead(needs = j.chip.kind == JobTone.NEEDS) },
                trailing = { JobChipView(j.chip) },
                onClickLabel = "Open the job", onClick = { actions.openJob(j.id) }, dense = true
            )
        }
    }
    jobs.more?.let { Box(Modifier.padding(start = 4.dp)) { TextAction(it, circuitColors.accent, onClick = actions.allJobs) } }
}

/** What asks now: approvals whole, then the first card open with its buttons and a line for each other one. */
@Composable
private fun Queue(cards: DayCards, state: DayState, handlers: NowHandlers, actions: DayActions) {
    val seen = remember { NewCards() }
    val ids = cards.held.map { DayModel.HELD_ID + it.id } + (cards.approvals + cards.cards).map { it.id }
    val fresh = remember(ids) { seen.fresh(ids) }
    cards.held.forEach { call ->
        key("held" + call.id) {
            HeldCallCard(
                call, state.heldAnswers[call.id],
                onApprove = { read -> actions.approveHeld(call, read) },
                onDeny = { actions.denyHeld(call) },
                modifier = Modifier.riseIn(DayModel.HELD_ID + call.id in fresh),
                maxWidth = COLUMN_MAX,
                refusal = state.heldPaused ?: state.heldRefusals[call.id]
            )
        }
    }
    cards.approvals.forEach { item ->
        key(item.id) { DayCard(item, state.drafts[item.id], open = true, handlers, Modifier.riseIn(item.id in fresh)) }
    }
    val first = cards.cards.firstOrNull()?.id
    cards.cards.forEach { item ->
        key(item.id) {
            DayCard(
                item, state.drafts[item.id], open = item.id == first || item.id == state.openId, handlers,
                Modifier.riseIn(item.id in fresh), holds = DayModel.holds(state.line, item.id),
                onToggle = if (item.id == first) null else ({ handlers.open(item) })
            )
        }
    }
}

/** "N can wait": the cards that stopped asking and the quieter suggestions, folded. */
@Composable
private fun CanWait(cards: DayCards, state: DayState, handlers: NowHandlers, actions: DayActions) {
    var open by rememberSaveable { mutableStateOf(false) }
    val c = circuitColors
    Row(
        Modifier.fillMaxWidth().clip(RoundedCornerShape(20.dp))
            .combinedClickable(role = Role.Button, onClickLabel = if (open) "Close" else "Open") { open = !open }
            .semantics { stateDescription = if (open) "Open" else "Closed" }
            .heightIn(min = 48.dp).padding(horizontal = 12.dp),
        verticalAlignment = Alignment.CenterVertically
    ) {
        Text(DayModel.waitWords(cards.waits), style = MaterialTheme.typography.bodyLarge, color = c.inkSoft, modifier = Modifier.weight(1f))
        Icon(if (open) Icons.Outlined.ExpandLess else Icons.Outlined.ExpandMore, contentDescription = null, tint = c.inkSoft, modifier = Modifier.size(24.dp))
    }
    if (open) {
        cards.rest.forEach { item ->
            key(item.id) { DayCard(item, state.drafts[item.id], open = item.id == state.openId, handlers, onToggle = { handlers.open(item) }) }
        }
        cards.quiet.forEach { q -> key(q.id) { QuietRow(q, actions) } }
    }
}

/** A quieter suggestion: what it is, where from, and its two answers. */
@Composable
private fun QuietRow(q: QuietEntry, actions: DayActions) {
    val c = circuitColors
    Column(Modifier.fillMaxWidth()) {
        NowRowLayout(title = q.title, supporting = q.source.ifBlank { null })
        Row(Modifier.padding(start = 4.dp, bottom = 4.dp)) {
            q.primary?.let { p -> TextAction(p.label, c.accent) { actions.quietAct(q, p) } }
            q.secondary.firstOrNull()?.let { s -> TextAction(s.label, c.inkSoft) { actions.quietAct(q, s) } }
        }
    }
}

/**
 * The home controls as one compact row: as many pinned ones as fit (a tap
 * toggles, a long press opens), the last place "All" when there are more.
 */
@OptIn(ExperimentalFoundationApi::class)
@Composable
private fun HomeRow(home: HomeControls, handlers: HomeHandlers, onAll: () -> Unit) {
    val c = circuitColors
    BoxWithConstraints(Modifier.fillMaxWidth().padding(4.dp)) {
        val places = ((maxWidth.value + 8f) / 84f).toInt().coerceIn(3, 7)
        val more = home.pinned.size > places
        Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            home.pinned.take(if (more) places - 1 else places).forEach { t -> HomeButton(t, home.reachable, handlers, Modifier.weight(1f)) }
            if (more) MiniButton(
                "All", Modifier.weight(1f).clip(RoundedCornerShape(16.dp)).combinedClickable(role = Role.Button, onClickLabel = "All home controls", onClick = onAll)
            ) { Icon(Icons.Outlined.GridView, contentDescription = null, tint = c.inkSoft, modifier = Modifier.size(22.dp)) }
        }
    }
}

@OptIn(ExperimentalFoundationApi::class)
@Composable
private fun HomeButton(t: HomeTile, reachable: Boolean, handlers: HomeHandlers, modifier: Modifier) {
    val c = circuitColors
    val on = t.isOn == true
    val toggles = t.canToggle && reachable
    MiniButton(
        t.name,
        modifier.alpha(if (reachable) 1f else 0.5f).clip(RoundedCornerShape(16.dp))
            .combinedClickable(
                role = if (toggles) Role.Switch else Role.Button,
                onClickLabel = if (toggles) (if (on) "Turn off" else "Turn on") else "Details",
                onLongClickLabel = "Details",
                onLongClick = { handlers.open(t) },
                onClick = { if (toggles) handlers.toggle(t) else handlers.open(t) }
            )
            .semantics {
                contentDescription = t.name
                stateDescription = if (reachable) HomeModel.stateWords(t) else "Home Assistant isn't answering"
                if (t.canToggle) toggleableState = ToggleableState(on)
            },
        on = on
    ) { Icon(HomeModel.glyph(t.domain).vector(), contentDescription = null, tint = if (on) c.onAccentTonal else c.inkSoft, modifier = Modifier.size(22.dp)) }
}

@Composable
private fun MiniButton(label: String, modifier: Modifier, on: Boolean = false, icon: @Composable () -> Unit) {
    val c = circuitColors
    Column(modifier, horizontalAlignment = Alignment.CenterHorizontally) {
        Box(
            Modifier.fillMaxWidth().height(44.dp).clip(RoundedCornerShape(16.dp))
                .background(if (on) c.accentTonal else MaterialTheme.colorScheme.surfaceContainerHigh),
            contentAlignment = Alignment.Center
        ) { icon() }
        Text(
            label,
            style = MaterialTheme.typography.labelMedium.copy(fontWeight = FontWeight.Medium, textDirection = TextDirection.Content, textAlign = TextAlign.Center),
            color = if (on) c.ink else c.inkSoft, maxLines = 1, overflow = TextOverflow.Ellipsis,
            modifier = Modifier.padding(vertical = 4.dp)
        )
    }
}

// --- Ahead -----------------------------------------------------------------------------------------

/** What is still to come: today without a time first, then each point at its time or its moment. */
@Composable
private fun Ahead(line: TodayLine, actions: DayActions, last: Boolean) {
    val c = circuitColors
    val rows = (if (line.anytime.isEmpty()) 0 else 1) + line.ahead.size
    @Composable
    fun items(items: List<io.github.ronganam.dana.data.models.LineItem>) = items.forEach { i ->
        val leave: (@Composable () -> Unit) = { Icon(Icons.Outlined.DirectionsCar, contentDescription = null, tint = c.inkSoft, modifier = Modifier.size(20.dp)) }
        LineContent(i.title, supporting = DayModel.itemLine(i), leading = leave.takeIf { DayModel.isLeave(i) }, onClick = i.ref?.takeIf(DayModel::opens)?.let { r -> { actions.openRef(i.title, r) } })
    }
    @Composable
    fun label(text: String) = Text(
        text, style = MaterialTheme.typography.bodyMedium.copy(fontWeight = FontWeight.Medium, textDirection = TextDirection.Content, textAlign = TextAlign.Left),
        color = c.inkSoft, modifier = Modifier.fillMaxWidth().padding(top = ROW_PAD)
    )
    if (line.anytime.isNotEmpty()) LineRow("", LineNodeKind.MOMENT, Modifier.arrive("day", 2), last = last && rows == 1) {
        label("Today, no set time")
        items(line.anytime)
    }
    line.ahead.forEachIndexed { i, p ->
        key(p.key) {
            val moment = DayModel.momentWords(p)
            LineRow(
                if (moment == null) p.time.orEmpty() else "", if (moment == null) LineNodeKind.POINT else LineNodeKind.MOMENT,
                Modifier.arrive("day", 3 + i), last = last && i == line.ahead.lastIndex
            ) {
                if (moment != null) label(moment)
                items(p.items)
            }
        }
    }
    if (rows == 0 || !line.calendarOk) LineRow("", LineNodeKind.MOMENT, last = last) {
        Text(
            if (line.calendarOk) "Nothing else today." else "Your calendar couldn't be read.",
            style = MaterialTheme.typography.bodyLarge, color = c.inkSoft, modifier = Modifier.padding(vertical = ROW_PAD)
        )
    }
}

// --- Tomorrow and Someday -----------------------------------------------------------------------------

@Composable
private fun Tomorrow(t: LineTomorrow, day: String?, actions: DayActions, last: Boolean) {
    // Open when the server says so (from the evening), until the owner folds or opens it for this day.
    var chosen by rememberSaveable(day) { mutableStateOf<Boolean?>(null) }
    val open = chosen ?: t.open
    Column(Modifier.fillMaxWidth().animateContentSize(Motion.base())) {
        LineRow("", LineNodeKind.POINT, last = last && !open) {
            LineFold("Tomorrow", if (open) null else DayModel.tomorrowSummary(t.first, t.count), open, { chosen = !open })
        }
        if (open) {
            val more = t.count - t.items.size
            t.items.forEachIndexed { i, item ->
                key("t$i${item.title}") {
                    LineRow(item.time.orEmpty(), if (item.time != null) LineNodeKind.POINT else LineNodeKind.MOMENT, last = last && more <= 0 && i == t.items.lastIndex) {
                        LineContent(item.title, supporting = DayModel.tomorrowLine(item), onClick = item.ref?.takeIf(DayModel::opens)?.let { r -> { actions.openRef(item.title, r) } })
                    }
                }
            }
            if (more > 0) LineRow("", LineNodeKind.MOMENT, last = last) { LineContent("$more more", titleColor = circuitColors.inkSoft, onClick = actions.openReminders) }
        }
    }
}

/** The reminders without a moment: today's one suggestion as a card, then how many there are. */
@Composable
private fun Someday(s: LineSomeday, state: DayState, handlers: NowHandlers, actions: DayActions) {
    val suggestion = s.suggestion
    val count: @Composable () -> Unit = {
        LineContent(
            DayModel.somedayWords(s.count),
            supporting = s.late.takeIf { it > 0 }?.let { "$it late" },
            onClick = actions.openReminders
        )
    }
    LineRow("", LineNodeKind.MOMENT, last = suggestion == null || s.count == 0) {
        Text(
            "Someday", style = lineHeading(), color = circuitColors.ink,
            modifier = Modifier.padding(top = ROW_PAD, bottom = if (suggestion != null) ROW_PAD else 0.dp).semantics { heading() }
        )
        if (suggestion == null) count()
    }
    if (suggestion != null) {
        DayCard(suggestion, state.drafts[suggestion.id], open = true, handlers)
        if (s.count > 0) LineRow("", LineNodeKind.MOMENT, last = true) { count() }
    }
}
