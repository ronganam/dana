package io.github.ronganam.dana.ui.screens.ideas

import androidx.compose.animation.animateContentSize
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ColumnScope
import androidx.compose.foundation.layout.ExperimentalLayoutApi
import androidx.compose.foundation.layout.FlowRow
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.offset
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.layout.widthIn
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.selection.SelectionContainer
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.outlined.Reply
import androidx.compose.material.icons.outlined.CleaningServices
import androidx.compose.material.icons.outlined.Description
import androidx.compose.material.icons.outlined.Event
import androidx.compose.material.icons.outlined.ExpandLess
import androidx.compose.material.icons.outlined.ExpandMore
import androidx.compose.material.icons.outlined.FamilyRestroom
import androidx.compose.material.icons.outlined.FavoriteBorder
import androidx.compose.material.icons.outlined.FlightTakeoff
import androidx.compose.material.icons.outlined.Home
import androidx.compose.material.icons.outlined.Lightbulb
import androidx.compose.material.icons.outlined.NotificationsNone
import androidx.compose.material.icons.outlined.Payments
import androidx.compose.material.icons.outlined.ShoppingCart
import androidx.compose.material.icons.outlined.WorkOutline
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.DropdownMenu
import androidx.compose.material3.DropdownMenuItem
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.key
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.draw.clipToBounds
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.layout.layout
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.semantics.LiveRegionMode
import androidx.compose.ui.semantics.heading
import androidx.compose.ui.semantics.liveRegion
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.semantics.stateDescription
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.text.style.TextDirection
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.lifecycle.Lifecycle
import androidx.lifecycle.compose.LocalLifecycleOwner
import androidx.lifecycle.repeatOnLifecycle
import io.github.ronganam.dana.data.models.Idea
import io.github.ronganam.dana.data.models.IdeaCall
import io.github.ronganam.dana.data.models.IdeaReason
import io.github.ronganam.dana.data.models.IdeaStep
import io.github.ronganam.dana.data.models.IdeasAnswer
import io.github.ronganam.dana.data.models.LineIdeas
import io.github.ronganam.dana.ui.components.ContentTitle
import io.github.ronganam.dana.ui.components.DanaFigure
import io.github.ronganam.dana.ui.components.circuit.PageHeader
import io.github.ronganam.dana.ui.components.isolateRtlRuns
import io.github.ronganam.dana.ui.screens.MarkdownText
import io.github.ronganam.dana.ui.screens.common.LoadingLine
import io.github.ronganam.dana.ui.screens.day.DayText
import io.github.ronganam.dana.ui.screens.now.AnswerSwitch
import io.github.ronganam.dana.ui.screens.now.FilledAction
import io.github.ronganam.dana.ui.screens.now.IconCircle
import io.github.ronganam.dana.ui.screens.now.ReplyField
import io.github.ronganam.dana.ui.screens.now.TextAction
import io.github.ronganam.dana.ui.screens.now.titleLines
import io.github.ronganam.dana.ui.theme.Motion
import io.github.ronganam.dana.ui.theme.circuitColors
import kotlinx.coroutines.delay
import java.time.LocalDateTime

/** Everything the ideas' page shows and does, read once by its destination (`rememberIdeas`). */
class IdeasUi(
    val shown: LineIdeas,
    /** Null until the page was read whole. */
    val all: IdeasAnswer? = null,
    val failed: Boolean = false,
    /** The idea the user opened; null: the first. */
    val open: String? = null,
    val after: IdeaAfter? = null,
    /** "Look now" was tapped, or she is looking. */
    val looking: Boolean = false,
    val edit: (String) -> IdeaEdit? = { null },
    val actions: IdeasActions = IdeasActions()
)

