package io.github.ronganam.dana.ui.screens.now

import androidx.compose.animation.core.Animatable
import androidx.compose.foundation.ExperimentalFoundationApi
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.combinedClickable
import androidx.compose.foundation.gestures.Orientation
import androidx.compose.foundation.gestures.draggable
import androidx.compose.foundation.gestures.rememberDraggableState
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.BasicTextField
import androidx.compose.foundation.text.KeyboardActions
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.outlined.AutoMode
import androidx.compose.material.icons.outlined.DirectionsBus
import androidx.compose.material.icons.outlined.DirectionsCar
import androidx.compose.material.icons.outlined.Laptop
import androidx.compose.material.icons.outlined.Sync
import androidx.compose.material.icons.outlined.Timer
import androidx.compose.material.icons.outlined.Train
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.*
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.draw.clipToBounds
import androidx.compose.ui.draw.drawBehind
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.Shape
import androidx.compose.ui.graphics.SolidColor
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.semantics.CustomAccessibilityAction
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.semantics.customActions
import androidx.compose.ui.semantics.heading
import androidx.compose.ui.semantics.isTraversalGroup
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.ImeAction
import androidx.compose.ui.text.input.KeyboardCapitalization
import androidx.compose.ui.text.style.TextDirection
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.IntOffset
import androidx.compose.ui.unit.dp
import io.github.ronganam.dana.data.models.NowAction
import io.github.ronganam.dana.data.models.NowItem
import io.github.ronganam.dana.data.notifications.PhoneNotificationActions
import io.github.ronganam.dana.ui.components.ContentTitle
import io.github.ronganam.dana.ui.components.circuit.CircuitNode
import io.github.ronganam.dana.ui.components.circuit.LocalNodeSurface
import io.github.ronganam.dana.ui.components.circuit.NodeShape
import io.github.ronganam.dana.ui.components.circuit.NodeSize
import io.github.ronganam.dana.ui.components.circuit.NodeState
import io.github.ronganam.dana.ui.components.isolateRtlRuns
import io.github.ronganam.dana.ui.shell.DaySlot
import io.github.ronganam.dana.ui.theme.Motion
import io.github.ronganam.dana.ui.theme.circuitColors
import io.github.ronganam.dana.ui.theme.hues
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch
import kotlin.math.roundToInt

/*
 * Now's rows: the shared row (leading 40dp · title + one line · one trailing
 * thing, 72dp), a Needs-you row (its app icon or a warm icon circle, what it
 * is, who · when, ONE tonal verb; swipes dismiss / snooze), a waiting run,
 * and the buttons and the reply box the item's page uses.
 */

internal val NOW_GUTTER = 16.dp

/** Everything a Now row can do; built once by the destination. */
class NowHandlers(
    /** Run an action (server or client) on a card. */
    val perform: (item: NowItem, action: NowAction, isPrimary: Boolean) -> Unit,
    /** Row tapped: open the item's page (the stage beside the list, or drilled into). */
    val open: (NowItem) -> Unit,
    /** "Ask Dana about this". */
    val ask: (NowItem) -> Unit,
    /** Send a reply to a notification item through the shade. */
    val reply: (NowItem, String) -> Unit,
    val choice: (NowItem, key: String, index: Int) -> Unit,
    val check: (NowItem, key: String, index: Int) -> Unit,
    /** Kept for the server's slot actions (no drag target on the redesigned Now). */
    val schedule: (NowItem, DaySlot) -> Unit,
    /** "Fewer like this": one card of this kind at a time (listed under Hidden, with Show all). */
    val fewer: (NowItem) -> Unit = {}
)

/** What the live rows can do. */
class LiveHandlers(
    /** A `server` button (Approve / Deny). */
    val act: (NowLiveRow, String) -> Unit,
    /** The row tapped: where its `open` leads. */
    val open: (NowLiveRow) -> Unit,
    /** A waiting run tapped: its page (what it wants, its buttons). Null: [open]. */
    val review: ((NowLiveRow) -> Unit)? = null
)

/** Whether a kind is something that waits on the owner (warm lead). */
internal fun needsRing(item: NowItem): Boolean = item.kind in setOf("approval", "notification", "reminder", "job")

/** The leading slot of every Now row. */
internal val LEAD = 40.dp

