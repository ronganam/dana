package io.github.ronganam.dana.ui.shell

import androidx.activity.compose.BackHandler
import android.content.res.Configuration
import androidx.compose.animation.AnimatedVisibility
import androidx.compose.animation.fadeIn
import androidx.compose.animation.fadeOut
import androidx.compose.animation.slideInVertically
import androidx.compose.animation.slideOutVertically
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.*
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.SnackbarHost
import androidx.compose.material3.SnackbarHostState
import androidx.compose.runtime.Composable
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.runtime.compositionLocalOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.saveable.rememberSaveableStateHolder
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.draw.drawBehind
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.layout.Layout
import androidx.compose.ui.layout.layoutId
import androidx.compose.ui.platform.LocalConfiguration
import androidx.compose.ui.unit.Constraints
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.dp
import io.github.ronganam.dana.ui.adaptive.asidePaneWidth
import io.github.ronganam.dana.ui.adaptive.sidePaneWidth
import io.github.ronganam.dana.ui.components.circuit.HeaderSlot
import io.github.ronganam.dana.ui.components.circuit.LocalAskSlotInset
import io.github.ronganam.dana.ui.components.enterOnChange
import io.github.ronganam.dana.ui.theme.Motion
import io.github.ronganam.dana.ui.viewmodels.Place

/**
 * How the shell arranges itself, from the window width (not the device):
 *  STACKED < 600dp  cover screen: one column, a pick drills down (Back returns), thread is a sheet
 *  SPLIT  600–899   unfolded portrait: list | stage, thread is a sheet
 *  FULL   ≥ 900     unfolded landscape: list | stage | thread
 * Only Reminders has the day strip on top (unfolded); the docked ask bar comes with the thread.
 *                   (a [Destination.wide] place is drawn like SPLIT, with the whole width for itself)
 */
enum class ShellLayout { STACKED, SPLIT, FULL }

fun shellLayoutFor(widthDp: Float): ShellLayout = when {
    widthDp >= 900f -> ShellLayout.FULL
    widthDp >= 600f -> ShellLayout.SPLIT
    else -> ShellLayout.STACKED
}

/** The arrangement the current destination is drawn in (read it to adapt a pane's content). */
val LocalShellLayout = compositionLocalOf { ShellLayout.STACKED }

/**
 * What one place of the shell shows. Build it with a `rememberXDestination()`
 * function (see `destinations/`); the shell decides where the panes go.
 *
 * - [list]: the left pane (tinted when unfolded). Its own header (kicker + serif title) scrolls with it.
 * - [stage]: what is picked, or the place's empty state. On the cover screen it replaces the list
 *   while [picked] is true; unfolded it is always shown next to the list.
 * - [stage] == null: [list] fills the list + stage area on its own (a screen with its own panes,
 *   e.g. today's Inbox); unfolded landscape then puts [title] in the top-left cell.
 * - [onBack]: what the cover screen's Back does while [backable] (usually clears the pick).
 * - [backable]: Back has something to close; by default while [picked] (a More item that takes
 *   over the place is backable from its own list, back to More).
 * - [wide]: unfolded landscape gives the content the whole width (list | stage, the thread as a
 *   sheet and the ask bar under them, as in portrait) instead of three columns: Projects, Money.
 * - [askSlot]: on the cover, Ask Dana floats in the list's top-right header slot (the list's
 *   header keeps room for it through `askSlotInset()`, or uses `PlaceHeader`).
 * - [conversation]: see the property.
 */
class Destination(
    val place: Place,
    val picked: Boolean,
    val onBack: () -> Unit,
    val list: @Composable () -> Unit,
    val stage: (@Composable () -> Unit)?,
    val title: String = place.label,
    val kicker: String? = null,
    val backable: Boolean = picked,
    val wide: Boolean = false,
    /** The cover floats Ask Dana in the list's top-right header slot (not on a More item's own pages). */
    val askSlot: Boolean = true,
    /**
     * Unfolded, the conversation is a pane beside [list], which spans the rest ([ConversationFrame]):
     * Now. (Folded every place is the same: Ask Dana and the conversation button in the header,
     * the docked ask bar only with the open thread.)
     */
    val conversation: Boolean = false,
    /** Unfolded, the list pane's width beside the stage (null: the side pane's): Watching's rows say what each watch does, so they get more room. */
    val listWidth: androidx.compose.ui.unit.Dp? = null
)

