package io.github.ronganam.dana.ui.screens.day

import androidx.compose.animation.animateContentSize
import androidx.compose.animation.core.Animatable
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.gestures.Orientation
import androidx.compose.foundation.gestures.draggable
import androidx.compose.foundation.gestures.rememberDraggableState
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.BoxWithConstraints
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ExperimentalLayoutApi
import androidx.compose.foundation.layout.FlowRow
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.offset
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.outlined.ExpandMore
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.runtime.getValue
import androidx.compose.runtime.key
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.semantics.CustomAccessibilityAction
import androidx.compose.ui.semantics.customActions
import androidx.compose.ui.semantics.heading
import androidx.compose.ui.semantics.isTraversalGroup
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextDirection
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.IntOffset
import androidx.compose.ui.unit.dp
import io.github.ronganam.dana.data.models.NowAction
import io.github.ronganam.dana.data.models.NowBlock
import io.github.ronganam.dana.data.models.NowItem
import io.github.ronganam.dana.ui.components.ContentTitle
import io.github.ronganam.dana.ui.components.MenuEntry
import io.github.ronganam.dana.ui.components.OverflowMenu
import io.github.ronganam.dana.ui.components.circuit.LocalNodeSurface
import io.github.ronganam.dana.ui.components.contentEdge
import io.github.ronganam.dana.ui.components.isolateRtlRuns
import io.github.ronganam.dana.ui.screens.common.isolatedParts
import io.github.ronganam.dana.ui.screens.now.DecideBlock
import io.github.ronganam.dana.ui.screens.now.DraftBlock
import io.github.ronganam.dana.ui.screens.now.DraftModel
import io.github.ronganam.dana.ui.screens.now.TheirWords
import io.github.ronganam.dana.ui.screens.now.EvidenceBlock
import io.github.ronganam.dana.ui.screens.now.FilledAction
import io.github.ronganam.dana.ui.screens.now.ItemDraft
import io.github.ronganam.dana.ui.screens.now.ItemLead
import io.github.ronganam.dana.ui.screens.now.NowHandlers
import io.github.ronganam.dana.ui.screens.now.NowModel
import io.github.ronganam.dana.ui.screens.now.titleLines
import io.github.ronganam.dana.ui.screens.now.ReplyArea
import io.github.ronganam.dana.ui.screens.now.ReplyHandlers
import io.github.ronganam.dana.ui.screens.now.ReplyTarget
import io.github.ronganam.dana.ui.screens.now.answersHere
import io.github.ronganam.dana.ui.screens.now.TextAction
import io.github.ronganam.dana.ui.screens.now.isDecide
import io.github.ronganam.dana.ui.theme.Motion
import io.github.ronganam.dana.ui.theme.circuitColors
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch
import kotlin.math.roundToInt

private val CARD_SHAPE = RoundedCornerShape(20.dp)

/**
 * A card of the day's Now block. [open]: everything it says and can do, right
 * here ([CardBody]); closed: one line (its lead and its title). A tap on the
 * line opens it ([onToggle] null: it stays open, as an approval does). Swipes
 * towards the start dismiss, towards the end snooze, each only when the card
 * offers it; both are accessibility actions too and answer with Undo.
 */
@Composable
fun DayCard(
    item: NowItem,
    draft: ItemDraft?,
    open: Boolean,
    handlers: NowHandlers,
    modifier: Modifier = Modifier,
    /** What a card about several things asks, one by one: said under its closed line, so the count over the cards adds up. */
    holds: List<String> = emptyList(),
    onToggle: (() -> Unit)? = null
) {
    val c = circuitColors
    val surface = when {
        NowModel.isApproval(item) -> c.warmSurface
        open -> MaterialTheme.colorScheme.surfaceContainerHigh
        else -> MaterialTheme.colorScheme.surfaceContainerLow
    }
    Swipeable(item, handlers, surface, modifier) {
        CompositionLocalProvider(LocalNodeSurface provides surface) {
            Column(Modifier.fillMaxWidth().animateContentSize(Motion.base())) {
                if (open) CardBody(item, draft, handlers, onToggle) else ClosedLine(item, holds, onToggle)
            }
        }
    }
}

