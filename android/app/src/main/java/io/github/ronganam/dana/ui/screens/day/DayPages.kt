package io.github.ronganam.dana.ui.screens.day

import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ColumnScope
import androidx.compose.foundation.layout.ExperimentalLayoutApi
import androidx.compose.foundation.layout.FlowRow
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.offset
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.outlined.KeyboardArrowRight
import androidx.compose.material.icons.outlined.Event
import androidx.compose.material.icons.outlined.Info
import androidx.compose.material.icons.outlined.Notifications
import androidx.compose.material.icons.outlined.Place
import androidx.compose.material.icons.outlined.Schedule
import androidx.compose.material.icons.outlined.Train
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.key
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.Alignment
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.semantics.heading
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.semantics.stateDescription
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.text.style.TextDirection
import androidx.compose.ui.unit.dp
import io.github.ronganam.dana.data.jobs.JobTone
import io.github.ronganam.dana.data.models.FreeTime
import io.github.ronganam.dana.data.models.LineItem
import io.github.ronganam.dana.data.models.LineTomorrow
import io.github.ronganam.dana.data.models.Loop
import io.github.ronganam.dana.data.models.NowItem
import io.github.ronganam.dana.data.models.PastEntry
import io.github.ronganam.dana.data.models.QuietEntry
import io.github.ronganam.dana.data.models.TodayLine
import io.github.ronganam.dana.data.models.TrackBlock
import io.github.ronganam.dana.push.LiveActivities
import io.github.ronganam.dana.ui.components.DanaFigure
import io.github.ronganam.dana.ui.components.HeldCallCard
import io.github.ronganam.dana.ui.components.circuit.PageHeader
import io.github.ronganam.dana.ui.components.riseIn
import io.github.ronganam.dana.ui.screens.jobs.JobChipView
import io.github.ronganam.dana.ui.screens.jobs.JobLead
import io.github.ronganam.dana.ui.screens.loops.WaitingOnDay
import io.github.ronganam.dana.ui.screens.now.IconCircle
import io.github.ronganam.dana.ui.screens.now.LiveHandlers
import io.github.ronganam.dana.ui.screens.ideas.IdeasPage
import io.github.ronganam.dana.ui.screens.ideas.IdeasUi
import io.github.ronganam.dana.ui.screens.now.LiveRow
import io.github.ronganam.dana.ui.screens.now.LiveWaitingRow
import io.github.ronganam.dana.ui.screens.now.NewCards
import io.github.ronganam.dana.ui.screens.now.NowHandlers
import io.github.ronganam.dana.ui.screens.now.NowRowLayout
import io.github.ronganam.dana.ui.screens.now.TextAction
import io.github.ronganam.dana.ui.theme.circuitColors
import java.time.LocalDateTime
import java.time.format.DateTimeFormatter

/**
 * What the Day opens: the pane beside it unfolded, a page over it folded. A page's id is what
 * [io.github.ronganam.dana.ui.viewmodels.ShellController.now] holds, so it survives a fold; a card's own id opens the
 * page the card is on.
 */
object DayPages {
    const val PREFIX = "day:"
    const val NEEDS = "day:needs"
    const val WAIT = "day:wait"
    const val RUNNING = "day:running"
    const val EARLIER = "day:earlier"
    const val TOMORROW = "day:tomorrow"
    const val ANYTIME = "day:anytime"
    /** What Dana suggests ([IdeasPage]). */
    const val IDEAS = "day:ideas"
    /** With the free time's start. */
    const val FREE = "day:free:"
    /** With the block's key. */
    const val BLOCK = "day:block:"
    /** With the event's id: one that is not on the track. */
    const val EVENT = "day:event:"

    /** The page of a pick: itself, or the one its card is on (null: nowhere, it is gone). */
    fun of(pick: String?, state: DayState): String? = when {
        pick == null -> null
        pick.startsWith(PREFIX) -> pick
        state.cards?.let { c -> (c.approvals + c.cards).any { it.id == pick } } == true -> NEEDS
        state.cards?.rest?.any { it.id == pick } == true -> WAIT
        else -> null
    }