/**
 * The shared row: [leading] in a 40dp slot, the title (16/500, one line) and
 * one supporting line (14, ink soft) on one left edge, [trailing] at the end.
 * 72dp at least, 16dp padding. [selected]: the accent tint with a 3dp bar at
 * the start (the item open in the stage beside the list).
 */
@OptIn(ExperimentalFoundationApi::class)
@Composable
internal fun NowRowLayout(
    title: String,
    modifier: Modifier = Modifier,
    supporting: String? = null,
    leading: (@Composable () -> Unit)? = null,
    trailing: (@Composable () -> Unit)? = null,
    titleColor: Color = Color.Unspecified,
    supportingColor: Color = Color.Unspecified,
    selected: Boolean = false,
    leadWidth: Dp = LEAD,
    onClickLabel: String? = null,
    onLongClick: (() -> Unit)? = null,
    onClick: (() -> Unit)? = null
) {
    val c = circuitColors
    val accent = c.accent
    Row(
        modifier
            .fillMaxWidth()
            .then(if (selected) Modifier.background(hues.tint(accent)).drawBehind {
                drawLine(accent, Offset(1.5.dp.toPx(), 0f), Offset(1.5.dp.toPx(), size.height), 3.dp.toPx())
            } else Modifier)
            .then(
                if (onClick != null) Modifier.combinedClickable(onClickLabel = onClickLabel, onLongClick = onLongClick, onClick = onClick)
                else Modifier
            )
            .heightIn(min = 72.dp)
            .padding(start = 16.dp, end = if (trailing != null) 12.dp else 16.dp, top = 12.dp, bottom = 12.dp),
        verticalAlignment = Alignment.CenterVertically
    ) {
        if (leading != null) {
            Box(Modifier.width(leadWidth).heightIn(min = LEAD), contentAlignment = if (leadWidth == LEAD) Alignment.Center else Alignment.CenterStart) { leading() }
            Spacer(Modifier.width(16.dp))
        }
        ContentTitle(
            title,
            Modifier.weight(1f),
            supporting = supporting?.takeIf { it.isNotBlank() },
            titleStyle = MaterialTheme.typography.titleMedium.copy(fontWeight = FontWeight.Medium),
            supportingStyle = MaterialTheme.typography.bodyMedium,
            titleColor = if (titleColor == Color.Unspecified) c.ink else titleColor,
            supportingColor = if (supportingColor == Color.Unspecified) c.inkSoft else supportingColor,
            titleModifier = Modifier.semantics { heading() }
        )
        if (trailing != null) {
            Spacer(Modifier.width(12.dp))
            trailing()
        }
    }
}

/** A tonal icon circle (40dp): the icon in [tint] on its own 14% wash. */
@Composable
internal fun IconCircle(icon: ImageVector, tint: Color, modifier: Modifier = Modifier, size: Dp = LEAD, filled: Boolean = false, onFilled: Color = Color.Unspecified) {
    Box(
        modifier.size(size).clip(CircleShape).background(if (filled) tint else hues.tint(tint)),
        contentAlignment = Alignment.Center
    ) {
        Icon(icon, contentDescription = null, tint = if (filled) onFilled else tint, modifier = Modifier.size(size * 0.55f))
    }
}

/** A Needs-you row's lead: the app's own icon (a circle), else the kind's glyph in a warm circle (something waits on you) or a violet one. */
@Composable
internal fun ItemLead(item: NowItem) {
    val c = circuitColors
    val visual = remember(item) { NowModel.visual(item) }
    when (visual) {
        is NowVisual.App -> NowTile(visual, size = LEAD, modifier = Modifier.clip(CircleShape))
        is NowVisual.Glyph -> IconCircle(visual.glyph.vector(), if (needsRing(item) || item.kind == "loops") c.warm else c.accent)
    }
}

/**
 * One row of "Needs you", in a group ([shape] joins it to the rows around
 * it): the lead, what it is (one line), who · when (one short line), and ONE
 * tonal button with the verb. A tap opens the item's page. Swipes: towards
 * the start = dismiss, towards the end = the card's own snooze (each only
 * when the card offers it; both answer with Undo). Swipe, open and the
 * actions are accessibility actions too.
 */
