package io.github.ronganam.dana.ui.screens.day

import androidx.compose.ui.platform.LocalWindowInfo
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.draw.clipToBounds
import androidx.compose.foundation.layout.wrapContentHeight
import androidx.compose.foundation.layout.isImeVisible
import androidx.compose.foundation.layout.ExperimentalLayoutApi
import androidx.compose.animation.core.animateDpAsState
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.BoxWithConstraints
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.WindowInsets
import androidx.compose.foundation.layout.asPaddingValues
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.statusBars
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.BasicText
import androidx.compose.foundation.text.TextAutoSize
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.outlined.KeyboardArrowRight
import androidx.compose.material.icons.outlined.Bolt
import androidx.compose.material.icons.outlined.CalendarMonth
import androidx.compose.material.icons.outlined.Circle
import androidx.compose.material.icons.outlined.HourglassEmpty
import androidx.compose.material.icons.outlined.History
import androidx.compose.material.icons.outlined.Info
import androidx.compose.material.icons.outlined.Inventory2
import androidx.compose.material.icons.outlined.Lightbulb
import androidx.compose.material.icons.outlined.PriorityHigh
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
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.graphicsLayer
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.semantics.LiveRegionMode
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.semantics.clearAndSetSemantics
import androidx.compose.ui.semantics.heading
import androidx.compose.ui.semantics.liveRegion
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.text.style.TextDirection
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import io.github.ronganam.dana.data.chat.ApprovalReading
import io.github.ronganam.dana.data.connector.HeldCall
import io.github.ronganam.dana.data.connector.HeldRefusal
import io.github.ronganam.dana.data.jobs.NowJobs
import io.github.ronganam.dana.data.models.DayMoment
import io.github.ronganam.dana.data.models.FreeTime
import io.github.ronganam.dana.data.models.LineItem
import io.github.ronganam.dana.data.models.LineKnow
import io.github.ronganam.dana.data.models.LineIdeas
import io.github.ronganam.dana.data.models.NowAction
import io.github.ronganam.dana.data.models.NowGlance
import io.github.ronganam.dana.data.models.NowRef
import io.github.ronganam.dana.data.models.PastEntry
import io.github.ronganam.dana.data.models.QuietEntry
import io.github.ronganam.dana.data.models.TodayLine
import io.github.ronganam.dana.ui.components.isolate
import io.github.ronganam.dana.ui.screens.now.ItemDraft
import io.github.ronganam.dana.ui.screens.now.NowLiveRow
import io.github.ronganam.dana.ui.screens.now.NowModel
import io.github.ronganam.dana.ui.theme.ThemeSettings
import io.github.ronganam.dana.ui.screens.ideas.IdeaModel
import io.github.ronganam.dana.ui.theme.Tone
import io.github.ronganam.dana.ui.theme.circuitColors
import io.github.ronganam.dana.ui.viewmodels.HeldController
import io.github.ronganam.dana.ui.viewmodels.OpenEvent
import java.time.LocalDateTime

/** Everything the Day shows, read once by the destination ([line] and [cards] null until the first answer). */
class DayState(
    val line: TodayLine?,
    val cards: DayCards?,
    /** How many things need the owner: the same number as in the shade and on the watch. */
    val needs: Int,
    /** Who waits, first letters for the row's circles (a blank one: not a person). */
    val waiting: List<String>,
    val moment: DayMoment,
    /** What Dana suggests, without what was just answered. */
    val ideas: LineIdeas,
    /** Running live activities (waiting first). */
    val live: List<NowLiveRow>,
    /** The jobs Dana is on (at most five). */
    val jobs: NowJobs?,
    val glances: List<NowGlance>,
    val drafts: Map<String, ItemDraft>,
    /** The page or the card the owner opened; null: none. */
    val pick: String?,
    /** The event a page shows, as far as it is loaded. */
    val event: OpenEvent?,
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
) {
    /** Everything that asks, the live activities that wait among them. */
    val asks: Boolean get() = needs > 0 || (cards?.asks ?: 0) > 0 || live.any { it.waiting }
    /** The next train an add-on knows of (server docs/day.md, "Glances"). */
    val trains: List<NowGlance> get() = glances.filter { it.icon.startsWith("train") }
}