/** Closed: the lead and the title on one line, under a message who wrote it; the rest comes when it opens. */
@Composable
private fun ClosedLine(item: NowItem, holds: List<String>, onToggle: (() -> Unit)?) {
    val c = circuitColors
    Row(
        Modifier.fillMaxWidth()
            .then(if (onToggle != null) Modifier.clickable(onClickLabel = "Open", onClick = onToggle) else Modifier)
            .heightIn(min = 56.dp).padding(horizontal = 12.dp, vertical = 8.dp),
        verticalAlignment = Alignment.CenterVertically
    ) {
        ItemLead(item)
        Spacer(Modifier.width(12.dp))
        ContentTitle(
            item.title, supporting = holds.joinToString(" · ").ifBlank { NowModel.writer(item) },
            titleStyle = MaterialTheme.typography.titleMedium.copy(fontWeight = FontWeight.Medium),
            supportingStyle = MaterialTheme.typography.bodyMedium, titleLines = titleLines(), supportingLines = 2,
            titleColor = c.ink, supportingColor = c.inkSoft, modifier = Modifier.weight(1f)
        )
        Icon(Icons.Outlined.ExpandMore, contentDescription = null, tint = c.inkSoft, modifier = Modifier.padding(start = 8.dp).size(24.dp))
    }
}

/**
 * Everything a card says: the whole title, where it came from and why, the
 * evidence (an approval's exact words, whole), the choices, an answer Dana
 * prepared ([DraftBlock]: the words that go out, whole), the reply to a
 * notification ([ReplyArea]),
 * then its buttons: the one filled verb, up to two text ones, the rest under
 * ⋯ with "Fewer like this" and "Ask Dana about this".
 */
@OptIn(ExperimentalLayoutApi::class)
@Composable
private fun CardBody(item: NowItem, draft: ItemDraft?, handlers: NowHandlers, onToggle: (() -> Unit)?) {
    val c = circuitColors
    val approval = NowModel.isApproval(item)
    val actions = remember(item) { NowModel.rowActions(item) }
    // A prepared answer's Send is the card's one filled button; the card's own primary is then a text one.
    val drafts = remember(item) { NowModel.drafts(item) }
    // A notification: its reply is the area under its words, so opening its app is a plain button beside the others.
    val note = item.notification
    val target = remember(item) { note?.let { ReplyTarget(it.id, it.key, it.suggest, it.draft, it.app.orEmpty()) } }
    val replies = target != null && answersHere(target, handlers.suggested(target.id))
    val overflow = if (drafts.isEmpty()) actions.overflow else listOfNotNull(actions.primary) + actions.overflow
    val shown = overflow.take(if (drafts.isEmpty()) 2 else 3)
    val rest = overflow.drop(shown.size)
    val meta = remember(item) { NowModel.metaLine(item, true) }
    Row(
        Modifier.fillMaxWidth()
            .then(if (onToggle != null) Modifier.clickable(onClickLabel = "Close", onClick = onToggle) else Modifier)
            .padding(start = 12.dp, top = 12.dp, end = 4.dp),
        verticalAlignment = Alignment.Top
    ) {
        ItemLead(item)
        Spacer(Modifier.width(12.dp))
        ContentTitle(
            if (approval) isolateRtlRuns(item.title) else item.title,
            Modifier.weight(1f).heightIn(min = 40.dp),
            supporting = meta.takeIf { it.isNotEmpty() }?.let(::isolatedParts),
            titleStyle = MaterialTheme.typography.titleMedium.copy(fontWeight = FontWeight.Medium),
            titleColor = c.ink,
            supportingColor = c.inkSoft,
            titleLines = Int.MAX_VALUE,
            // An approval says all of what you asked for.
            supportingLines = if (NowModel.isApproval(item)) Int.MAX_VALUE else 3,
            titleModifier = Modifier.semantics { heading() }
        )
        OverflowMenu(
            rest.map { a -> MenuEntry(a.label) { handlers.perform(item, a, a === actions.primary) } } +
                listOfNotNull(
                    MenuEntry("Show in Messages") { handlers.details(item) }.takeIf { note != null },
                    MenuEntry("Fewer like this") { handlers.fewer(item) }.takeIf { NowModel.canFewer(item) },
                    MenuEntry("Ask Dana about this") { handlers.ask(item) }
                ),
            divideBefore = rest.size
        )
    }
    // With several prepared answers one is open: the one the user opened or typed in, else the first.
    var openDraft by rememberSaveable(item.id) { mutableStateOf<String?>(null) }
    val openLoop = DraftModel.openOne(drafts, openDraft, handlers.drafts.edit)
    val answer: @Composable (NowBlock.Draft) -> Unit = { d ->
        key(d.key) { DraftBlock(item.id, d, handlers.drafts, open = d.key == openLoop, onOpen = { openDraft = d.key }) }
    }
    Column(Modifier.fillMaxWidth().padding(horizontal = 16.dp)) {
        // Evidence that only repeats the title (a one-message chat bubble) is left out.
        NowModel.evidence(item).forEach { EvidenceBlock(it) }
        item.blocks.filter { it.isDecide() }.forEach { b ->
            DecideBlock(b, draft, { k, i -> handlers.choice(item, k, i) }, { k, i -> handlers.check(item, k, i) }) { o ->
                o.draft?.let { d ->
                    o.detail?.let { TheirWords(it) }
                    answer(d)
                }
            }
        }
        item.blocks.filterIsInstance<NowBlock.Draft>().forEach { answer(it) }
        // The chosen option's confirmation, so the primary says what will happen.
        NowModel.choiceBlocks(item).firstNotNullOfOrNull { b -> b.options.getOrNull(NowModel.chosenIndex(b, draft))?.message }?.let {
            Text(it, style = MaterialTheme.typography.bodyMedium, color = c.inkSoft, modifier = Modifier.padding(top = 8.dp))
        }
        if (target != null) ReplyArea(target, remember(handlers, item) { ReplyHandlers(handlers.drafts, handlers.suggested, handlers.want, { handlers.reply(item, it) }, { handlers.copy(item, it) }) })
    }
    val openApp = note?.let { NowAction("open", "Open ${it.app?.ifBlank { null } ?: "it"}", client = true) }
    val primary = when {
        drafts.isNotEmpty() || replies -> null
        openApp != null && actions.primary?.client == true -> openApp
        else -> actions.primary
    }
    if (primary != null || shown.isNotEmpty()) FlowRow(
        Modifier.fillMaxWidth().padding(start = if (primary != null) 12.dp else 4.dp, end = 12.dp, top = 12.dp, bottom = 12.dp),
        horizontalArrangement = Arrangement.spacedBy(4.dp),
        itemVerticalAlignment = Alignment.CenterVertically
    ) {
        primary?.let { p -> FilledAction(NowModel.primaryLabel(item, p, draft)) { handlers.perform(item, p, true) } }
        if (openApp != null && primary == null) TextAction(openApp.label, c.accent) { handlers.perform(item, openApp, false) }
        shown.forEach { a ->
            val own = a === actions.primary
            TextAction(if (own) NowModel.primaryLabel(item, a, draft) else a.label, if (approval) c.warm else c.accent) { handlers.perform(item, a, own) }
        }
    } else Spacer(Modifier.padding(top = 12.dp))
}