@Composable
fun NeedsRow(
    item: NowItem,
    draft: ItemDraft?,
    selected: Boolean,
    shape: Shape,
    handlers: NowHandlers,
    modifier: Modifier = Modifier
) {
    val c = circuitColors
    val actions = remember(item) { NowModel.rowActions(item) }
    val dismiss = actions.dismiss
    val snooze = actions.snooze
    val density = LocalDensity.current
    val threshold = with(density) { 96.dp.toPx() }
    val offset = remember(item.id) { Animatable(0f) }
    val scope = rememberCoroutineScope()
    val surface = MaterialTheme.colorScheme.surfaceContainerLow

    fun swipeOut(action: NowAction, direction: Float, width: Float) {
        scope.launch {
            offset.animateTo(direction * width, Motion.leave())
            handlers.perform(item, action, action === item.primary)
            delay(Motion.COMPLETE + 200L)
            offset.snapTo(0f)
        }
    }

    BoxWithConstraints(modifier.fillMaxWidth().clip(shape).clipToBounds()) {
        val width = constraints.maxWidth.toFloat()
        // What a swipe will do, revealed beside the row as it moves.
        if (offset.value != 0f) Row(Modifier.matchParentSize().padding(horizontal = 20.dp), verticalAlignment = Alignment.CenterVertically) {
            if (offset.value > 0f && snooze != null) Text("Snooze · " + snooze.label, style = MaterialTheme.typography.labelLarge, color = c.accent)
            Spacer(Modifier.weight(1f))
            if (offset.value < 0f && dismiss != null) Text(dismiss.label, style = MaterialTheme.typography.labelLarge, color = c.inkSoft)
        }
        Box(
            Modifier
                .fillMaxWidth()
                .offset { IntOffset(offset.value.roundToInt(), 0) }
                .clip(shape)
                .background(surface)
                .draggable(
                    orientation = Orientation.Horizontal,
                    state = rememberDraggableState { d ->
                        scope.launch {
                            val next = offset.value + d
                            // A side with nothing behind it only gives a little.
                            val min = if (dismiss == null) -threshold / 4 else -width
                            val max = if (snooze == null) threshold / 4 else width
                            offset.snapTo(next.coerceIn(min, max))
                        }
                    },
                    onDragStopped = {
                        when {
                            offset.value > threshold && snooze != null -> swipeOut(snooze, 1f, width)
                            offset.value < -threshold && dismiss != null -> swipeOut(dismiss, -1f, width)
                            else -> offset.animateTo(0f, Motion.base())
                        }
                    }
                )
                .semantics {
                    isTraversalGroup = true
                    customActions = buildList {
                        if (snooze != null) add(CustomAccessibilityAction("Snooze · ${snooze.label}") { handlers.perform(item, snooze, false); true })
                        if (dismiss != null) add(CustomAccessibilityAction(dismiss.label) { handlers.perform(item, dismiss, dismiss === item.primary); true })
                    }
                }
        ) {
            CompositionLocalProvider(LocalNodeSurface provides surface) {
                NowRowLayout(
                    title = if (NowModel.isApproval(item)) isolateRtlRuns(item.title) else item.title,
                    supporting = remember(item) { NowModel.shortMeta(item).takeIf { it.isNotEmpty() }?.let { io.github.ronganam.dana.ui.screens.common.isolatedParts(it) } },
                    leading = { ItemLead(item) },
                    selected = selected,
                    onClickLabel = "Open",
                    onClick = { handlers.open(item) },
                    trailing = actions.primary?.let { p ->
                        {
                            val verb = NowModel.rowVerb(item, p, draft)
                            TonalAction(verb) {
                                // An approval's row never sends: its page shows the exact words first.
                                if (NowModel.isApproval(item)) handlers.open(item) else handlers.perform(item, p, true)
                            }
                        }
                    }
                )
            }
        }
    }
}

/**
 * A run waiting for your OK, as a Needs-you row: the warm lead, what it is,
 * what it wants in words, and "Review" (its page has the buttons).
 */
@Composable
fun LiveWaitingRow(row: NowLiveRow, selected: Boolean, shape: Shape, handlers: LiveHandlers, modifier: Modifier = Modifier) {
    val c = circuitColors
    val review = handlers.review ?: handlers.open
    Box(modifier.fillMaxWidth().clip(shape).background(MaterialTheme.colorScheme.surfaceContainerLow)) {
        NowRowLayout(
            title = row.title,
            supporting = liveLineShown(row.line),
            leading = { IconCircle(row.glyph.vector(), c.warm) },
            selected = selected,
            onClickLabel = "Open",
            onClick = { review(row) },
            trailing = { TonalAction("Review") { review(row) } }
        )
    }
}