class IdeasActions(
    /** On screen (true) or not: read whole, and again while Dana looks. */
    val shown: (Boolean) -> Unit = {},
    val seen: (List<String>) -> Unit = {},
    val open: (String) -> Unit = {},
    val choose: (Idea, Int) -> Unit = { _, _ -> },
    val type: (Idea, String) -> Unit = { _, _ -> },
    val doStep: (Idea) -> Unit = {},
    val later: (Idea, String) -> Unit = { _, _ -> },
    val no: (Idea, IdeaReason?) -> Unit = { _, _ -> },
    val undoNo: () -> Unit = {},
    val reopen: (Idea) -> Unit = {},
    val ask: (Idea) -> Unit = {},
    val lookNow: () -> Unit = {},
    /** The screen of what every look read and left out. */
    val looks: () -> Unit = {}
)

/** Long enough on screen to have been seen. */
private const val SEEN_MS = 1_000L

/**
 * What Dana suggests (server docs/looks.md): one idea open, whole, with its step ready to be done; the others one line
 * each, opened in place. Under them, quiet: what was put off, what became of the last ones, and when Dana looked.
 * [onBack]: a page over the Day or in the Library (folded); null beside them.
 */
@Composable
fun IdeasPage(ui: IdeasUi, onBack: (() -> Unit)?) {
    val c = circuitColors
    val ideas = ui.shown.items
    val ids = ideas.map { it.id }
    val lifecycle = LocalLifecycleOwner.current.lifecycle
    LaunchedEffect(lifecycle) {
        lifecycle.repeatOnLifecycle(Lifecycle.State.RESUMED) {
            ui.actions.shown(true)
            try { kotlinx.coroutines.awaitCancellation() } finally { ui.actions.shown(false) }
        }
    }
    LaunchedEffect(lifecycle, ids) {
        lifecycle.repeatOnLifecycle(Lifecycle.State.RESUMED) { delay(SEEN_MS); if (ids.isNotEmpty()) ui.actions.seen(ids) }
    }
    Column(Modifier.fillMaxSize().verticalScroll(rememberScrollState()).padding(bottom = 24.dp), horizontalAlignment = Alignment.CenterHorizontally) {
        PageHeader("Dana suggests", onBack)
        Column(Modifier.widthIn(max = 640.dp).fillMaxWidth().padding(horizontal = 8.dp, vertical = 4.dp), verticalArrangement = Arrangement.spacedBy(4.dp)) {
            val openId = IdeaModel.openOne(ideas, ui.open)
            val after = ui.after
            if (ideas.isEmpty() && after == null) {
                if (ui.all == null && !ui.failed) LoadingLine() else Empty(ui)
            }
            ideas.forEachIndexed { i, idea ->
                if (after?.at == i) key("after" + after.idea.id) { After(after, ui) }
                key(idea.id) {
                    if (idea.id == openId) OpenIdea(idea, ui.edit(idea.id), ui) else ClosedIdea(idea) { ui.actions.open(idea.id) }
                }
            }
            if (after != null && after.at >= ideas.size) key("after" + after.idea.id) { After(after, ui) }
            val putOff = ui.all?.putOff.orEmpty()
            val before = ui.all?.before.orEmpty().filter { it.id != after?.idea?.id }
            if (putOff.isNotEmpty() || before.isNotEmpty()) Spacer(Modifier.size(16.dp))
            if (putOff.isNotEmpty()) Past("Put off", putOff, "Show now", ui)
            if (before.isNotEmpty()) Past("Before", before, "Show again", ui)
            Footer(ui)
        }
    }
}

// --- One idea ----------------------------------------------------------------------------------------------