/**
 * Hosts an existing full screen (Calls, People, Inbox…) inside a pane: it sees
 * the pane's size as the window size, so its own `windowTier()` /
 * `isWideLayout()` pick the layout that fits the pane, not the whole display.
 */
@Composable
fun PaneWindow(modifier: Modifier = Modifier, content: @Composable () -> Unit) {
    BoxWithConstraints(modifier.fillMaxSize()) {
        val base = LocalConfiguration.current
        val w = maxWidth.value.toInt()
        val h = maxHeight.value.toInt()
        val config = remember(base, w, h) {
            Configuration(base).apply {
                screenWidthDp = w
                screenHeightDp = h
                smallestScreenWidthDp = minOf(w, h)
            }
        }
        CompositionLocalProvider(LocalConfiguration provides config) { content() }
    }
}

/** A hairline along one edge, in the theme's rule colour. */
@Composable
internal fun Modifier.edgeRule(top: Boolean = false, bottom: Boolean = false, start: Boolean = false, end: Boolean = false): Modifier {
    val line = MaterialTheme.colorScheme.outlineVariant
    return drawBehind {
        val w = 1.dp.toPx()
        if (top) drawLine(line, Offset(0f, w / 2), Offset(size.width, w / 2), w)
        if (bottom) drawLine(line, Offset(0f, size.height - w / 2), Offset(size.width, size.height - w / 2), w)
        if (start) drawLine(line, Offset(w / 2, 0f), Offset(w / 2, size.height), w)
        if (end) drawLine(line, Offset(size.width - w / 2, 0f), Offset(size.width - w / 2, size.height), w)
    }
}

/** The pieces every arrangement places; the frame functions only decide where. */
class ShellSlots(
    val thread: @Composable (onClose: (() -> Unit)?) -> Unit,
    val ask: @Composable () -> Unit,
    val nav: @Composable () -> Unit,
    val strip: @Composable () -> Unit,
    /** Ask Dana and the conversation button, for the cover's header slot. */
    val headerAsk: @Composable () -> Unit,
    val snackbar: SnackbarHostState,
    /** Kept free under the snackbar (a place's own bar at the bottom of its content). */
    val snackbarLift: Dp = 0.dp
)

private const val STAGE_KEY = "stage"
/** What a header keeps free for the floating buttons: the conversation button, Ask Dana and the gap before them. */
private val askSlotWidth: Dp = 96.dp + HeaderSlot.gap
private const val LIST_KEY = "list"

/**
 * Cover screen: content, then the places. The thread slides up over the content as a page of its
 * own: the docked ask bar comes with it and the places step aside until it closes. A place whose
 * list has no header buttons of its own ([Destination.askSlot]) gets them floated in its top-right
 * header slot.
 */
@Composable
internal fun StackedFrame(dest: Destination, slots: ShellSlots, threadOpen: Boolean, onCloseThread: () -> Unit, showNav: Boolean) {
    val holder = rememberSaveableStateHolder()
    Column(Modifier.fillMaxSize()) {
        Box(Modifier.weight(1f).fillMaxWidth()) {
            val stage = dest.stage
            // The list keeps its scroll position while a pick is open. Drilling in slides from the end, Back from the start.
            val drilled = stage != null && dest.picked
            val ask = !drilled && dest.askSlot
            Box(Modifier.fillMaxSize().enterOnChange(drilled, if (drilled) 1 else -1)) {
                if (drilled) holder.SaveableStateProvider("${dest.place}-$STAGE_KEY") { stage() }
                else CompositionLocalProvider(LocalAskSlotInset provides if (ask) askSlotWidth else 0.dp) {
                    holder.SaveableStateProvider("${dest.place}-$LIST_KEY") { dest.list() }
                }
            }
            // On the header row, its end on the content's margin.
            if (ask) Box(Modifier.align(Alignment.TopEnd).padding(top = HeaderSlot.top, end = HeaderSlot.margin)) { slots.headerAsk() }
            io.github.ronganam.dana.ui.components.DanaSnackbarHost(slots.snackbar, Modifier.align(Alignment.BottomCenter).padding(start = 12.dp, end = 12.dp, bottom = slots.snackbarLift))
            ThreadSheet(threadOpen, onCloseThread) { slots.thread(onCloseThread) }
        }
        // Only the conversation docks the ask bar; the places come back when it closes.
        if (threadOpen) slots.ask()
        if (showNav && !threadOpen) slots.nav()
    }
}

