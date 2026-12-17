package io.github.ronganam.dana.ui.screens.now

import androidx.compose.animation.animateContentSize
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.outlined.Mic
import androidx.compose.material.icons.outlined.WbSunny
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.material3.pulltorefresh.PullToRefreshBox
import androidx.compose.material3.pulltorefresh.PullToRefreshDefaults
import androidx.compose.material3.pulltorefresh.rememberPullToRefreshState
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.semantics.heading
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.style.TextDirection
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import io.github.ronganam.dana.data.models.NowItem
import io.github.ronganam.dana.data.models.NowPayload
import io.github.ronganam.dana.data.models.QuietEntry
import io.github.ronganam.dana.ui.components.arrive
import io.github.ronganam.dana.ui.components.circuit.HeaderSlot
import io.github.ronganam.dana.ui.components.circuit.SectionHeader
import io.github.ronganam.dana.ui.components.circuit.groupItemShape
import io.github.ronganam.dana.ui.components.riseIn
import io.github.ronganam.dana.ui.theme.PlaceTitle
import io.github.ronganam.dana.ui.theme.circuitColors
import java.time.LocalDateTime
import java.time.format.DateTimeFormatter
import java.util.Locale

/** Everything the Now list needs, read once by the destination. */
class NowListState(
    val payload: NowPayload?,
    val items: List<NowItem>,
    /** Running live activities (waiting first). */
    val live: List<NowLiveRow>,
    val quiet: List<QuietEntry>,
    val quietTotal: Int,
    val drafts: Map<String, ItemDraft>,
    /** The item open in the stage (its row is marked while the stage is beside the list). */
    val openId: String?,
    val loading: Boolean,
    val failed: Boolean,
    val now: LocalDateTime,
    /** When the shown answer came from the server (epoch ms; null = never). */
    val updatedAt: Long?,
    /** Reminders done today, newest first. */
    val done: List<DoneEntry>,
    /** What the owner took off Now (null until loaded). */
    val hidden: io.github.ronganam.dana.data.models.NowHidden? = null,
    /** The pinned home controls with the taps laid over them (null without Home Assistant). */
    val home: io.github.ronganam.dana.data.models.HomeControls? = null,
    /** Today's briefing (its headline), for the row that opens the Morning page. */
    val briefing: io.github.ronganam.dana.data.models.Briefing? = null,
    /** "Dana is on it": the active jobs (at most five), from `GET /api/jobs` loaded with Now. */
    val jobs: io.github.ronganam.dana.data.jobs.NowJobs? = null,
    /** A connected app's calls waiting for the user's OK (Now's `held`), first in Needs you. */
    val held: List<io.github.ronganam.dana.data.connector.HeldCall> = emptyList(),
    /** The held calls answered here, by id, while their outcome shows. */
    val heldAnswers: Map<String, io.github.ronganam.dana.ui.viewmodels.HeldController.Answer> = emptyMap(),
    /** Every connected app is paused: the held cards say so and offer only their no. */
    val heldPaused: io.github.ronganam.dana.data.connector.HeldRefusal? = null,
    /** A held card whose yes the server refused (`read_first`), by id: its sentence shows on it. */
    val heldRefusals: Map<String, io.github.ronganam.dana.data.connector.HeldRefusal> = emptyMap()
) {
    /** Dana's own setup checks, shown as one row at the end. */
    val setup: List<NowItem> get() = payload?.setup.orEmpty()
}

/** What the list does besides the cards. */
class NowListActions(
    val refresh: () -> Unit,
    /** Today's briefing row: the Morning page (a full page over the shell). */
    val openBriefing: () -> Unit = {},
    val quietAct: (QuietEntry) -> Unit,
    /** A timeline item tapped (it has a reminder behind it). */
    val openDay: (DayEntry) -> Unit,
    val openDone: (DoneEntry) -> Unit,
    /** The Home section's tiles and sheets. */
    val home: HomeHandlers? = null,
    /** "All controls": the Home controls page. */
    val allHome: () -> Unit = {},
    /** "Bring back" on a hidden card. */
    val restoreHidden: (io.github.ronganam.dana.data.models.HiddenCard) -> Unit = {},
    /** "Show all" on a kind seen fewer of. */
    val showAllOf: (io.github.ronganam.dana.data.models.FewerKind) -> Unit = {},
    /** "Dana needs setup": where the checks are listed (About you). */
    val openSetup: () -> Unit = {},
    /** The ask field tapped: the conversation with the keyboard. */
    val ask: () -> Unit = {},
    /** The ask field's mic: start (or stop) listening. */
    val talk: () -> Unit = {},
    /** A job of "Dana is on it" tapped: its page. */
    val openJob: (String) -> Unit = {},
    /** "All jobs · N": the Jobs list. */
    val allJobs: () -> Unit = {},
    /** A held call's yes, with its card's proof it was read. */
    val approveHeld: (io.github.ronganam.dana.data.connector.HeldCall, io.github.ronganam.dana.data.chat.ApprovalReading.Read) -> Unit = { _, _ -> },
    /** A held call's no. */
    val denyHeld: (io.github.ronganam.dana.data.connector.HeldCall) -> Unit = {}
)