/** One line: what kind, what, and until when; a tap opens it in its place. */
@Composable
private fun ClosedIdea(idea: Idea, onOpen: () -> Unit) {
    val c = circuitColors
    Row(
        Modifier.fillMaxWidth().clip(CARD).background(MaterialTheme.colorScheme.surfaceContainerLow).clickable(onClickLabel = "Open", onClick = onOpen)
            .heightIn(min = 64.dp).padding(horizontal = 12.dp, vertical = 8.dp),
        verticalAlignment = Alignment.CenterVertically
    ) {
        IconCircle(kindIcon(idea.kind), c.accent)
        Spacer(Modifier.width(12.dp))
        ContentTitle(
            idea.title, Modifier.weight(1f), supporting = idea.byText.ifBlank { null },
            titleStyle = DayText.small.copy(fontWeight = FontWeight.SemiBold), supportingStyle = DayText.small,
            titleLines = maxOf(2, titleLines()), titleColor = c.ink, supportingColor = c.inkSoft
        )
        Icon(Icons.Outlined.ExpandMore, contentDescription = null, tint = c.inkSoft, modifier = Modifier.padding(start = 8.dp).size(24.dp))
    }
}

/** An idea whole: why, what it rests on, what there is to read, the step exactly as it will be done, then its buttons. */
@OptIn(ExperimentalLayoutApi::class)
@Composable
private fun OpenIdea(idea: Idea, edit: IdeaEdit?, ui: IdeasUi) {
    val c = circuitColors
    val busy = edit?.busy == true
    Column(Modifier.fillMaxWidth().clip(CARD).background(MaterialTheme.colorScheme.surfaceContainerHigh).padding(16.dp)) {
        Row(verticalAlignment = Alignment.Top) {
            IconCircle(kindIcon(idea.kind), c.accent)
            Spacer(Modifier.width(12.dp))
            Text(
                idea.title, style = DayText.main.copy(textDirection = TextDirection.Content, textAlign = TextAlign.Start), color = c.ink,
                modifier = Modifier.weight(1f).padding(top = 7.dp).semantics { heading() }
            )
        }
        if (idea.why.isNotBlank()) Words(idea.why, Modifier.padding(top = 12.dp))
        val quiet = IdeaModel.quietLine(idea)
        if (quiet.isNotBlank()) Text(quiet, style = DayText.small, color = c.inkSoft, modifier = Modifier.fillMaxWidth().padding(top = 6.dp))
        if (idea.page.isNotBlank()) Prepared(idea)
        val step = IdeaModel.step(idea, edit)
        if (step != null) {
            if (idea.steps.size > 1) Box(Modifier.padding(top = 16.dp)) {
                AnswerSwitch(idea.steps.map { it.label.ifBlank { it.button } }, IdeaModel.index(idea, edit), enabled = !busy) { ui.actions.choose(idea, it) }
            }
            Step(idea, step, IdeaModel.text(idea, edit), busy, ui)
        }
        val wrong = edit?.failed.orEmpty().ifBlank { idea.result }
        if (wrong.isNotBlank() && !busy) Text(
            wrong, style = DayText.small.copy(textDirection = TextDirection.Content), color = MaterialTheme.colorScheme.error,
            modifier = Modifier.fillMaxWidth().padding(top = 12.dp).semantics { liveRegion = LiveRegionMode.Polite }
        )
        FlowRow(
            Modifier.fillMaxWidth().padding(top = 16.dp).then(if (step == null) Modifier.offset(x = (-12).dp) else Modifier),
            horizontalArrangement = Arrangement.spacedBy(4.dp), itemVerticalAlignment = Alignment.CenterVertically
        ) {
            if (step != null) FilledAction(
                if (busy) (if (step.sends) "Sending…" else "Doing it…") else step.button, enabled = IdeaModel.canDo(idea, edit),
                spoken = "${step.button}: ${step.calls.joinToString(", ") { it.title }}".takeIf { !busy && step.calls.isNotEmpty() }
            ) { ui.actions.doStep(idea) }
            // Nothing to tap once: talking about it is the way on.
            TextAction("Ask Dana", c.accent, enabled = !busy) { ui.actions.ask(idea) }
            Later(ui, enabled = !busy) { ui.actions.later(idea, it) }
            TextAction("No", c.inkSoft, enabled = !busy, spoken = "No, not this") { ui.actions.no(idea, null) }
        }
    }
}