/** Unfolded portrait: (Reminders: the day strip), list | stage. The thread is a sheet over the panes, its ask bar under it. */
@Composable
internal fun SplitFrame(dest: Destination, slots: ShellSlots, threadOpen: Boolean, onCloseThread: () -> Unit) {
    Column(Modifier.fillMaxSize()) {
        slots.strip()
        Box(Modifier.weight(1f).fillMaxWidth()) {
            val stage = dest.stage
            if (stage == null) {
                dest.list()
            } else Row(Modifier.fillMaxSize()) {
                Box(
                    Modifier.width(dest.listWidth ?: sidePaneWidth()).fillMaxHeight()
                        .background(MaterialTheme.colorScheme.surfaceContainerLow).edgeRule(end = true)
                ) { dest.list() }
                Box(Modifier.weight(1f).fillMaxHeight()) { stage() }
            }
            io.github.ronganam.dana.ui.components.DanaSnackbarHost(slots.snackbar, Modifier.align(Alignment.BottomStart).padding(start = 12.dp, end = 12.dp, top = 12.dp, bottom = 12.dp + slots.snackbarLift).widthIn(max = 520.dp))
            ThreadSheet(threadOpen, onCloseThread) { slots.thread(onCloseThread) }
        }
        if (threadOpen) slots.ask()
        slots.nav()
    }
}

/**
 * Unfolded, a [Destination.conversation] place: its content across the
 * width, the conversation as a tinted pane at the end with the ask bar under
 * it (drawn as in landscape: always there, no sheet). No day strip.
 */
@Composable
internal fun ConversationFrame(dest: Destination, slots: ShellSlots) {
    Row(Modifier.fillMaxSize()) {
        Box(Modifier.weight(1f).fillMaxHeight()) {
            // A pick (search results from the ask bar) takes the content's place.
            val stage = dest.stage
            if (dest.picked && stage != null) stage() else dest.list()
            io.github.ronganam.dana.ui.components.DanaSnackbarHost(slots.snackbar, Modifier.align(Alignment.BottomStart).padding(12.dp).widthIn(max = 520.dp))
        }
        CompositionLocalProvider(LocalShellLayout provides ShellLayout.FULL) {
            Column(
                Modifier.width(io.github.ronganam.dana.ui.adaptive.PaneWidth.aside).fillMaxHeight()
                    .background(MaterialTheme.colorScheme.surfaceContainerLow).edgeRule(start = true)
            ) {
                Box(Modifier.weight(1f).fillMaxWidth()) { slots.thread(null) }
                slots.ask()
            }
        }
    }
}

@Composable
private fun BoxScope.ThreadSheet(open: Boolean, onClose: () -> Unit, content: @Composable () -> Unit) {
    // Composed after the stage, so it beats a drilled-in screen's own Back handler.
    BackHandler(enabled = open, onBack = onClose)
    // Slides up and fades in (decelerating), leaves faster (accelerating).
    AnimatedVisibility(
        visible = open,
        enter = slideInVertically(Motion.arrive(Motion.SLOW)) { it / 3 } + fadeIn(Motion.arrive(Motion.BASE)),
        exit = slideOutVertically(Motion.leave(Motion.BASE)) { it / 3 } + fadeOut(Motion.leave(Motion.BASE)),
        modifier = Modifier.matchParentSize()
    ) {
        Box(Modifier.fillMaxSize().background(MaterialTheme.colorScheme.background)) { content() }
    }
}

/**
 * Unfolded landscape — one rule everywhere:
 *
 *   [ list (tinted)  | day strip ··························· ]
 *   [                | stage              | thread (tinted)  ]
 *   [ places         |                    | ask bar          ]
 *
 * A destination without a stage gets its title in the top-left cell and its
 * content across list + stage (above the places row).
 */