/**
 * A waiting run as a card on the warm surface (the tabletop frame): what it
 * wants to do and its buttons (the first filled, the second as text); Open
 * leads to its conversation.
 */
@Composable
fun LiveWaitingCard(row: NowLiveRow, shape: Shape, handlers: LiveHandlers, modifier: Modifier = Modifier) {
    val c = circuitColors
    Column(modifier.fillMaxWidth().padding(horizontal = NOW_GUTTER).clip(shape).background(c.warmSurface)) {
        CompositionLocalProvider(LocalNodeSurface provides c.warmSurface) {
            Row(
                Modifier.fillMaxWidth().clickable(onClickLabel = "Open") { handlers.open(row) }
                    .heightIn(min = 56.dp).padding(start = 16.dp, end = 16.dp, top = 10.dp, bottom = 4.dp),
                verticalAlignment = Alignment.CenterVertically
            ) {
                CircuitNode(NodeShape.RoundedSquare, NodeState.Waiting, size = NodeSize.Leading, icon = row.glyph.vector())
                Spacer(Modifier.width(12.dp))
                ContentTitle(
                    row.title,
                    Modifier.weight(1f),
                    supporting = NowLive.friendlyLine(row.line).takeIf { it.isNotBlank() },
                    titleStyle = MaterialTheme.typography.titleMedium.copy(fontWeight = FontWeight.SemiBold),
                    titleColor = c.ink,
                    supportingColor = c.inkSoft,
                    titleLines = 2,
                    supportingLines = 3,
                    titleModifier = Modifier.semantics { heading() }
                )
            }
            Row(
                Modifier.fillMaxWidth().padding(start = 16.dp + 32.dp + 12.dp - 4.dp, end = 12.dp, bottom = 8.dp),
                verticalAlignment = Alignment.CenterVertically
            ) {
                row.actions.forEachIndexed { i, a ->
                    if (i == 0) FilledAction(a.label) { handlers.act(row, a.id) } else TextAction(a.label, c.warm) { handlers.act(row, a.id) }
                }
                Spacer(Modifier.weight(1f))
                if (row.open.isNotBlank()) TextAction("Open", c.warm) { handlers.open(row) }
            }
        }
    }
}

/** The filled button of a region (48dp, the accent fill). */
@Composable
internal fun FilledAction(text: String, onClick: () -> Unit) {
    val c = circuitColors
    Box(
        Modifier
            .heightIn(min = 48.dp)
            .clip(RoundedCornerShape(24.dp))
            .background(io.github.ronganam.dana.ui.components.accentFill())
            .clickable(role = Role.Button, onClick = onClick)
            .padding(horizontal = 24.dp, vertical = 12.dp),
        contentAlignment = Alignment.Center
    ) {
        Text(text, style = MaterialTheme.typography.labelLarge.copy(textDirection = TextDirection.Content), color = c.onAccentFilled, maxLines = 1)
    }
}

/** A tonal button (the accent container): a row's one trailing verb. 40dp tall inside a 48dp touch target. */
@Composable
internal fun TonalAction(text: String, onClick: () -> Unit) {
    val c = circuitColors
    Box(
        Modifier
            .heightIn(min = 48.dp)
            .clip(RoundedCornerShape(24.dp))
            .clickable(role = Role.Button, onClick = onClick),
        contentAlignment = Alignment.Center
    ) {
        Box(
            Modifier
                .heightIn(min = 40.dp)
                .widthIn(max = 148.dp)
                .clip(RoundedCornerShape(20.dp))
                .background(c.accentTonal.copy(alpha = if (hues.dark) 0.85f else 1f))
                .padding(horizontal = 16.dp, vertical = 10.dp),
            contentAlignment = Alignment.Center
        ) {
            Text(
                text,
                style = MaterialTheme.typography.labelLarge.copy(textDirection = TextDirection.Content),
                color = c.onAccentTonal,
                maxLines = 1,
                overflow = TextOverflow.Ellipsis
            )
        }
    }
}