/** What the Day does besides its cards and live rows. */
class DayActions(
    val refresh: () -> Unit,
    /** One of the Day's pages ([DayPages]). */
    val page: (String) -> Unit = {},
    val openBriefing: () -> Unit = {},
    /** Something of the day tapped: where it lives. [from]: what on the Day it was opened from. */
    val openRef: (title: String, NowRef, from: String?) -> Unit = { _, _, _ -> },
    /** An entry's Undo / "Not done". */
    val undo: (PastEntry) -> Unit = {},
    /** One of the answers of something Dana noticed. */
    val answer: (PastEntry.Act) -> Unit = {},
    /** A path inside Dana an entry leads to ("/money"). */
    val openPath: (String) -> Unit = {},
    /** What Dana told, opened: seen from now on. */
    val openKnow: (LineKnow) -> Unit = {},
    /** Who waits, by person. */
    val waiting: io.github.ronganam.dana.ui.screens.loops.WaitingUi = io.github.ronganam.dana.ui.screens.loops.WaitingUi(),
    val quietAct: (QuietEntry, NowAction) -> Unit = { _, _ -> },
    val openReminders: () -> Unit = {},
    val openJob: (String) -> Unit = {},
    val allJobs: () -> Unit = {},
    /** Read an event's details for its page. */
    val loadEvent: (id: String, title: String) -> Unit = { _, _ -> },
    /** The way to a place, in the phone's maps. */
    val directions: (String) -> Unit = {},
    /** Put a reminder without a time into free time. */
    val place: (LineItem, LocalDateTime) -> Unit = { _, _ -> },
    /** The conversation with Dana, about [String]. */
    val ask: (String) -> Unit = {},
    /** A held call's yes, with its card's proof it was read. */
    val approveHeld: (HeldCall, ApprovalReading.Read) -> Unit = { _, _ -> },
    /** A held call's no. */
    val denyHeld: (HeldCall) -> Unit = {}
)

/** The margin of the Day's words. */
private val EDGE = 20.dp

// --- The scene and the sentence -------------------------------------------------------------------

/**
 * The top of the Day: the scene of the moment with its one sentence, up to the top of the screen. A tap opens what the
 * sentence is about. [wide]: over both panes.
 */
@OptIn(ExperimentalLayoutApi::class)
@Composable
fun DayHero(state: DayState, wide: Boolean, onOpen: (() -> Unit)?, modifier: Modifier = Modifier) {
    val tone = ThemeSettings.tone
    val colors = tone.colors
    val top = WindowInsets.statusBars.asPaddingValues().calculateTopPadding()
    val m = state.moment
    val at = state.updatedAt
    val stale = if (state.line != null && state.failed && at != null) NowModel.updatedAgo(at, System.currentTimeMillis()) else null
    // The keyboard takes half the screen: the scene gives the panes its room.
    val low = wide && WindowInsets.isImeVisible
    // Larger words take more of it.
    val full = (if (wide) 214.dp else 208.dp) + 90.dp * (LocalDensity.current.fontScale - 1f).coerceIn(0f, 1f)
    val height by animateDpAsState(if (low) 84.dp else full, label = "hero")
    BoxWithConstraints(
        modifier.fillMaxWidth().height(top + height).clipToBounds()
            .then(if (onOpen != null) Modifier.clickable(role = Role.Button, onClickLabel = "Open", onClick = onOpen) else Modifier)
    ) {
        val width = maxWidth
        DayScene(m.scene, colors, Modifier.fillMaxWidth().wrapContentHeight(Alignment.Top, unbounded = true).height(top + full).clearAndSetSemantics {})
        Column(Modifier.padding(start = if (wide) 28.dp else EDGE, end = EDGE, top = top + 12.dp).semantics(mergeDescendants = true) {}) {
            Text(
                listOfNotNull(DayModel.dateWords(state.line, state.now.toLocalDate()), stale).joinToString(" · "),
                style = DayText.small, color = colors.onSky, maxLines = 1, overflow = TextOverflow.Ellipsis
            )
            BasicText(
                m.title, style = DayText.big.copy(color = colors.onSky, textAlign = TextAlign.Left), maxLines = if (width < 480.dp) 2 else 1,
                overflow = TextOverflow.Ellipsis, autoSize = TextAutoSize.StepBased(minFontSize = 24.sp, maxFontSize = 36.sp, stepSize = 2.sp),
                modifier = Modifier.width(if (wide) width * 0.62f else width - EDGE * 2).heightIn(max = 80.dp).semantics { heading(); liveRegion = LiveRegionMode.Polite }
            )
            if (m.text.isNotBlank() && !low) Text(
                m.text, style = DayText.plain.copy(textDirection = TextDirection.Content, textAlign = TextAlign.Left), color = colors.onSky, maxLines = 1, overflow = TextOverflow.Ellipsis,
                modifier = Modifier.padding(top = 2.dp).width(if (wide) width * 0.6f else (width - EDGE * 2).coerceAtMost(380.dp))
            )
        }
    }
}