@Composable
internal fun FullFrame(dest: Destination, slots: ShellSlots, titleCell: @Composable () -> Unit) {
    val side: Dp = sidePaneWidth()
    val aside: Dp = asidePaneWidth()
    val tint = MaterialTheme.colorScheme.surfaceContainerLow
    val whole = dest.stage == null
    Box(Modifier.fillMaxSize()) {
        Layout(
            content = {
                if (whole) {
                    Box(Modifier.layoutId("title").background(tint).edgeRule(end = true, bottom = true)) { titleCell() }
                    Box(Modifier.layoutId("whole")) { dest.list() }
                } else {
                    Box(Modifier.layoutId("list").background(tint).edgeRule(end = true)) { dest.list() }
                    Box(Modifier.layoutId("stage")) { dest.stage() }
                }
                Box(Modifier.layoutId("nav").edgeRule(end = true)) { slots.nav() }
                Box(Modifier.layoutId("strip").edgeRule(bottom = true)) { slots.strip() }
                Box(Modifier.layoutId("thread").background(tint).edgeRule(start = true)) { slots.thread(null) }
                Box(Modifier.layoutId("ask").edgeRule(start = true)) { slots.ask() }
            }
        ) { measurables, c ->
            val w = c.maxWidth
            val h = c.maxHeight
            val sideW = side.roundToPx().coerceAtMost(w / 3)
            val asideW = aside.roundToPx().coerceAtMost(w / 3)
            val stageW = (w - sideW - asideW).coerceAtLeast(0)
            fun m(id: String) = measurables.firstOrNull { it.layoutId == id }
            fun fixed(width: Int, height: Int) = Constraints.fixed(width.coerceAtLeast(0), height.coerceAtLeast(0))

            val strip = m("strip")!!.measure(Constraints(minWidth = stageW + asideW, maxWidth = stageW + asideW, maxHeight = h / 3))
            val stripH = strip.height
            val nav = m("nav")!!.measure(Constraints(minWidth = sideW, maxWidth = sideW, maxHeight = h / 4))
            val navH = nav.height
            val ask = m("ask")!!.measure(Constraints(minWidth = asideW, maxWidth = asideW, maxHeight = h / 2))
            val askH = ask.height
            val thread = m("thread")!!.measure(fixed(asideW, h - stripH - askH))
            val title = m("title")?.measure(fixed(sideW, stripH))
            val wholeP = m("whole")?.measure(fixed(sideW + stageW, h - stripH - navH))
            val list = m("list")?.measure(fixed(sideW, h - navH))
            val stage = m("stage")?.measure(fixed(stageW, h - stripH))

            layout(w, h) {
                list?.place(0, 0)
                title?.place(0, 0)
                wholeP?.place(0, stripH)
                stage?.place(sideW, stripH)
                nav.place(0, h - navH)
                strip.place(sideW, 0)
                thread.place(sideW + stageW, stripH)
                ask.place(sideW + stageW, h - askH)
            }
        }
        io.github.ronganam.dana.ui.components.DanaSnackbarHost(
            slots.snackbar,
            Modifier.align(Alignment.BottomStart).padding(start = 12.dp, bottom = 60.dp + slots.snackbarLift).widthIn(max = side + 200.dp)
        )
    }
}

/** A pane of the unfolded shell: a rounded surface on the shell's tinted canvas (docs/design.md §5). */
@Composable
internal fun Modifier.pane(): Modifier = clip(androidx.compose.foundation.shape.RoundedCornerShape(24.dp))
    .background(MaterialTheme.colorScheme.background)

/** The width a two-pane place needs before its list and its stage sit side by side. */
private val TwoPaneMin: Dp = 680.dp

/** The list pane's width beside a stage: 40% of the place's width, 320–420dp. */
private fun listPaneWidthFor(total: Dp): Dp = (total * 0.4f).coerceIn(320.dp, 420.dp)

/**
 * Unfolded (any posture but tabletop): the place as rounded panes on the
 * tinted canvas beside the rail, and the conversation as a pane at the end
 * while it is open. A place with a stage shows list | stage when there is
 * room for both (680dp), else one pane that drills down like the cover screen
 * (Back returns). Reminders keeps its day view as a pane on top.
 */