/** Two columns from this pane width up (the inner screen in landscape beside the rail, ≈ 790dp). */
private val TWO_COLUMNS = 760.dp

/** The widest a column of Now reads at. */
private val COLUMN_MAX = 640.dp

/**
 * Now: the greeting and the day in one line; the ask field (chat and voice
 * at the centre); then Needs you, Home, Today, Going on and the quieter
 * sections, each a title and one tonal group. One column folded and on a
 * narrow pane; from 760dp two (Needs you + Today | Home + Going on), each
 * capped at a reading width. Pull to refresh. Only the first load's rows
 * arrive staggered; later only new rows rise in.
 */
@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun NowListPane(
    state: NowListState,
    handlers: NowHandlers,
    live: LiveHandlers,
    actions: NowListActions,
    headerAsk: (@Composable () -> Unit)? = null,
    /** The stage is beside the list: the open item's row is marked. */
    markOpen: Boolean = false,
    listening: Boolean = false,
    /** The words heard so far while listening: they show in the ask field. */
    heard: String = ""
) {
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
        BoxWithConstraints(Modifier.fillMaxSize()) {
            val folded = io.github.ronganam.dana.ui.shell.LocalShellLayout.current == io.github.ronganam.dana.ui.shell.ShellLayout.STACKED &&
                !io.github.ronganam.dana.ui.shell.LocalRailShown.current
            val paneWidth = maxWidth
            val two = paneWidth >= TWO_COLUMNS && !folded
            val gutter = if (paneWidth >= 600.dp) 24.dp else NOW_GUTTER
            Column(
                Modifier.fillMaxSize().verticalScroll(rememberScrollState()).padding(bottom = 32.dp),
                horizontalAlignment = Alignment.CenterHorizontally
            ) {
                val capped = Modifier.fillMaxWidth().widthIn(max = if (two) COLUMN_MAX * 2 + 24.dp + gutter * 2 else COLUMN_MAX + gutter * 2).padding(horizontal = gutter)
                Column(capped) {
                    Header(state, headerAsk)
                    AskField(actions.ask, actions.talk, listening, Modifier.padding(top = 16.dp), heard = heard)
                    BriefingRow(state, actions.openBriefing, Modifier.padding(top = 12.dp))
                }
                if (two) Row(capped.padding(top = 8.dp), horizontalArrangement = Arrangement.spacedBy(24.dp)) {
                    Column(Modifier.weight(1f)) {
                        NeedsSection(state, handlers, live, markOpen, actions)
                        JobsBlock(state, actions)
                        TodayBlock(state, actions)
                        QuietBlocks(state, actions)
                    }
                    Column(Modifier.weight(1f)) {
                        HomeBlock(state, actions, top = 16.dp, columnsWidth = (minOf(paneWidth, COLUMN_MAX * 2 + 24.dp + gutter * 2) - gutter * 2 - 24.dp) / 2)
                        GoingOnBlock(state, live)
                        EarlierBlock(state, actions)
                    }
                } else Column(capped.padding(top = 8.dp)) {
                    NeedsSection(state, handlers, live, markOpen, actions)
                    JobsBlock(state, actions)
                    HomeBlock(state, actions, columnsWidth = minOf(paneWidth, COLUMN_MAX + gutter * 2) - gutter * 2)
                    TodayBlock(state, actions)
                    GoingOnBlock(state, live)
                    EarlierBlock(state, actions)
                    QuietBlocks(state, actions)
                }
            }
        }
    }
}

private val SECTION_GAP = 24.dp

/**
 * Today's briefing under the ask field, until the evening: one tonal row
 * (a sun in a violet circle, Dana's headline, "Today's briefing · 4 points",
 * Read) opening the Morning page. Mornings before it is made it offers to
 * make it; otherwise nothing.
 */
@Composable
private fun BriefingRow(state: NowListState, onOpen: () -> Unit, modifier: Modifier = Modifier) {
    val c = circuitColors
    val hour = state.now.hour
    val b = state.briefing?.takeIf { it.date == state.now.toLocalDate().toString() && it.headline.isNotBlank() }
    val show = if (b != null) hour < 18 else hour in 5..11 && state.payload != null
    if (!show) return
    io.github.ronganam.dana.ui.components.circuit.GroupedSection(modifier) {
        item(key = "briefing") {
            NowRowLayout(
                title = b?.headline ?: "Today's briefing",
                supporting = if (b != null) listOfNotNull("Today's briefing", b.points.size.takeIf { it > 0 }?.let { if (it == 1) "1 point" else "$it points" }).joinToString(" · ")
                else "Not made yet",
                leading = { IconCircle(Icons.Outlined.WbSunny, c.accent) },
                trailing = { TonalAction(if (b != null) "Read" else "Make it", onOpen) },
                onClickLabel = "Open today's briefing",
                onClick = onOpen
            )
        }
    }
}