/** What the step does, all of it: each thing's title, its words (a message's in a field to edit) and its facts. */
@Composable
private fun Step(idea: Idea, step: IdeaStep, text: String?, busy: Boolean, ui: IdeasUi) {
    val c = circuitColors
    val editable = if (text == null) -1 else step.calls.indexOfFirst { it.body == step.text }.coerceAtLeast(0)
    Column(Modifier.fillMaxWidth().padding(top = 16.dp), verticalArrangement = Arrangement.spacedBy(16.dp)) {
        step.calls.forEachIndexed { i, call ->
            Column(Modifier.fillMaxWidth()) {
                Text(
                    isolateRtlRuns(call.title), style = DayText.small.copy(fontWeight = FontWeight.SemiBold, textDirection = TextDirection.ContentOrLtr, textAlign = TextAlign.Left),
                    color = c.ink, modifier = Modifier.fillMaxWidth()
                )
                if (i == editable && text != null) Box(Modifier.padding(top = 8.dp)) {
                    ReplyField(text, spoken = call.title, placeholder = "Write your message", enabled = !busy) { ui.actions.type(idea, it) }
                } else if (call.body.isNotBlank()) Box(
                    Modifier.fillMaxWidth().padding(top = 8.dp).clip(RoundedCornerShape(16.dp)).background(MaterialTheme.colorScheme.surfaceContainerHighest).padding(horizontal = 16.dp, vertical = 12.dp)
                ) { Words(call.body) }
                Facts(call)
            }
        }
    }
}

@Composable
private fun ColumnScope.Facts(call: IdeaCall) {
    val c = circuitColors
    call.facts.forEach { (name, value) ->
        Row(Modifier.fillMaxWidth().padding(top = 6.dp)) {
            Text(name, style = DayText.small, color = c.inkSoft, modifier = Modifier.padding(end = 12.dp).widthIn(min = 56.dp))
            Text(IdeaModel.fact(value), style = DayText.small.copy(textDirection = TextDirection.Content, textAlign = TextAlign.Left), color = c.ink, modifier = Modifier.weight(1f))
        }
    }
}

/** What Dana prepared to read: its first lines, and all of it on demand. */
@Composable
private fun Prepared(idea: Idea) {
    val c = circuitColors
    var all by rememberSaveable(idea.id) { mutableStateOf(false) }
    var long by rememberSaveable(idea.id) { mutableStateOf(false) }
    val fold = with(LocalDensity.current) { (20.sp.toDp() * 8 + 16.dp).roundToPx() }
    Column(
        Modifier.fillMaxWidth().padding(top = 12.dp).clip(RoundedCornerShape(16.dp)).background(MaterialTheme.colorScheme.surfaceContainerHighest)
    ) {
        SelectionContainer(
            Modifier.fillMaxWidth().animateContentSize(Motion.base()).clipToBounds().layout { m, constraints ->
                val p = m.measure(constraints.copy(maxHeight = androidx.compose.ui.unit.Constraints.Infinity))
                // A line or two more is not worth a button.
                val over = p.height > fold * 5 / 4
                if (over != long) long = over
                layout(p.width, if (over && !all) fold else p.height) { p.place(0, 0) }
            }.padding(start = 16.dp, end = 16.dp, top = 12.dp, bottom = 12.dp)
        ) { MarkdownText(idea.page, c.ink, DayText.small, Modifier.fillMaxWidth()) }
        if (long) Box(Modifier.padding(start = 4.dp)) { TextAction(if (all) "Show less" else "Read it all", c.accent) { all = !all } }
    }
}

/** When it should come back. */
@Composable
private fun Later(ui: IdeasUi, enabled: Boolean, onPick: (String) -> Unit) {
    var open by rememberSaveable { mutableStateOf(false) }
    Box {
        TextAction("Later", circuitColors.accent, enabled = enabled) { open = true }
        DropdownMenu(open, onDismissRequest = { open = false }, shape = RoundedCornerShape(16.dp), containerColor = MaterialTheme.colorScheme.surfaceContainerHighest) {
            ui.shown.later.forEach { l ->
                DropdownMenuItem(text = { Text(l.label, style = DayText.small, color = circuitColors.ink) }, onClick = { open = false; onPick(l.until) })
            }
        }
    }
}