    /** What the pane beside the Day shows before anything is picked: what asks, else what Dana suggests, else what is on or next, else free time. */
    fun first(state: DayState): String? {
        val line = state.line ?: return null
        if (state.asks) return NEEDS
        if (state.ideas.items.isNotEmpty()) return IDEAS
        val track = DayModel.track(line, state.now)
        val block = track.blocks.firstOrNull { it.key == state.moment.block } ?: track.blocks.firstOrNull { it.kind == "event" || it.kind == "trip" || it.kind == "train" }
        return block?.let { BLOCK + it.key } ?: track.free.firstOrNull()?.let { FREE + it.from }
    }

    /** What the day's sentence is about. */
    fun ofMoment(state: DayState): String? =
        state.moment.block?.let { BLOCK + it } ?: NEEDS.takeIf { state.moment.card != null && state.asks }

    /** Whether a page still has something to show. */
    fun stands(page: String, state: DayState): Boolean {
        val line = state.line ?: return true
        return when {
            page == NEEDS -> state.asks || state.heldAnswers.isNotEmpty()
            page == WAIT -> (state.cards?.waits ?: 0) > 0
            page == RUNNING -> state.live.any { !it.waiting } || !state.jobs?.rows.isNullOrEmpty()
            page == TOMORROW -> line.tomorrow != null
            page == ANYTIME -> DayModel.untimed(line).isNotEmpty()
            page.startsWith(FREE) -> freeOf(page, state) != null
            page.startsWith(BLOCK) -> blocksOf(page, state).isNotEmpty()
            else -> true
        }
    }

    /** Free time moves with the clock: the one that was opened, also after its start has passed. */
    internal fun freeOf(page: String, state: DayState): FreeTime? {
        val from = runCatching { LocalDateTime.parse(page.removePrefix(FREE)) }.getOrNull() ?: return null
        val free = state.line?.let { DayModel.track(it, state.now).free }.orEmpty()
        return free.firstOrNull { it.from == from } ?: free.firstOrNull { !it.from.isAfter(from.plusHours(1)) && it.to.isAfter(from) }
    }

    /** The block of a page, with the points of the same minute. */
    internal fun blocksOf(page: String, state: DayState): List<TrackBlock> {
        val all = state.line?.let { DayModel.track(it, state.now).blocks }.orEmpty()
        val b = all.firstOrNull { it.key == page.removePrefix(BLOCK) } ?: return emptyList()
        return if (b.end != null) listOf(b) else all.filter { it.start == b.start && it.end == null }
    }
}

private val HM = DateTimeFormatter.ofPattern("HH:mm")

/** One page of the Day. [onBack]: over the Day (folded); null beside it. [around]: nobody picked it, so the rest of the day follows it. */
@Composable
fun DayPage(page: String?, state: DayState, handlers: NowHandlers, live: LiveHandlers, actions: DayActions, ideas: IdeasUi, onBack: (() -> Unit)?, around: Boolean = false) {
    if (page == DayPages.IDEAS) IdeasPage(ideas, onBack) else
    // Each page from its own top.
    key(page) {
        Column(Modifier.fillMaxSize().verticalScroll(rememberScrollState()).padding(bottom = 24.dp)) {
            val line = state.line
            when {
                page == null || line == null -> Nothing(state)
                page == DayPages.NEEDS -> Frame(if (onBack != null) DayModel.needWords(state.needs.coerceAtLeast(1)) else null, onBack) { Needs(state, handlers, live, actions) }
                page == DayPages.WAIT -> Frame("Can wait", onBack, "Nothing here is asking now") { Waits(state, handlers, actions) }
                page == DayPages.RUNNING -> Frame("Going on", onBack) { Running(state, live, actions) }
                page == DayPages.EARLIER -> Frame("Earlier today", onBack, line.earlier.summary) { Earlier(line, state, actions) }
                page == DayPages.TOMORROW -> Frame("Tomorrow", onBack) { line.tomorrow?.let { Tomorrow(it, actions) } }
                page == DayPages.ANYTIME -> Frame("Any time today", onBack) {
                    DayModel.untimed(line).forEach { u -> ItemRow(u.item, listOfNotNull(u.moment, DayModel.itemLine(u.item)).joinToString(" · "), actions) }
                }
                page.startsWith(DayPages.FREE) -> DayPages.freeOf(page, state)?.let { f ->
                    Frame(f.words.replaceFirstChar(Char::uppercase), onBack, "${f.from.format(HM)} to ${f.to.format(HM)}") { Free(f, state, actions) }
                } ?: Nothing(state)
                page.startsWith(DayPages.EVENT) -> Event(page.removePrefix(DayPages.EVENT), state.event?.title.orEmpty(), null, state, actions, onBack)
                page.startsWith(DayPages.BLOCK) -> Block(DayPages.blocksOf(page, state), state, actions, onBack)
                else -> Nothing(state)
            }
            if (around && line != null && page != DayPages.NEEDS) Around(line, page, state, actions)
        }
    }
}

