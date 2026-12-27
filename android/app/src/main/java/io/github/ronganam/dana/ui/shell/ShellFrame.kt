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
import androidx.compose.ui.platform.LocalConfiguration
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.dp
import io.github.ronganam.dana.ui.components.enterOnChange
import io.github.ronganam.dana.ui.theme.Motion
import io.github.ronganam.dana.ui.viewmodels.Place

/**
 * How a place is drawn, from its own width (not the device):
 *  STACKED  one pane: a pick drills down (Back returns). The whole cover screen, and what the Day opened in the pane beside it
 *  SPLIT    two panes that meet at the crease: the list stays, the pick shows beside it ([PaneFrame])
 *  FULL     inside the conversation's pane (unfolded, tabletop): the thread is always there, no sheet
 */
enum class ShellLayout { STACKED, SPLIT, FULL }

/** Two panes need a small phone's width each. */
fun shellLayoutFor(widthDp: Float): ShellLayout = if (widthDp >= 680f) ShellLayout.SPLIT else ShellLayout.STACKED

/** The arrangement the current destination is drawn in (read it to adapt a pane's content). */
val LocalShellLayout = compositionLocalOf { ShellLayout.STACKED }

/**
 * What one place of the shell shows. Build it with a `rememberXDestination()`
 * function (see `destinations/`); the shell decides where the panes go.
 *
 * - [list]: the first pane. Its own header (`PlaceHeader`, or `PageHeader` inside the Library) scrolls with it.
 * - [stage]: what is picked, or the place's empty state. On the cover screen it replaces the list
 *   while [picked] is true; unfolded it is always shown next to the list. Null: [list] has both
 *   panes' width (the reminders board).
 * - [onBack]: what the cover screen's Back does while [backable] (usually clears the pick).
 * - [backable]: Back has something to close; by default while [picked] (a Library item that takes
 *   over the place is backable from its own list, back to the Library).
 * - [leave]: where Back goes from such an item unfolded, when nothing in it has its own Back.
 */
class Destination(
    val place: Place,
    val picked: Boolean,
    val onBack: () -> Unit,
    val list: @Composable () -> Unit,
    val stage: (@Composable () -> Unit)?,
    val backable: Boolean = picked,
    val leave: (() -> Unit)? = null,
    /** Unfolded, the day view is a pane above the panes (Reminders: drop one on a time). */
    val dayView: Boolean = false,
    /** The place's top over both panes, up to the edge of the screen (the Day's scene); folded, [list] draws it itself and [bleeds]. */
    val hero: (@Composable () -> Unit)? = null,
    /** Folded, [list] draws under the status bar. */
    val bleeds: Boolean = false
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
    val nav: @Composable (Modifier) -> Unit,
    val strip: @Composable () -> Unit,
    /** The docked "Ask Dana" field ([AskDock]); it draws nothing while a keyboard or a page's own field to Dana is up. */
    val dock: @Composable (Modifier) -> Unit,
    /** The server can't be reached: over the bar at the bottom, so nothing above moves. */
    val banner: @Composable () -> Unit,
    val snackbar: SnackbarHostState,
    /** Kept free under the snackbar (a place's own bar at the bottom of its content). */
    val snackbarLift: Dp = 0.dp
)

private const val STAGE_KEY = "stage"
private const val LIST_KEY = "list"
/** The bar at the bottom: the places and the docked field, side by side from this width. */
private val BarInOne: Dp = 480.dp
private val NavWidth: Dp = 236.dp

/**
 * Cover screen: the content, then one bar with the places and the docked field (on a narrow phone the field over the
 * places). The thread slides up over the content as a page of its own: its ask bar takes the bar's place until it closes.
 */