@Composable
internal fun PaneFrame(dest: Destination, slots: ShellSlots, conversationOpen: Boolean, onCloseConversation: () -> Unit) {
    BoxWithConstraints(Modifier.fillMaxSize().padding(top = 8.dp, bottom = 8.dp, end = 8.dp)) {
        // The conversation docks beside the place only while the place keeps a phone's width; else it slides over it.
        val docked = maxWidth - ConversationWidth - 8.dp >= PlaceMinBesideConversation
        val conversation = @Composable {
            CompositionLocalProvider(LocalShellLayout provides ShellLayout.FULL) {
                Column(Modifier.width(ConversationWidth).fillMaxHeight().pane()) {
                    Box(Modifier.weight(1f).fillMaxWidth()) { slots.thread(onCloseConversation) }
                    slots.ask()
                }
            }
        }
        if (docked) Row(Modifier.fillMaxSize()) {
            PlacePanes(dest, slots, conversationOpen, Modifier.weight(1f).fillMaxHeight())
            androidx.compose.animation.AnimatedVisibility(
                visible = conversationOpen,
                enter = androidx.compose.animation.expandHorizontally(Motion.arrive(Motion.BASE)) + fadeIn(Motion.arrive(Motion.BASE)),
                exit = androidx.compose.animation.shrinkHorizontally(Motion.leave(Motion.BASE)) + fadeOut(Motion.leave(Motion.BASE))
            ) {
                Row { Spacer(Modifier.width(8.dp)); conversation() }
            }
        } else Box(Modifier.fillMaxSize()) {
            PlacePanes(dest, slots, conversationOpen, Modifier.fillMaxSize())
            // A scrim over the place closes it; the sheet slides in from the end.
            androidx.compose.animation.AnimatedVisibility(conversationOpen, enter = fadeIn(Motion.arrive(Motion.BASE)), exit = fadeOut(Motion.leave(Motion.BASE))) {
                Box(Modifier.fillMaxSize().clip(androidx.compose.foundation.shape.RoundedCornerShape(24.dp))
                    .background(androidx.compose.ui.graphics.Color.Black.copy(alpha = 0.4f))
                    .clickable(interactionSource = null, indication = null, onClick = onCloseConversation))
            }
            androidx.compose.animation.AnimatedVisibility(
                conversationOpen,
                modifier = Modifier.align(Alignment.CenterEnd),
                enter = androidx.compose.animation.slideInHorizontally(Motion.arrive(Motion.SLOW)) { it } + fadeIn(Motion.arrive(Motion.BASE)),
                exit = androidx.compose.animation.slideOutHorizontally(Motion.leave(Motion.BASE)) { it } + fadeOut(Motion.leave(Motion.BASE))
            ) { conversation() }
            BackHandler(enabled = conversationOpen, onBack = onCloseConversation)
        }
    }
}

private val ConversationWidth: Dp = 400.dp
/** The narrowest the place may get with the conversation docked beside it (a phone's width). */
private val PlaceMinBesideConversation: Dp = 420.dp

/** The place's panes: list | stage when both fit, else one pane that drills down. */
@Composable
private fun PlacePanes(dest: Destination, slots: ShellSlots, conversationOpen: Boolean, placeModifier: Modifier) {
    BoxWithConstraints(placeModifier) {
        val stage = dest.stage
        val total = maxWidth
        val two = stage != null && total >= TwoPaneMin
        CompositionLocalProvider(LocalShellLayout provides if (two) ShellLayout.SPLIT else ShellLayout.STACKED) {
            Column(Modifier.fillMaxSize()) {
                if (dest.place == Place.REMINDERS) {
                    Box(Modifier.fillMaxWidth().pane()) { slots.strip() }
                    Spacer(Modifier.height(8.dp))
                }
                val holder = rememberSaveableStateHolder()
                if (two) Row(Modifier.weight(1f).fillMaxWidth()) {
                    Box(Modifier.width(dest.listWidth ?: listPaneWidthFor(total)).fillMaxHeight().pane()) {
                        holder.SaveableStateProvider("${dest.place}-$LIST_KEY") { dest.list() }
                    }
                    Spacer(Modifier.width(8.dp))
                    Box(Modifier.weight(1f).fillMaxHeight().pane()) { stage!!() }
                } else {
                    val drilled = stage != null && dest.picked
                    BackHandler(enabled = drilled && !conversationOpen) { dest.onBack() }
                    Box(Modifier.weight(1f).fillMaxWidth().pane().enterOnChange(drilled, if (drilled) 1 else -1)) {
                        if (drilled) holder.SaveableStateProvider("${dest.place}-$STAGE_KEY") { stage!!() }
                        else holder.SaveableStateProvider("${dest.place}-$LIST_KEY") { dest.list() }
                    }
                }
            }
        }
        io.github.ronganam.dana.ui.components.DanaSnackbarHost(slots.snackbar, Modifier.align(Alignment.BottomStart).padding(12.dp).widthIn(max = 520.dp))
    }
}