/** In the place of one just refused: its way back, and why it was no good, one tap each and never asked for. */
@OptIn(ExperimentalLayoutApi::class)
@Composable
private fun After(after: IdeaAfter, ui: IdeasUi) {
    val c = circuitColors
    val busy = ui.edit(after.idea.id)?.busy == true
    Column(Modifier.fillMaxWidth().padding(horizontal = 16.dp, vertical = 4.dp).semantics { liveRegion = LiveRegionMode.Polite }) {
        Row(verticalAlignment = Alignment.CenterVertically) {
            ContentTitle(
                after.idea.title, Modifier.weight(1f), supporting = after.message, titleStyle = DayText.small, supportingStyle = DayText.small,
                titleColor = c.inkSoft, supportingColor = c.ink
            )
            if (after.undoId != null) TextAction("Undo", c.accent, spoken = "Undo: ${after.idea.title}") { ui.actions.undoNo() }
        }
        if (!after.answered) FlowRow(Modifier.offset(x = (-12).dp)) {
            ui.shown.reasons.forEach { r -> TextAction(r.label, c.inkSoft, enabled = !busy) { ui.actions.no(after.idea, r) } }
        }
    }
}

// --- Under them ----------------------------------------------------------------------------------------------

/** What is no longer here, folded: a tap on one says why it was suggested, its button shows it again. */
@Composable
private fun Past(title: String, ideas: List<Idea>, again: String, ui: IdeasUi) {
    val c = circuitColors
    // A link to one of them opens it here.
    val linked = ideas.any { it.id == ui.open }
    var open by rememberSaveable(title, linked) { mutableStateOf(linked) }
    var picked by rememberSaveable(title, linked) { mutableStateOf(ui.open.takeIf { linked }) }
    Column(Modifier.fillMaxWidth().clip(CARD).background(MaterialTheme.colorScheme.surfaceContainerLow)) {
        Row(
            Modifier.fillMaxWidth().clickable(onClickLabel = if (open) "Close" else "Open") { open = !open }.semantics { stateDescription = if (open) "Open" else "Closed" }
                .heightIn(min = 48.dp).padding(horizontal = 16.dp),
            verticalAlignment = Alignment.CenterVertically
        ) {
            Text(title, style = DayText.small.copy(fontWeight = FontWeight.SemiBold), color = c.ink, modifier = Modifier.semantics { heading() })
            Text(ideas.size.toString(), style = DayText.small, color = c.inkSoft, modifier = Modifier.weight(1f).padding(start = 10.dp))
            Icon(if (open) Icons.Outlined.ExpandLess else Icons.Outlined.ExpandMore, contentDescription = null, tint = c.inkSoft, modifier = Modifier.size(24.dp))
        }
        if (open) ideas.forEach { idea ->
            key(idea.id) {
                val whole = picked == idea.id
                Row(
                    Modifier.fillMaxWidth().clickable(onClickLabel = if (whole) "Close" else "Open") { picked = idea.id.takeIf { !whole } }
                        .heightIn(min = 56.dp).padding(start = 16.dp, end = 4.dp, top = 6.dp, bottom = 6.dp),
                    verticalAlignment = Alignment.CenterVertically
                ) {
                    Icon(kindIcon(idea.kind), contentDescription = null, tint = c.inkSoft, modifier = Modifier.size(20.dp))
                    Spacer(Modifier.width(12.dp))
                    Column(Modifier.weight(1f)) {
                        ContentTitle(
                            idea.title, supporting = IdeaModel.pastWords(idea), titleStyle = DayText.small, supportingStyle = DayText.small,
                            titleColor = c.ink, supportingColor = c.inkSoft, titleLines = if (whole) 6 else titleLines(), supportingLines = 2
                        )
                        if (whole && idea.why.isNotBlank()) Words(idea.why, Modifier.padding(top = 6.dp))
                    }
                    if (IdeaModel.canReopen(idea)) TextAction(again, c.accent, enabled = ui.edit(idea.id)?.busy != true, spoken = "$again: ${idea.title}") { ui.actions.reopen(idea) }
                    else Spacer(Modifier.width(12.dp))
                }
            }
        }
        if (open) Spacer(Modifier.size(8.dp))
    }
}