// --- The day ---------------------------------------------------------------------------------------

/**
 * The Day (server docs/day.md, "On screen"): the moment's sentence, what needs the owner in one row, the rest of the
 * day true to scale, and below it a few quiet rows for everything else, each opening its page. [hero]: with the scene
 * on top (folded; unfolded it is over both panes). [selected]: the page the pane beside shows.
 */
@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun DayPane(state: DayState, actions: DayActions, hero: Boolean, selected: String?) {
    val pull = rememberPullToRefreshState()
    var pullRefreshing by remember { mutableStateOf(false) }
    LaunchedEffect(state.loading) { if (!state.loading) pullRefreshing = false }
    val scroll = rememberScrollState()

    PullToRefreshBox(
        isRefreshing = pullRefreshing, onRefresh = { pullRefreshing = true; actions.refresh() }, state = pull, modifier = Modifier.fillMaxSize(),
        indicator = {
            PullToRefreshDefaults.Indicator(
                state = pull, isRefreshing = pullRefreshing, modifier = Modifier.align(Alignment.TopCenter).padding(top = if (hero) 40.dp else 0.dp),
                containerColor = MaterialTheme.colorScheme.surfaceContainerHigh, color = MaterialTheme.colorScheme.primary
            )
        }
    ) {
        Box(Modifier.fillMaxSize()) {
            // The day's scale is the screen's, whatever covers part of it (the keyboard) or stands over it.
            val room = with(LocalDensity.current) { LocalWindowInfo.current.containerSize.height.toDp().value } - 76f
            Column(Modifier.fillMaxSize().verticalScroll(scroll).padding(bottom = 16.dp)) {
                if (hero) DayHero(state, wide = false, onOpen = DayPages.ofMoment(state)?.let { p -> { actions.page(p) } }, Modifier.graphicsLayer { translationY = scroll.value * 0.4f })
                Column(Modifier.fillMaxWidth().background(MaterialTheme.colorScheme.background).padding(horizontal = 16.dp).padding(top = 16.dp)) {
                    val line = state.line
                    if (line == null) Text(
                        if (state.failed) "Can't reach Dana. Pull to try again." else "Looking…", style = DayText.plain, color = circuitColors.inkSoft,
                        modifier = Modifier.padding(horizontal = 4.dp, vertical = 12.dp)
                    ) else {
                        if (state.asks) NeedsRow(state, selected == DayPages.NEEDS) { actions.page(DayPages.NEEDS) }
                        val ideas = state.ideas.items.isNotEmpty()
                        if (ideas) IdeasRow(state.ideas, selected == DayPages.IDEAS, Modifier.padding(top = if (state.asks) 8.dp else 0.dp)) { actions.page(DayPages.IDEAS) }
                        DayBody(line, state, actions, selected, roomLeft = room - 250f - (if (state.asks) 88f else 0f) - (if (ideas) 72f else 0f) - 92f, compact = !hero || with(LocalDensity.current) { LocalWindowInfo.current.containerSize.width.toDp() } < 480.dp)
                    }
                }
            }
            if (hero) StatusStrip { scroll.value }
        }
    }
}

/** Behind the status bar once the scene has scrolled away, in its sky, so the clock is read as over it. */
@Composable
private fun StatusStrip(scrolled: () -> Int) {
    val top = WindowInsets.statusBars.asPaddingValues().calculateTopPadding()
    Box(
        Modifier.fillMaxWidth().height(top).graphicsLayer { alpha = ((scrolled() - 150.dp.toPx()) / 30.dp.toPx()).coerceIn(0f, 1f) }
            .background(ThemeSettings.tone.colors.sky)
    )
}