/** Under a page nobody picked: what could go in the day's free time, and what Dana told. */
@Composable
private fun Around(line: TodayLine, page: String?, state: DayState, actions: DayActions) = Column(Modifier.padding(horizontal = 8.dp), verticalArrangement = Arrangement.spacedBy(4.dp)) {
    val free = DayModel.track(line, state.now).free.filter { it.fits.isNotEmpty() && DayPages.FREE + it.from != page }
    if (free.isNotEmpty()) Label("Could go in your free time")
    free.forEach { f -> Fits(f, state, actions) }
    line.know?.let { k ->
        Label("New from Dana")
        k.titles.forEach { NowRowLayout(title = it, supporting = null, lines = 2, dense = true, leading = { IconCircle(Icons.Outlined.Info, circuitColors.accent) }, onClick = { actions.openKnow(k) }) }
    }
}

/** What could go in [f], each put there with one tap. */
@Composable
private fun Fits(f: FreeTime, state: DayState, actions: DayActions, items: List<LineItem> = f.fits) {
    val at = remember(f, state.now) { DayModel.placeAt(f, state.now) }
    if (at != null) items.forEach { i ->
        key(i.ref?.id ?: i.title) {
            ItemRow(i, i.note, actions, trailing = if (i.ref?.type == "task") ({ TextAction("At ${at.format(HM)}", circuitColors.accent, spoken = "${i.title}: at ${at.format(HM)}") { actions.place(i, at) } }) else null)
        }
    }
}

@Composable
private fun Frame(title: String?, onBack: (() -> Unit)?, supporting: String? = null, content: @Composable ColumnScope.() -> Unit) {
    if (title != null) PageHeader(title, onBack, supporting = supporting?.takeIf { it.isNotBlank() }, titleLines = 2)
    Column(Modifier.fillMaxWidth().padding(start = 8.dp, end = 8.dp, top = if (title == null) 8.dp else 4.dp), verticalArrangement = Arrangement.spacedBy(4.dp), content = content)
}

/** Nothing to do and nothing to come: Dana, and one line. */
@Composable
private fun Nothing(state: DayState) {
    val c = circuitColors
    Column(Modifier.fillMaxWidth().padding(top = 96.dp, start = 24.dp, end = 24.dp), horizontalAlignment = Alignment.CenterHorizontally) {
        DanaFigure(MaterialTheme.colorScheme.surfaceContainerHighest, c.accent, size = 96.dp)
        Text(
            if (state.line == null) (if (state.failed) "Can't reach your server." else "Looking…") else "Nothing needs you right now.",
            style = DayText.plain, color = c.inkSoft, textAlign = TextAlign.Center, modifier = Modifier.padding(top = 20.dp)
        )
    }
}

/** A quiet label over a part of a page. */
@Composable
private fun Label(text: String) = Text(
    text, style = DayText.small, color = circuitColors.inkSoft, modifier = Modifier.padding(start = 12.dp, end = 12.dp, top = 16.dp, bottom = 4.dp).semantics { heading() }
)

@Composable
private fun itemIcon(i: LineItem): ImageVector = when (i.kind) {
    "event" -> Icons.Outlined.Event
    "leave" -> Icons.Outlined.Schedule
    else -> Icons.Outlined.Notifications
}

@Composable
private fun ItemRow(i: LineItem, supporting: String?, actions: DayActions, trailing: (@Composable () -> Unit)? = null) {
    NowRowLayout(
        title = i.title, supporting = supporting, lines = 2, leading = { IconCircle(itemIcon(i), circuitColors.accent) }, trailing = trailing, dense = true,
        onClick = i.ref?.takeIf(DayModel::opens)?.let { r -> { actions.openRef(i.title, r, null) } }
    )
}