/**
 * "Needs you": a connected app's held calls first (the chat's approval card: someone waits on
 * the answer), then a waiting run, then the queue; one sentence when nothing does (or while
 * loading / unreachable).
 */
@Composable
private fun NeedsSection(
    state: NowListState,
    handlers: NowHandlers,
    live: LiveHandlers,
    markOpen: Boolean,
    actions: NowListActions
) {
    val c = circuitColors
    val newCards = remember { NewCards() }
    val ids = state.held.map { "held:" + it.id } + state.items.map { it.id }
    val fresh = remember(ids) { newCards.fresh(ids) }
    val waiting = state.live.filter { it.waiting }
    val heldWaiting = state.held.count { state.heldAnswers[it.id] !is io.github.ronganam.dana.ui.viewmodels.HeldController.Answer.Ended }
    val count = heldWaiting + waiting.size + state.items.size
    Column(Modifier.fillMaxWidth().padding(top = 16.dp)) {
        SectionHeader("Needs you", meta = count.takeIf { it > 0 }?.toString(), metaColor = c.warm)
        if (state.held.isNotEmpty()) Column(
            Modifier.fillMaxWidth().animateContentSize().padding(bottom = if (count > heldWaiting) 8.dp else 0.dp),
            verticalArrangement = Arrangement.spacedBy(8.dp)
        ) {
            state.held.forEach { call ->
                key("h_" + call.id) {
                    io.github.ronganam.dana.ui.components.HeldCallCard(
                        call, state.heldAnswers[call.id],
                        onApprove = { read -> actions.approveHeld(call, read) },
                        onDeny = { actions.denyHeld(call) },
                        modifier = Modifier.riseIn("held:" + call.id in fresh),
                        maxWidth = COLUMN_MAX,
                        refusal = state.heldPaused ?: state.heldRefusals[call.id]
                    )
                }
            }
        }
        Column(Modifier.fillMaxWidth().animateContentSize(), verticalArrangement = Arrangement.spacedBy(2.dp)) {
            if (count == 0 && state.held.isEmpty()) {
                val sentence = when {
                    state.payload != null -> "Nothing needs you."
                    state.failed -> "Can't reach Dana. Pull to try again."
                    else -> "Looking…"
                }
                Box(Modifier.fillMaxWidth().clip(RoundedCornerShape(24.dp)).background(MaterialTheme.colorScheme.surfaceContainerLow)) {
                    GroupSentence(sentence)
                }
            }
            val rows = waiting.size + state.items.size
            waiting.forEachIndexed { i, r ->
                key("w_" + r.id) {
                    LiveWaitingRow(r, markOpen && state.openId == "live:" + r.id, groupItemShape(i, rows), live)
                }
            }
            state.items.forEachIndexed { j, item ->
                val index = waiting.size + j
                key("i_" + item.id) {
                    NeedsRow(
                        item = item,
                        draft = state.drafts[item.id],
                        selected = markOpen && state.openId == item.id,
                        shape = groupItemShape(index, rows),
                        handlers = handlers,
                        modifier = Modifier.arrive("now", index).riseIn(item.id in fresh)
                    )
                }
            }
        }
    }
}

/** "Dana is on it" after Needs you, while any job is active. */
@Composable
private fun JobsBlock(state: NowListState, actions: NowListActions) {
    val jobs = state.jobs ?: return
    if (jobs.isEmpty) return
    JobsOnItSection(jobs, actions.openJob, actions.allJobs, Modifier.padding(top = SECTION_GAP))
}

@Composable
private fun HomeBlock(state: NowListState, actions: NowListActions, columnsWidth: androidx.compose.ui.unit.Dp, top: androidx.compose.ui.unit.Dp = SECTION_GAP) {
    val home = state.home ?: return
    val h = actions.home ?: return
    if (state.payload == null) return
    HomeSection(
        home, HomeModel.columns(columnsWidth.value), h,
        Modifier.padding(top = top),
        maxRows = 2, onAll = actions.allHome
    )
}

@Composable
private fun TodayBlock(state: NowListState, actions: NowListActions) {
    val p = state.payload ?: return
    TodaySection(p.daySlots, p.dayToday, state.now.toLocalTime(), p.calendarOk, actions.openDay, Modifier.padding(top = SECTION_GAP))
}