@Composable
internal fun StackedFrame(dest: Destination, slots: ShellSlots, threadOpen: Boolean, onCloseThread: () -> Unit, showNav: Boolean) {
    val holder = rememberSaveableStateHolder()
    Column(Modifier.fillMaxSize()) {
        Box(Modifier.weight(1f).fillMaxWidth()) {
            // The list keeps its scroll position while a pick is open. Drilling in slides from the end, Back from the start.
            val stage = dest.stage
            val drilled = stage != null && dest.picked
            Box(Modifier.fillMaxSize().then(if (dest.bleeds && !drilled) Modifier else Modifier.statusBarsPadding()).enterOnChange(drilled, if (drilled) 1 else -1)) {
                if (drilled) holder.SaveableStateProvider("${dest.place}-$STAGE_KEY") { stage() }
                else holder.SaveableStateProvider("${dest.place}-$LIST_KEY") { dest.list() }
            }
            io.github.ronganam.dana.ui.components.DanaSnackbarHost(slots.snackbar, Modifier.align(Alignment.BottomCenter).padding(start = 12.dp, end = 12.dp, bottom = slots.snackbarLift))
            ThreadSheet(threadOpen, onCloseThread) { slots.thread(onCloseThread) }
        }
        slots.banner()
        BoxWithConstraints(Modifier.fillMaxWidth()) {
            val one = maxWidth >= BarInOne
            when {
                threadOpen -> slots.ask()
                !showNav -> slots.dock(Modifier)
                one -> Row(verticalAlignment = Alignment.CenterVertically) {
                    slots.nav(Modifier.width(NavWidth))
                    slots.dock(Modifier.weight(1f))
                }
                else -> Column { slots.dock(Modifier); slots.nav(Modifier.fillMaxWidth()) }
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
        Box(Modifier.fillMaxSize().background(MaterialTheme.colorScheme.background).statusBarsPadding()) { content() }
    }
}

/** The second pane: a rounded surface in the moment's tint, so what was picked reads as one thing beside the list. */
@Composable
private fun Modifier.pane(): Modifier = clip(androidx.compose.foundation.shape.RoundedCornerShape(28.dp))
    .background(MaterialTheme.colorScheme.surfaceContainerLow)

/** What the second pane shows, so a change of it arrives and a change inside it doesn't. */
private enum class Beside { STAGE, OVER, THREAD }

/**
 * Unfolded (any posture but tabletop): two equal panes that meet at the crease, nothing across it but a place's own top
 * ([Destination.hero]). The first is where you are and stays: the place's list, over the places. The second is what
 * was picked, over the docked field: the place's stage; [over], what was opened from the Day while the Day stays
 * beside it, drilling down inside the pane; or the conversation, whose field takes the docked one's spot.
 */
@Composable
internal fun PaneFrame(dest: Destination, over: Destination?, slots: ShellSlots, conversationOpen: Boolean, onCloseConversation: () -> Unit, showNav: Boolean) {
    val holder = rememberSaveableStateHolder()
    Column(Modifier.fillMaxSize()) {
        val hero = dest.hero
        if (hero != null) hero() else Spacer(Modifier.statusBarsPadding())
        if (dest.dayView) Box(Modifier.fillMaxWidth().padding(horizontal = 8.dp, vertical = 4.dp).pane()) { slots.strip() }
        val whole = dest.stage == null && over == null && !conversationOpen
        if (whole) {
            Box(Modifier.weight(1f).fillMaxWidth()) {
                CompositionLocalProvider(LocalShellLayout provides ShellLayout.SPLIT) { holder.SaveableStateProvider("${dest.place}-$LIST_KEY") { dest.list() } }
                io.github.ronganam.dana.ui.components.DanaSnackbarHost(slots.snackbar, Modifier.align(Alignment.BottomEnd).padding(12.dp).widthIn(max = 400.dp))
            }
            slots.banner()
            Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically) {
                if (showNav) slots.nav(Modifier.weight(1f).padding(horizontal = 12.dp))
                slots.dock(Modifier.weight(1f))
            }
        } else Row(Modifier.weight(1f).fillMaxWidth()) {
            Column(Modifier.weight(1f).fillMaxHeight()) {
                Box(Modifier.weight(1f).fillMaxWidth()) {
                    CompositionLocalProvider(LocalShellLayout provides ShellLayout.SPLIT) {
                        holder.SaveableStateProvider("${dest.place}-$LIST_KEY") { dest.list() }
                    }
                }
                slots.banner()
                if (showNav) slots.nav(Modifier.fillMaxWidth().padding(horizontal = 12.dp))
            }
            Column(Modifier.weight(1f).fillMaxHeight()) {
                val beside = when { conversationOpen -> Beside.THREAD; over != null -> Beside.OVER; else -> Beside.STAGE }
                val drilled = beside == Beside.OVER && over?.picked == true
                Box(
                    Modifier.weight(1f).fillMaxWidth().padding(start = 4.dp, end = 12.dp, top = if (hero != null) 12.dp else 8.dp, bottom = 4.dp).pane()
                        .enterOnChange(Triple(beside, over?.place, drilled), if (beside == Beside.STAGE) -1 else 1)
                ) {
                    when (beside) {
                        Beside.THREAD -> CompositionLocalProvider(LocalShellLayout provides ShellLayout.FULL) { slots.thread(onCloseConversation) }
                        Beside.OVER -> CompositionLocalProvider(LocalShellLayout provides ShellLayout.STACKED) {
                            if (drilled) over?.stage?.invoke() else over?.list?.invoke()
                        }
                        Beside.STAGE -> CompositionLocalProvider(LocalShellLayout provides ShellLayout.SPLIT) { dest.stage?.invoke() }
                    }
                    io.github.ronganam.dana.ui.components.DanaSnackbarHost(slots.snackbar, Modifier.align(Alignment.BottomCenter).padding(12.dp))
                }
                CompositionLocalProvider(LocalShellLayout provides ShellLayout.FULL) { if (conversationOpen) slots.ask() else slots.dock(Modifier) }
                // Composed last, so Back closes the conversation before anything under it.
                BackHandler(enabled = conversationOpen, onBack = onCloseConversation)
            }
        }
    }
}