@Composable
private fun DayBody(line: TodayLine, state: DayState, actions: DayActions, selected: String?, roomLeft: Float, compact: Boolean) {
    val c = circuitColors
    val track = remember(line, state.now.toLocalDate()) { DayModel.track(line, state.now) }
    if (!track.today) Text("Tomorrow", style = DayText.main, color = c.ink, modifier = Modifier.padding(start = 4.dp, top = 12.dp).semantics { heading() })
    DayTrackView(
        track, state.now, TrackLayout.perHour(track, roomLeft), solid = state.moment.block, selected = selected, train = state.trains.isNotEmpty(), compact = compact,
        onBlock = { e ->
            val ref = e.first.ref
            // An event and a way have a page of their own, and so have several things at once; anything else opens where it lives.
            if (e.blocks.size > 1 || ref == null || ref.type == "event" || !DayModel.opens(ref)) actions.page(DayPages.BLOCK + e.key)
            else actions.openRef(e.first.title, ref, DayPages.BLOCK + e.key)
        },
        onFree = { f: FreeTime -> actions.page(DayPages.FREE + f.from) },
        modifier = Modifier.padding(top = 12.dp)
    )
    if (!line.calendarOk) Text("Your calendar couldn't be read.", style = DayText.small, color = c.inkSoft, modifier = Modifier.padding(start = 4.dp, top = 8.dp))
    Rest(line, state, track.today, actions, selected)
}

/** What needs the owner, first and in one row: how many, who, and the way in. */
@Composable
private fun NeedsRow(state: DayState, selected: Boolean, onClick: () -> Unit) {
    val c = circuitColors
    val scheme = MaterialTheme.colorScheme
    val n = state.needs.coerceAtLeast(1)
    Row(
        Modifier.fillMaxWidth().clip(RoundedCornerShape(24.dp)).background(scheme.surfaceContainerHighest)
            .clickable(role = Role.Button, onClickLabel = "Open", onClick = onClick).heightIn(min = 72.dp).padding(start = 20.dp, end = 12.dp, top = 8.dp, bottom = 8.dp)
            .semantics { liveRegion = LiveRegionMode.Polite },
        verticalAlignment = Alignment.CenterVertically
    ) {
        Column(Modifier.weight(1f)) {
            Text(DayModel.needWords(n), style = DayText.main, color = c.ink, maxLines = 1, overflow = TextOverflow.Ellipsis)
            val first = DayModel.needsLine(state.line, state.cards)
            if (first.isNotBlank()) Text(
                first, style = DayText.small.copy(textDirection = TextDirection.Content, textAlign = TextAlign.Left), color = c.inkSoft, maxLines = 1, overflow = TextOverflow.Ellipsis, modifier = Modifier.fillMaxWidth()
            )
        }
        Row(Modifier.padding(horizontal = 8.dp).clearAndSetSemantics {}, horizontalArrangement = Arrangement.spacedBy((-6).dp)) {
            state.waiting.take(3).forEach { who ->
                Box(Modifier.size(36.dp).clip(CircleShape).background(scheme.surfaceContainerHighest).padding(2.dp).clip(CircleShape).background(scheme.background), contentAlignment = Alignment.Center) {
                    if (who.isBlank()) Icon(Icons.Outlined.PriorityHigh, contentDescription = null, tint = c.inkSoft, modifier = Modifier.size(18.dp))
                    else Text(who, style = DayText.small.copy(fontWeight = FontWeight.Bold), color = c.ink)
                }
            }
        }
        Icon(Icons.AutoMirrored.Outlined.KeyboardArrowRight, contentDescription = null, tint = if (selected) c.accent else c.inkSoft, modifier = Modifier.size(24.dp))
    }
}

/** What Dana suggests, in one row: the first one's words, and how many more. Quieter than what needs the owner: it can wait. */
@Composable
private fun IdeasRow(ideas: LineIdeas, selected: Boolean, modifier: Modifier, onClick: () -> Unit) {
    val c = circuitColors
    val first = ideas.items.first()
    Row(
        modifier.fillMaxWidth().clip(RoundedCornerShape(24.dp)).background(if (selected) MaterialTheme.colorScheme.surfaceContainerHighest else MaterialTheme.colorScheme.surfaceContainerLow)
            .clickable(role = Role.Button, onClickLabel = "Open", onClick = onClick).heightIn(min = 64.dp).padding(start = 16.dp, end = 12.dp, top = 8.dp, bottom = 8.dp),
        verticalAlignment = Alignment.CenterVertically
    ) {
        Icon(Icons.Outlined.Lightbulb, contentDescription = null, tint = c.accent, modifier = Modifier.size(24.dp))
        Column(Modifier.weight(1f).padding(start = 12.dp)) {
            Text(
                first.title, style = DayText.small.copy(fontWeight = FontWeight.SemiBold, textDirection = TextDirection.Content, textAlign = TextAlign.Left), color = c.ink,
                maxLines = 1, overflow = TextOverflow.Ellipsis, modifier = Modifier.fillMaxWidth()
            )
            Row(verticalAlignment = Alignment.CenterVertically) {
                Text(
                    listOfNotNull("Dana suggests", IdeaModel.more(ideas.count)).joinToString(" · "),
                    style = DayText.small, color = c.inkSoft, maxLines = 1, overflow = TextOverflow.Ellipsis
                )
                if (ideas.new > 0) Box(Modifier.padding(start = 8.dp).size(8.dp).clip(CircleShape).background(c.accent).semantics { contentDescription = "New" })
            }
        }
        Icon(Icons.AutoMirrored.Outlined.KeyboardArrowRight, contentDescription = null, tint = if (selected) c.accent else c.inkSoft, modifier = Modifier.size(24.dp))
    }
}