@Composable
private fun GoingOnBlock(state: NowListState, live: LiveHandlers) {
    val running = state.live.filter { !it.waiting }
    if (running.isEmpty()) return
    GoingOnSection(running, live, Modifier.padding(top = SECTION_GAP))
}

@Composable
private fun EarlierBlock(state: NowListState, actions: NowListActions) {
    if (state.done.isEmpty()) return
    EarlierSection(state.done, actions.openDone, Modifier.padding(top = SECTION_GAP))
}

/** Can wait, Hidden, and Dana's own setup (always last). */
@Composable
private fun QuietBlocks(state: NowListState, actions: NowListActions) {
    if (state.payload == null) return
    if (state.quiet.isNotEmpty()) CanWaitSection(state.quiet, state.quietTotal, actions.quietAct, Modifier.padding(top = SECTION_GAP))
    val hidden = state.hidden
    if (hidden != null && !hidden.isEmpty) HiddenSection(hidden, state.now, actions.restoreHidden, actions.showAllOf, Modifier.padding(top = SECTION_GAP))
    if (state.setup.isNotEmpty()) SetupSection(state.setup, actions.openSetup, Modifier.padding(top = SECTION_GAP))
}

private val DATE = DateTimeFormatter.ofPattern("EEEE d MMMM", Locale.ENGLISH)

/**
 * The greeting (the place title, 34sp) and one line under it: the date and
 * the server's lede (the weather and the day in words), one line; how old
 * the data is when the last refresh failed. Folded, Ask Dana and the
 * conversation button sit at its end.
 */
@Composable
private fun Header(state: NowListState, trailing: (@Composable () -> Unit)?) {
    val c = circuitColors
    val lede = state.payload?.lede?.trim()?.trimEnd('.')?.takeIf { it.isNotEmpty() }
    val date = state.now.format(DATE)
    val at = state.updatedAt
    val stale = if (state.payload != null && state.failed && at != null) NowModel.updatedAgo(at, System.currentTimeMillis()) else null
    Column(Modifier.fillMaxWidth().padding(top = HeaderSlot.top + 8.dp)) {
        Row(Modifier.fillMaxWidth().heightIn(min = HeaderSlot.row), verticalAlignment = Alignment.CenterVertically) {
            Text(
                NowModel.greeting(state.now.hour),
                style = PlaceTitle,
                color = c.ink,
                maxLines = 1,
                overflow = TextOverflow.Ellipsis,
                modifier = Modifier.weight(1f).semantics { heading() }
            )
            if (trailing != null) Row(Modifier.padding(start = HeaderSlot.gap), verticalAlignment = Alignment.CenterVertically) { trailing() }
        }
        Text(
            listOfNotNull(date, lede, stale).joinToString(" · "),
            style = MaterialTheme.typography.bodyLarge.copy(textDirection = TextDirection.Content),
            color = c.inkSoft,
            maxLines = 1,
            overflow = TextOverflow.Ellipsis,
            modifier = Modifier.padding(top = 2.dp)
        )
    }
}

/**
 * "Ask Dana anything": a 56dp tonal field with the mic at its end. The field
 * opens the conversation with the keyboard; the mic starts listening (and
 * stops it while listening).
 */
@Composable
private fun AskField(onAsk: () -> Unit, onTalk: () -> Unit, listening: Boolean, modifier: Modifier = Modifier, heard: String = "") {
    val c = circuitColors
    Row(
        modifier
            .fillMaxWidth()
            .height(56.dp)
            .clip(RoundedCornerShape(28.dp))
            .background(MaterialTheme.colorScheme.surfaceContainerHigh)
            .clickable(role = Role.Button, onClickLabel = "Ask Dana", onClick = onAsk)
            .padding(start = 20.dp, end = 4.dp),
        verticalAlignment = Alignment.CenterVertically
    ) {
        // While listening the words heard so far take the field (their own direction), else "Listening…".
        val words = heard.takeIf { listening && it.isNotBlank() }
        Text(
            words ?: if (listening) "Listening…" else "Ask Dana anything",
            style = MaterialTheme.typography.bodyLarge.copy(textDirection = androidx.compose.ui.text.style.TextDirection.Content),
            color = when {
                words != null -> c.ink
                listening -> c.accent
                else -> c.mute
            },
            maxLines = 1,
            overflow = TextOverflow.StartEllipsis.takeIf { words != null } ?: TextOverflow.Ellipsis,
            modifier = Modifier.weight(1f)
        )
        IconButton(onClick = onTalk, modifier = Modifier.size(48.dp)) {
            Icon(
                Icons.Outlined.Mic,
                contentDescription = if (listening) "Stop listening" else "Talk to Dana",
                tint = c.accent
            )
        }
    }
}