// --- What needs the owner ----------------------------------------------------------------------------

/** What asks now: approvals whole, then the first card open with its buttons, and after this, the rest. Answered, the next one opens. */
@Composable
private fun Needs(state: DayState, handlers: NowHandlers, live: LiveHandlers, actions: DayActions) {
    val cards = state.cards ?: DayCards(emptyList(), emptyList(), emptyList(), emptyList(), emptyList())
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
                maxWidth = 640.dp,
                refusal = state.heldPaused ?: state.heldRefusals[call.id]
            )
        }
    }
    state.live.filter { it.waiting }.forEach { r -> key("l" + r.id) { LiveWaitingRow(r, live) } }
    cards.approvals.forEach { item ->
        key(item.id) { DayCard(item, state.drafts[item.id], open = true, handlers, Modifier.riseIn(item.id in fresh)) }
    }
    // The one tapped on takes the first's place; the first is open until then.
    val chosen = cards.cards.firstOrNull { it.id == state.pick } ?: cards.cards.firstOrNull()
    chosen?.let { item -> key(item.id) { if (item.loops.isNotEmpty()) People(item, DayModel.asking(state.line, item), actions) else DayCard(item, state.drafts[item.id], open = true, handlers, Modifier.riseIn(item.id in fresh), holds = DayModel.holds(state.line, item.id)) } }
    val after = cards.cards.filter { it !== chosen }
    if (after.isNotEmpty()) Label("After this")
    after.forEach { item ->
        key(item.id) {
            DayCard(
                item, state.drafts[item.id], open = false, handlers, Modifier.riseIn(item.id in fresh), holds = DayModel.holds(state.line, item.id),
                onToggle = { handlers.open(item) }
            )
        }
    }
}

/** Who waits, by person: [loops] of the card, the others one tap away. */
@Composable
private fun People(item: NowItem, loops: List<Loop>, actions: DayActions) = WaitingOnDay(loops, more = loops.size < item.loops.size, actions.waiting)

/** The cards that stopped asking, and the quieter suggestions. */
@Composable
private fun Waits(state: DayState, handlers: NowHandlers, actions: DayActions) {
    val cards = state.cards ?: return
    cards.rest.forEach { item ->
        key(item.id) { if (item.loops.isNotEmpty() && item.id == state.pick) People(item, item.loops, actions) else DayCard(item, state.drafts[item.id], open = item.id == state.pick, handlers, onToggle = { handlers.open(item) }) }
    }
    cards.quiet.forEach { q -> key(q.id) { QuietRow(q, actions) } }
}

/** A quieter suggestion: what it is, where from, and its two answers. */
@Composable
private fun QuietRow(q: QuietEntry, actions: DayActions) {
    val c = circuitColors
    Column(Modifier.fillMaxWidth()) {
        NowRowLayout(title = q.title, supporting = q.source.ifBlank { null }, lines = 2)
        Row(Modifier.padding(start = 4.dp, bottom = 4.dp)) {
            q.primary?.let { p -> TextAction(p.label, c.accent) { actions.quietAct(q, p) } }
            q.secondary.firstOrNull()?.let { s -> TextAction(s.label, c.inkSoft) { actions.quietAct(q, s) } }
        }
    }
}

// --- The day's times ---------------------------------------------------------------------------------

/** Free time: what could go in it, each put there with one tap. */
@Composable
private fun Free(f: FreeTime, state: DayState, actions: DayActions) {
    val c = circuitColors
    val at = remember(f, state.now) { DayModel.placeAt(f, state.now) }
    // Each suggestion stands in one free time only; one without any offers the others' too.
    val items = f.fits.ifEmpty { state.line?.let { DayModel.track(it, state.now).free }.orEmpty().flatMap { it.fits } }
    if (items.isNotEmpty() && at != null) {
        Label("Could go here")
        Fits(f, state, actions, items)
    } else Text("Nothing planned.", style = DayText.plain, color = c.inkSoft, modifier = Modifier.padding(horizontal = 12.dp, vertical = 12.dp))
    state.line?.someday?.let { s -> Box(Modifier.padding(start = 4.dp, top = 4.dp)) { TextAction(DayModel.somedayWords(s.count), c.accent) { actions.openReminders() } } }
}

