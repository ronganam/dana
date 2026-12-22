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
 *  STACKED  one pane: a pick drills down (Back returns). The whole cover screen, and unfolded when two panes don't fit
 *  SPLIT    list | stage side by side
 *  FULL     inside the conversation's pane (unfolded, tabletop): the thread is always there, no sheet
 * For the window itself: STACKED below 600dp gets the bottom bar, wider gets the rail ([PaneFrame]).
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
 * - [list]: the first pane. Its own header (`PlaceHeader`, or `PageHeader` inside the Library) scrolls with it.
 * - [stage]: what is picked, or the place's empty state. On the cover screen it replaces the list
 *   while [picked] is true; unfolded it is always shown next to the list. Null: [list] has the whole place.
 * - [onBack]: what the cover screen's Back does while [backable] (usually clears the pick).
 * - [backable]: Back has something to close; by default while [picked] (a Library item that takes
 *   over the place is backable from its own list, back to the Library).
 */
class Destination(
    val place: Place,
    val picked: Boolean,
    val onBack: () -> Unit,
    val list: @Composable () -> Unit,
    val stage: (@Composable () -> Unit)?,
    val backable: Boolean = picked,
    /** Unfolded, the day view is a pane above the panes (Reminders: drop one on a time). */
    val dayView: Boolean = false,
    /** Unfolded, the list pane's width beside the stage (null: the usual one): Watching's rows say what each watch does, so they get more room. */
    val listWidth: Dp? = null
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
    /** The docked "Ask Dana" field ([AskDock]); it draws nothing while a keyboard or a page's own field to Dana is up. */
    val dock: @Composable () -> Unit,
    val snackbar: SnackbarHostState,
    /** Kept free under the snackbar (a place's own bar at the bottom of its content). */
    val snackbarLift: Dp = 0.dp
)

private const val STAGE_KEY = "stage"
private const val LIST_KEY = "list"

/**
 * Cover screen: the content, the docked field, the places. The thread slides up over the content as
 * a page of its own: its ask bar takes the dock's place and the places step aside until it closes.
 */
@Composable
internal fun StackedFrame(dest: Destination, slots: ShellSlots, threadOpen: Boolean, onCloseThread: () -> Unit, showNav: Boolean) {
    val holder = rememberSaveableStateHolder()
    Column(Modifier.fillMaxSize()) {
        Box(Modifier.weight(1f).fillMaxWidth()) {
            val stage = dest.stage
            // The list keeps its scroll position while a pick is open. Drilling in slides from the end, Back from the start.
            val drilled = stage != null && dest.picked
            Box(Modifier.fillMaxSize().enterOnChange(drilled, if (drilled) 1 else -1)) {
                if (drilled) holder.SaveableStateProvider("${dest.place}-$STAGE_KEY") { stage() }
                else holder.SaveableStateProvider("${dest.place}-$LIST_KEY") { dest.list() }
            }
            io.github.ronganam.dana.ui.components.DanaSnackbarHost(slots.snackbar, Modifier.align(Alignment.BottomCenter).padding(start = 12.dp, end = 12.dp, bottom = slots.snackbarLift))
            ThreadSheet(threadOpen, onCloseThread) { slots.thread(onCloseThread) }
        }
        if (threadOpen) slots.ask() else slots.dock()
        if (showNav && !threadOpen) slots.nav()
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

/** A pane of the unfolded shell: a rounded surface on the shell's tinted canvas (docs/design.md §5). */
@Composable
internal fun Modifier.pane(): Modifier = clip(androidx.compose.foundation.shape.RoundedCornerShape(24.dp))
    .background(MaterialTheme.colorScheme.background)

/** The width a two-pane place needs before its list and its stage sit side by side. */
private val TwoPaneMin: Dp = 680.dp

/** The list pane's width beside a stage, and the docked field's in every place: 40% of the place's width, 320–420dp. */
private fun listPaneWidthFor(total: Dp): Dp = (total * 0.4f).coerceIn(320.dp, 420.dp)

/**
 * Unfolded (any posture but tabletop): the place as rounded panes on the
 * tinted canvas beside the rail, and the conversation as a pane at the end
 * while it is open. A place with a stage shows list | stage when there is
 * room for both (680dp), else one pane that drills down like the cover screen
 * (Back returns). The docked field sits at the foot of the list pane, at the
 * same spot in every place; while the conversation is open its own field
 * stands in for it. Reminders keeps its day view as a pane on top.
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
                if (dest.dayView) {
                    Box(Modifier.fillMaxWidth().pane()) { slots.strip() }
                    Spacer(Modifier.height(8.dp))
                }
                val holder = rememberSaveableStateHolder()
                val dockWidth = listPaneWidthFor(total)
                val dock = @Composable { if (!conversationOpen) Box(Modifier.widthIn(max = dockWidth)) { slots.dock() } }
                if (two) Row(Modifier.weight(1f).fillMaxWidth()) {
                    Column(Modifier.width(dest.listWidth ?: dockWidth).fillMaxHeight().pane()) {
                        Box(Modifier.weight(1f).fillMaxWidth()) {
                            holder.SaveableStateProvider("${dest.place}-$LIST_KEY") { dest.list() }
                        }
                        dock()
                    }
                    Spacer(Modifier.width(8.dp))
                    Box(Modifier.weight(1f).fillMaxHeight().pane()) { stage() }
                } else {
                    val drilled = stage != null && dest.picked
                    BackHandler(enabled = drilled && !conversationOpen) { dest.onBack() }
                    Column(Modifier.weight(1f).fillMaxWidth().pane()) {
                        Box(Modifier.weight(1f).fillMaxWidth().enterOnChange(drilled, if (drilled) 1 else -1)) {
                            if (drilled) holder.SaveableStateProvider("${dest.place}-$STAGE_KEY") { stage() }
                            else holder.SaveableStateProvider("${dest.place}-$LIST_KEY") { dest.list() }
                        }
                        dock()
                    }
                }
            }
        }
        io.github.ronganam.dana.ui.components.DanaSnackbarHost(slots.snackbar, Modifier.align(Alignment.BottomStart).padding(start = 12.dp, end = 12.dp, bottom = 80.dp).widthIn(max = 520.dp))
    }
}