/** A text button (48dp touch): a page's other actions, a section's "Edit". */
@Composable
internal fun TextAction(text: String, color: Color, onClick: () -> Unit) {
    Box(
        Modifier
            .heightIn(min = 48.dp)
            .clip(RoundedCornerShape(24.dp))
            .clickable(role = Role.Button, onClick = onClick)
            .padding(horizontal = 12.dp, vertical = 10.dp),
        contentAlignment = Alignment.Center
    ) {
        Text(
            text,
            style = MaterialTheme.typography.labelLarge.copy(textDirection = TextDirection.Content),
            color = color,
            maxLines = 1,
            overflow = TextOverflow.Ellipsis
        )
    }
}

/**
 * Reply to a notification item right here, through its own reply button in
 * the shade: the app's quick replies (if it offers any), a field, Send.
 * Shown only while the notification can still be answered from the phone.
 */
@OptIn(ExperimentalLayoutApi::class)
@Composable
fun ReplyBox(item: NowItem, handlers: NowHandlers) {
    val c = circuitColors
    val n = item.notification
    val key = n?.key
    // Read live: what the shade can do now (the server's can_reply may be minutes old).
    val button = remember(key, item) { if (n == null) null else PhoneNotificationActions.replyButton(key) }
    val quick = remember(key, item) { if (button == null) emptyList() else PhoneNotificationActions.quickReplies(key) }
    var text by rememberSaveable(item.id) { mutableStateOf("") }
    if (n != null && button != null) {
        Column(Modifier.fillMaxWidth().padding(top = 16.dp)) {
            if (quick.isNotEmpty()) FlowRow(horizontalArrangement = Arrangement.spacedBy(4.dp)) {
                quick.forEach { q -> TextAction(q, c.accent) { text = q } }
            }
            Row(verticalAlignment = Alignment.CenterVertically) {
                BasicTextField(
                    value = text,
                    onValueChange = { text = it },
                    textStyle = MaterialTheme.typography.bodyLarge.copy(color = c.ink, textDirection = TextDirection.Content),
                    cursorBrush = SolidColor(c.accent),
                    maxLines = 4,
                    keyboardOptions = KeyboardOptions(capitalization = KeyboardCapitalization.Sentences, imeAction = ImeAction.Send),
                    keyboardActions = KeyboardActions(onSend = { if (text.isNotBlank()) { handlers.reply(item, text.trim()); text = "" } }),
                    modifier = Modifier.weight(1f),
                    decorationBox = { inner ->
                        Box(
                            Modifier.fillMaxWidth().heightIn(min = 56.dp).clip(RoundedCornerShape(28.dp))
                                .background(MaterialTheme.colorScheme.surfaceContainerHigh).padding(horizontal = 20.dp, vertical = 14.dp),
                            contentAlignment = Alignment.CenterStart
                        ) {
                            if (text.isEmpty()) Text("Write a reply", style = MaterialTheme.typography.bodyLarge, color = c.mute)
                            // The field fills its box, so typed Hebrew starts at the right.
                            Box(Modifier.fillMaxWidth(), propagateMinConstraints = true) { inner() }
                        }
                    }
                )
                if (text.isNotBlank()) {
                    Spacer(Modifier.width(8.dp))
                    FilledAction("Send") {
                        handlers.reply(item, text.trim())
                        text = ""
                    }
                }
            }
        }
    }
}

/** A glyph for a live activity's kind. */
internal fun LiveGlyph.vector(): ImageVector = when (this) {
    LiveGlyph.RUN -> Icons.Outlined.AutoMode
    LiveGlyph.CODE -> Icons.Outlined.Laptop
    LiveGlyph.TRAIN -> Icons.Outlined.Train
    LiveGlyph.BUS -> Icons.Outlined.DirectionsBus
    LiveGlyph.CAR -> Icons.Outlined.DirectionsCar
    LiveGlyph.TIMER -> Icons.Outlined.Timer
    LiveGlyph.OTHER -> Icons.Outlined.Sync
}

/** A live line as a row shows it: in words, each part isolated, read left to right (a Hebrew session name first doesn't flip it). */
internal fun liveLineShown(line: String): String? {
    val words = NowLive.friendlyLine(line).takeIf { it.isNotBlank() } ?: return null
    val iso = { s: String -> io.github.ronganam.dana.ui.components.isolate(s) }
    return "‎" + words.split(" · ").joinToString(" ‎·‎ ") { part ->
        val label = part.substringBefore(": ", "")
        if (label.isEmpty()) iso(part) else iso(label) + ":‎ " + iso(part.substringAfter(": "))
    }
}