/** Everything that is not a time and asks for nothing: one quiet line each, in one group. */
@Composable
private fun Rest(line: TodayLine, state: DayState, today: Boolean, actions: DayActions, selected: String?) {
    @Composable
    fun row(icon: ImageVector, title: String, text: String?, page: String?, onClick: () -> Unit = { actions.page(page!!) }) =
        QuietLine(icon, title, text, page != null && page == selected, onClick)
    Column(
        Modifier.fillMaxWidth().padding(top = 16.dp).clip(RoundedCornerShape(24.dp)).background(MaterialTheme.colorScheme.surfaceContainerLow)
    ) {
        val running = state.live.filterNot { it.waiting }
        val jobs = state.jobs?.rows.orEmpty()
        if (running.size + jobs.size > 0) row(
            Icons.Outlined.Bolt, if (running.size + jobs.size == 1) "Going on" else "${running.size + jobs.size} going on",
            (running.map { it.title } + jobs.map { it.title }).joinToString(", ") { isolate(it) }, DayPages.RUNNING
        )
        val untimed = DayModel.untimed(line)
        if (untimed.isNotEmpty()) row(Icons.Outlined.Circle, "Any time today", untimed.joinToString(", ") { isolate(it.item.title) }, DayPages.ANYTIME)
        line.briefing?.let { b -> row(Icons.Outlined.WbSunny, "This morning", b.headline, null) { actions.openBriefing() } }
        line.know?.let { k -> row(Icons.Outlined.Info, "${k.count} new from Dana", k.titles.joinToString(", ") { isolate(it) }, null) { actions.openKnow(k) } }
        val cards = state.cards
        if (cards != null && cards.waits > 0) row(Icons.Outlined.HourglassEmpty, DayModel.waitWords(cards.waits), (cards.rest.map { it.title } + cards.quiet.map { it.title }).joinToString(", ") { isolate(it) }, DayPages.WAIT)
        line.tomorrow?.takeIf { today }?.let { t -> row(Icons.Outlined.CalendarMonth, "Tomorrow", DayModel.tomorrowSummary(t.first, t.count), DayPages.TOMORROW) }
        if (line.earlier.entries.isNotEmpty()) row(Icons.Outlined.History, "Earlier", line.earlier.summary, DayPages.EARLIER)
        line.someday?.let { s -> row(Icons.Outlined.Inventory2, "Without a time", DayModel.somedayLine(s), null) { actions.openReminders() } }
    }
}

@Composable
private fun QuietLine(icon: ImageVector, title: String, text: String?, selected: Boolean, onClick: () -> Unit) {
    val c = circuitColors
    Row(
        Modifier.fillMaxWidth().then(if (selected) Modifier.background(MaterialTheme.colorScheme.surfaceContainerHighest) else Modifier)
            .clickable(role = Role.Button, onClickLabel = "Open", onClick = onClick).heightIn(min = 48.dp).padding(horizontal = 16.dp, vertical = 6.dp),
        verticalAlignment = Alignment.CenterVertically
    ) {
        Icon(icon, contentDescription = null, tint = c.accent, modifier = Modifier.size(20.dp))
        Spacer(Modifier.width(12.dp))
        Text(title, style = DayText.small.copy(fontWeight = FontWeight.SemiBold), color = c.ink, maxLines = 1)
        if (!text.isNullOrBlank()) Text(
            text, style = DayText.small.copy(textDirection = TextDirection.Content, textAlign = TextAlign.Left), color = c.inkSoft, maxLines = 1, overflow = TextOverflow.Ellipsis,
            modifier = Modifier.weight(1f).padding(start = 10.dp)
        )
    }
}

/** The scene's sky is dark in some tones: whether the status bar's icons are dark on it. */
internal fun heroIsLight(tone: Tone = ThemeSettings.tone): Boolean = tone.colors.lightSky