@Composable
private fun Block(blocks: List<TrackBlock>, state: DayState, actions: DayActions, onBack: (() -> Unit)?) {
    val b = blocks.firstOrNull()
    when {
        b == null -> Nothing(state)
        blocks.size > 1 -> Frame(b.label ?: b.start.format(HM), onBack, if (b.label != null) "About ${b.start.format(HM)}" else null) {
            blocks.forEach { i -> ItemRow(LineItem(i.title, i.kind, i.ref, i.note), i.note, actions) }
        }
        b.ref?.type == "event" && b.kind == "event" -> Event(b.ref.id, b.title, b, state, actions, onBack)
        else -> Trip(b, state, actions, onBack)
    }
}

/** Where and when, and the way there. */
@Composable
private fun Event(id: String, title: String, block: TrackBlock?, state: DayState, actions: DayActions, onBack: (() -> Unit)?) {
    LaunchedEffect(id) { actions.loadEvent(id, title) }
    val open = state.event?.takeIf { it.id == id }
    val e = open?.event
    val whenWords = e?.let { DayModel.eventWhen(it, state.now.toLocalDate()) } ?: block?.let(DayModel::blockWhen)
    val place = e?.location ?: block?.note
    Frame(e?.title ?: title.ifBlank { open?.title.orEmpty() }, onBack) {
        whenWords?.let { Fact(Icons.Outlined.Schedule, it) }
        place?.takeIf { it.isNotBlank() }?.let { Fact(Icons.Outlined.Place, it) }
        if (whenWords == null) Text(
            if (open?.failed == true) "Your calendar couldn't be read." else "Looking…", style = DayText.plain, color = circuitColors.inkSoft, modifier = Modifier.padding(12.dp)
        )
        val way = state.line?.let { l -> DayModel.track(l, state.now).blocks.firstOrNull { it.kind == "trip" && it.ref?.id == id } }
        way?.let { Fact(Icons.Outlined.Schedule, "Leave at ${it.start.format(HM)}" + it.note?.let { n -> ", $n" }.orEmpty()) }
        PageActions(place?.takeIf { DayModel.isAddress(it) }, e?.title ?: title, actions)
    }
}

/** The way somewhere, with the trains an add-on knows of. */
@Composable
private fun Trip(b: TrackBlock, state: DayState, actions: DayActions, onBack: (() -> Unit)?) {
    Frame(b.title, onBack) {
        Fact(Icons.Outlined.Schedule, DayModel.blockWhen(b))
        b.note?.let { Fact(if (b.kind == "train") Icons.Outlined.Train else Icons.Outlined.Place, it) }
        val trains = state.trains.mapNotNull { g -> DayModel.glanceAt(g)?.let { at -> at to g } }.filter { it.first.isAfter(state.now) }.take(4)
        if (trains.isNotEmpty() && (b.key == WAY_HOME || b.kind == "trip" || b.kind == "train")) {
            Label("Next trains")
            trains.forEach { (_, g) -> NowRowLayout(title = g.title, supporting = listOf(g.text, g.note).filter { it.isNotBlank() }.joinToString(" · "), leading = { IconCircle(Icons.Outlined.Train, circuitColors.accent) }, dense = true) }
        }
        b.open?.let { path -> Box(Modifier.padding(start = 4.dp)) { TextAction(if (b.kind == "train") "Open Trains" else "Open", circuitColors.accent) { actions.openPath(path) } } }
        b.ref?.takeIf { it.type == "event" }?.let { r -> Box(Modifier.padding(start = 4.dp)) { TextAction("Open the event", circuitColors.accent) { actions.openRef(b.title, r, null) } } }
    }
}

/** One fact of a page: an icon and words, at the page's main size. */
@Composable
private fun Fact(icon: ImageVector, text: String) = Row(Modifier.fillMaxWidth().padding(horizontal = 12.dp, vertical = 8.dp)) {
    Icon(icon, contentDescription = null, tint = circuitColors.accent, modifier = Modifier.padding(top = 2.dp).size(22.dp))
    Text(
        text, style = DayText.plain.copy(textDirection = TextDirection.Content, textAlign = TextAlign.Left), color = circuitColors.ink, modifier = Modifier.weight(1f).padding(start = 14.dp)
    )
}