/** The swipes of a card: what each will do shows beside it as it moves. */
@Composable
private fun Swipeable(item: NowItem, handlers: NowHandlers, surface: Color, modifier: Modifier, content: @Composable () -> Unit) {
    val c = circuitColors
    val actions = remember(item) { NowModel.rowActions(item) }
    val dismiss = actions.dismiss
    val snooze = actions.snooze
    val threshold = with(LocalDensity.current) { 96.dp.toPx() }
    val offset = remember(item.id) { Animatable(0f) }
    val scope = rememberCoroutineScope()

    fun swipeOut(action: NowAction, direction: Float, width: Float) {
        scope.launch {
            offset.animateTo(direction * width, Motion.leave())
            handlers.perform(item, action, action === item.primary)
            delay(Motion.COMPLETE + 200L)
            offset.snapTo(0f)
        }
    }

    BoxWithConstraints(modifier.fillMaxWidth().clip(CARD_SHAPE)) {
        val width = constraints.maxWidth.toFloat()
        if (offset.value != 0f) Row(Modifier.matchParentSize().padding(horizontal = 20.dp), verticalAlignment = Alignment.CenterVertically) {
            if (offset.value > 0f && snooze != null) Text("Snooze · " + snooze.label, style = MaterialTheme.typography.labelLarge, color = c.accent)
            Spacer(Modifier.weight(1f))
            if (offset.value < 0f && dismiss != null) Text(dismiss.label, style = MaterialTheme.typography.labelLarge, color = c.inkSoft)
        }
        Box(
            Modifier
                .fillMaxWidth()
                .offset { IntOffset(offset.value.roundToInt(), 0) }
                .clip(CARD_SHAPE)
                .background(surface)
                .draggable(
                    orientation = Orientation.Horizontal,
                    state = rememberDraggableState { d ->
                        scope.launch {
                            // A side with nothing behind it only gives a little.
                            val min = if (dismiss == null) -threshold / 4 else -width
                            val max = if (snooze == null) threshold / 4 else width
                            offset.snapTo((offset.value + d).coerceIn(min, max))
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
        ) { content() }
    }
}