/** When Dana last went over everything, to do it now, and what she looks at. */
@OptIn(ExperimentalLayoutApi::class)
@Composable
private fun Footer(ui: IdeasUi) {
    val c = circuitColors
    val all = ui.all
    FlowRow(Modifier.fillMaxWidth().padding(start = 16.dp, end = 4.dp, top = 12.dp), itemVerticalAlignment = Alignment.CenterVertically) {
        if (ui.looking) Row(Modifier.heightIn(min = 48.dp).semantics { liveRegion = LiveRegionMode.Polite }, verticalAlignment = Alignment.CenterVertically) {
            CircularProgressIndicator(Modifier.size(16.dp), strokeWidth = 2.dp, color = c.accent)
            Text("Going over everything. A few minutes.", style = DayText.small, color = c.inkSoft, modifier = Modifier.padding(start = 10.dp, end = 12.dp))
        }
        else if (all != null) {
            Text(IdeaModel.lookedWords(all.last, LocalDateTime.now()), style = DayText.small, color = c.inkSoft)
            TextAction("Look now", c.accent) { ui.actions.lookNow() }
        }
        else if (ui.failed) Text("Can't reach Dana.", style = DayText.small, color = c.inkSoft, modifier = Modifier.padding(end = 12.dp))
        TextAction("What Dana looks at", c.accent) { ui.actions.looks() }
    }
}

/** Nothing to suggest: Dana, one line, and when there will be. */
@Composable
private fun Empty(ui: IdeasUi) {
    val c = circuitColors
    Column(Modifier.fillMaxWidth().padding(top = 56.dp, bottom = 32.dp, start = 24.dp, end = 24.dp), horizontalAlignment = Alignment.CenterHorizontally) {
        DanaFigure(MaterialTheme.colorScheme.surfaceContainerHighest, c.accent, size = 96.dp)
        Text(
            if (ui.all == null) "Can't reach Dana right now." else "Nothing to suggest right now.",
            style = DayText.plain, color = c.ink, textAlign = TextAlign.Center, modifier = Modifier.padding(top = 20.dp)
        )
        if (ui.all != null) Text(
            "A few times a day I go over everything, and say something only when it is worth it.",
            style = DayText.small, color = c.inkSoft, textAlign = TextAlign.Center, modifier = Modifier.padding(top = 6.dp).widthIn(max = 360.dp)
        )
    }
}

/** A paragraph in its own direction. */
@Composable
private fun Words(text: String, modifier: Modifier = Modifier) = Text(
    text, style = DayText.small.copy(textDirection = TextDirection.Content, textAlign = TextAlign.Start), color = circuitColors.ink, modifier = modifier.fillMaxWidth()
)

private val CARD = RoundedCornerShape(20.dp)

internal fun kindIcon(kind: String): ImageVector = when (kind) {
    "reply" -> Icons.AutoMirrored.Outlined.Reply
    "plan" -> Icons.Outlined.Event
    "remind" -> Icons.Outlined.NotificationsNone
    "money" -> Icons.Outlined.Payments
    "family" -> Icons.Outlined.FamilyRestroom
    "home" -> Icons.Outlined.Home
    "health" -> Icons.Outlined.FavoriteBorder
    "buy" -> Icons.Outlined.ShoppingCart
    "prepare" -> Icons.Outlined.Description
    "tidy" -> Icons.Outlined.CleaningServices
    "travel" -> Icons.Outlined.FlightTakeoff
    "work" -> Icons.Outlined.WorkOutline
    else -> Icons.Outlined.Lightbulb
}