@OptIn(ExperimentalLayoutApi::class)
@Composable
private fun PageActions(address: String?, title: String, actions: DayActions) = FlowRow(Modifier.padding(start = 4.dp, top = 4.dp)) {
    if (address != null) TextAction("Directions", circuitColors.accent) { actions.directions(address) }
    TextAction("Ask Dana about it", circuitColors.accent) { actions.ask(title) }
}

@Composable
private fun Tomorrow(t: LineTomorrow, actions: DayActions) {
    t.items.forEachIndexed { i, item ->
        key("t$i${item.title}") { ItemRow(item, listOfNotNull(item.time, DayModel.tomorrowLine(item)).joinToString(" · ").ifEmpty { null }, actions) }
    }
    val more = t.count - t.items.size
    if (more > 0) Box(Modifier.padding(start = 4.dp)) { TextAction("$more more", circuitColors.accent) { actions.openReminders() } }
}

// --- What goes on, what was ---------------------------------------------------------------------------

@Composable
private fun Running(state: DayState, live: LiveHandlers, actions: DayActions) {
    state.live.filterNot { it.waiting }.forEach { r -> key("l" + r.id) { LiveRow(r, live) } }
    state.jobs?.rows.orEmpty().forEach { j ->
        key("j" + j.id) {
            NowRowLayout(
                title = j.title, supporting = j.state.ifBlank { null },
                leading = { JobLead(needs = j.chip.kind == JobTone.NEEDS) },
                trailing = { JobChipView(j.chip) },
                onClickLabel = "Open the job", onClick = { actions.openJob(j.id) }, dense = true
            )
        }
    }
    state.jobs?.more?.let { Box(Modifier.padding(start = 4.dp)) { TextAction(it, circuitColors.accent, onClick = actions.allJobs) } }
}

/** The day so far, oldest first: every entry with its note and its way back. */
@Composable
private fun Earlier(line: TodayLine, state: DayState, actions: DayActions) = Column(Modifier.padding(horizontal = 8.dp)) {
    val c = circuitColors
    line.earlier.entries.forEachIndexed { i, e ->
        key("e$i${e.time}${e.title}") {
            val first = i == 0
            val last = i == line.earlier.entries.lastIndex
            if (e.noticed) Noticed(e, state, actions, first, last)
            else LineRow(e.time, LineNodeKind.PAST, first = first, last = last) {
                LineContent(
                    e.title, supporting = DayModel.entryLine(e), past = true,
                    titleColor = if (e.failed) MaterialTheme.colorScheme.error else c.ink,
                    onClick = e.ref?.takeIf(DayModel::opens)?.let { r -> { actions.openRef(e.title, r, DayPages.EARLIER) } },
                    trailing = (e.undo?.label ?: e.act?.label)?.takeIf { e.back !in state.undoing }?.let { label -> { TextAction(label, c.accent) { actions.undo(e) } } }
                )
            }
        }
    }
}

/** Something Dana noticed: a line like the others; opened, all it says, its answers and where it leads. */
@OptIn(ExperimentalLayoutApi::class)
@Composable
private fun Noticed(e: PastEntry, state: DayState, actions: DayActions, first: Boolean, last: Boolean) {
    var open by rememberSaveable { mutableStateOf(false) }
    val c = circuitColors
    val path = e.open?.takeIf { LiveActivities.inApp(it) != null }
    LineRow(e.time, LineNodeKind.PAST, first = first, last = last) {
        LineContent(
            e.title, supporting = DayModel.entryLine(e), past = true,
            supportingLines = if (open) Int.MAX_VALUE else 2, titleLines = if (open) Int.MAX_VALUE else 2,
            onClickLabel = if (open) "Close" else "Open",
            onClick = { open = !open },
            modifier = Modifier.semantics { stateDescription = if (open) "Open" else "Closed" }
        )
        if (open) {
            if (path != null) Row(
                Modifier.fillMaxWidth().clip(RoundedCornerShape(12.dp)).clickable(role = Role.Button, onClickLabel = "Open") { actions.openPath(path) }.heightIn(min = 48.dp),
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
