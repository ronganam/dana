package io.github.ronganam.dana.ui.screens.loops

import android.content.Context
import android.content.Intent
import androidx.compose.animation.animateContentSize
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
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
import androidx.compose.material.icons.automirrored.outlined.Chat
import androidx.compose.material.icons.outlined.Call
import androidx.compose.material.icons.outlined.RadioButtonUnchecked
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.key
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.semantics.heading
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.text.style.TextDirection
import androidx.compose.ui.unit.dp
import androidx.core.net.toUri
import io.github.ronganam.dana.data.models.Loop
import io.github.ronganam.dana.ui.components.ContentTitle
import io.github.ronganam.dana.ui.components.HueInitials
import io.github.ronganam.dana.ui.components.MenuEntry
import io.github.ronganam.dana.ui.components.OverflowMenu
import io.github.ronganam.dana.ui.components.circuit.LocalNodeSurface
import io.github.ronganam.dana.ui.components.isolate
import io.github.ronganam.dana.ui.components.quoted
import io.github.ronganam.dana.ui.screens.common.isolatedParts
import io.github.ronganam.dana.ui.screens.now.DraftBlock
import io.github.ronganam.dana.ui.screens.now.DraftHandlers
import io.github.ronganam.dana.ui.screens.now.DraftModel
import io.github.ronganam.dana.ui.screens.now.FilledAction
import io.github.ronganam.dana.ui.screens.now.TextAction
import io.github.ronganam.dana.ui.screens.now.TonalAction
import io.github.ronganam.dana.ui.theme.Motion
import io.github.ronganam.dana.ui.theme.circuitColors
import io.github.ronganam.dana.ui.viewmodels.MainViewModel
import io.github.ronganam.dana.ui.viewmodels.ThreadContext

/** What the user can do with who waits, on the Waiting screen and on the Day. */
class WaitingHandlers(
    val act: (Loop, action: String, minutes: Int?) -> Unit = { _, _, _ -> },
    val drafts: DraftHandlers = DraftHandlers(),
    /** Have Dana write an answer where there is none. */
    val suggest: (Loop) -> Unit = {},
    val person: (String) -> Unit = {},
    val call: (String) -> Unit = {},
    val dial: (String) -> Unit = {},
    val chat: (String) -> Unit = {},
    /** The message itself, in Messages. */
    val message: (String) -> Unit = {},
    /** The whole Waiting screen. */
    val all: () -> Unit = {}
)

@Composable
fun rememberWaitingHandlers(viewModel: MainViewModel): WaitingHandlers {
    val context = LocalContext.current
    return remember(viewModel, context) {
        val shell = viewModel.shellController
        val replies = viewModel.nowController.replies
        WaitingHandlers(
            act = viewModel.loopsController::act,
            drafts = DraftHandlers(
                edit = replies::edit,
                type = { _, d, text -> replies.type(d, text) },
                choose = { _, d, i -> replies.choose(d, i) },
                send = replies::send,
                another = replies::another,
                find = { d -> shell.openThread(ThreadContext("loop", d.loopId, d.to)) }
            ),
            suggest = viewModel.loopsController::suggest,
            person = viewModel::openPerson,
            call = viewModel::openCall,
            dial = { phone -> open(context, Intent(Intent.ACTION_DIAL, "tel:$phone".toUri())) { viewModel.nowController.notice("No phone app here") } },
            chat = { link -> open(context, Intent(Intent.ACTION_VIEW, link.toUri())) { viewModel.nowController.notice("Couldn't open WhatsApp") } },
            message = shell::openNotifItem,
            all = { shell.fromDay(item = false) { shell.openRoute("loops") } }
        )
    }
}

private fun open(context: Context, intent: Intent, failed: () -> Unit) {
    if (runCatching { context.startActivity(intent.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)) }.isFailure) failed()
}

private val CARD = RoundedCornerShape(24.dp)

/**
 * One person and everything open with them: their name with a call and their
 * chat beside it, then each thing by what it is. A message is a bubble with
 * the answer under it, ready to send; a missed call has "Call back"; a promise
 * has a round check. [lead]: the first person, whose first button is the
 * filled one. [writing]: the loops Dana writes an answer for right now.
 */
@Composable
fun WaitingPersonCard(p: WaitingPerson, h: WaitingHandlers, writing: Set<String>, lead: Boolean, modifier: Modifier = Modifier) {
    val c = circuitColors
    val surface = MaterialTheme.colorScheme.surfaceContainerLow
    CompositionLocalProvider(LocalNodeSurface provides surface) {
        Column(modifier.fillMaxWidth().clip(CARD).background(surface).animateContentSize(Motion.base()).padding(bottom = 12.dp)) {
            Row(Modifier.fillMaxWidth().padding(end = 4.dp), verticalAlignment = Alignment.CenterVertically) {
                Row(
                    Modifier.weight(1f)
                        .then(p.personId?.let { id -> Modifier.clickable(onClickLabel = "Open the person") { h.person(id) } } ?: Modifier)
                        .heightIn(min = 64.dp).padding(start = 16.dp, top = 12.dp, bottom = 8.dp, end = 8.dp),
                    verticalAlignment = Alignment.CenterVertically
                ) {
                    HueInitials(p.name, size = 40.dp)
                    Spacer(Modifier.width(12.dp))
                    ContentTitle(
                        p.name, titleStyle = MaterialTheme.typography.titleMedium.copy(fontWeight = FontWeight.Medium), titleColor = c.ink, titleLines = 2,
                        supporting = p.loops.singleOrNull()?.let { isolatedParts(WaitingModel.line(it)) }, supportingColor = c.inkSoft, supportingLines = 2,
                        titleModifier = Modifier.semantics { heading() }
                    )
                }
                // What the one thing's own button does is not offered twice.
                val only = p.loops.singleOrNull()
                p.phone?.takeIf { only?.source != "missed_call" }?.let { n -> IconButton(onClick = { h.dial(n) }, Modifier.size(48.dp)) { Icon(Icons.Outlined.Call, "Call ${p.name}", tint = c.accent) } }
                p.chat?.takeIf { only == null || !opensChat(only, p) || WaitingModel.kind(only) == WaitingKind.PROMISE }?.let { l -> IconButton(onClick = { h.chat(l) }, Modifier.size(48.dp)) { Icon(Icons.AutoMirrored.Outlined.Chat, "Open the chat with ${p.name}", tint = c.accent) } }
            }
            // Of several prepared answers one is open: the one picked or typed in, else the first.
            var picked by rememberSaveable(p.key) { mutableStateOf<String?>(null) }
            val open = DraftModel.openOne(p.loops.mapNotNull { it.draft }, picked, h.drafts.edit)
            p.loops.forEachIndexed { i, l ->
                key(l.id) {
                    if (i > 0) Spacer(Modifier.heightIn(min = 16.dp))
                    // With several things each says where it came from.
                    val line = if (p.loops.size > 1) isolatedParts(WaitingModel.line(l)) else null
                    if (WaitingModel.kind(l) == WaitingKind.PROMISE) Promise(l, line, h)
                    else Asked(l, line, p, h, writing = l.id in writing, filled = lead && i == 0, open = l.draft?.key == open) { picked = l.draft?.key }
                }
            }
        }
    }
}

/** A message or a missed call: what they said, then how to answer. */
@OptIn(ExperimentalLayoutApi::class)
@Composable
private fun Asked(l: Loop, line: String?, p: WaitingPerson, h: WaitingHandlers, writing: Boolean, filled: Boolean, open: Boolean, onOpen: () -> Unit) {
    val c = circuitColors
    Column(Modifier.fillMaxWidth().padding(horizontal = 16.dp)) {
        line?.let { Line(it) }
        if (l.detail.isNotBlank()) Bubble(l.detail)
        l.proposal?.let { Proposal(l, it, h) }
        l.draft?.let { d -> DraftBlock(l.cardId, d, h.drafts, open = open, onOpen = onOpen, addressed = d.to != p.name) }
        val missed = l.source == "missed_call"
        val first: Pair<String, () -> Unit>? = if (l.draft != null) null else when {
            missed -> l.phone?.let { n -> "Call back" to { h.dial(n) } }
            opensChat(l, p) -> "Open WhatsApp" to { p.chat?.let(h.chat); Unit }
            l.source == "notification" && l.sourceId != null -> "Open the message" to { h.message(l.sourceId) }
            else -> null
        }
        val button: @Composable () -> Unit = { first?.let { (words, run) -> if (filled) FilledAction(words, onClick = run) else TonalAction(words, run) } }
        if (l.draft == null && !missed) FlowRow(Modifier.fillMaxWidth().padding(top = 12.dp).textEdge(first == null), horizontalArrangement = Arrangement.spacedBy(4.dp), itemVerticalAlignment = Alignment.CenterVertically) {
            button()
            TextAction(if (writing) "Writing…" else "Suggest a reply", c.accent, enabled = !writing) { h.suggest(l) }
        }
        // How it ends without an answer, on one line with the rest of what can be done.
        Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically) {
            FlowRow(Modifier.weight(1f).textEdge(!missed || first == null), horizontalArrangement = Arrangement.spacedBy(4.dp), itemVerticalAlignment = Alignment.CenterVertically) {
                if (missed) button()
                TextAction(if (missed) "Done" else "No answer needed", c.accent) { h.act(l, "done", null) }
                TextAction("Tomorrow", c.accent, spoken = "Remind me tomorrow") { h.act(l, "snooze", null) }
            }
            Box(Modifier.offset(x = 12.dp)) { More(l, h, tomorrow = false) }
        }
    }
}

/** A row that starts with a text button: the button's own padding goes outside, so its words stand on the card's edge. */
private fun Modifier.textEdge(on: Boolean): Modifier = if (on) offset(x = (-12).dp) else this

/** Its first button is their chat. */
private fun opensChat(l: Loop, p: WaitingPerson): Boolean = l.draft == null && l.source != "missed_call" && l.app == "WhatsApp" && p.chat != null

/** Something one of the two said they would do: a round check, what it is, the words it came from. */
@Composable
private fun Promise(l: Loop, line: String?, h: WaitingHandlers) {
    val c = circuitColors
    Row(Modifier.fillMaxWidth().padding(start = 12.dp, end = 4.dp), verticalAlignment = Alignment.Top) {
        IconButton(onClick = { h.act(l, "done", null) }, Modifier.size(48.dp)) {
            Icon(Icons.Outlined.RadioButtonUnchecked, "Done: ${l.title}", tint = c.accent, modifier = Modifier.size(26.dp))
        }
        Column(Modifier.weight(1f).padding(start = 4.dp, top = 12.dp)) {
            Text(l.title, style = MaterialTheme.typography.bodyLarge.copy(textDirection = TextDirection.Content, textAlign = TextAlign.Left), color = c.ink, modifier = Modifier.fillMaxWidth())
            line?.let { Line(it) }
            if (l.detail.isNotBlank() && l.detail != l.title) Text(
                quoted(l.detail), style = MaterialTheme.typography.bodyMedium.copy(textDirection = TextDirection.Content, textAlign = TextAlign.Left), color = c.inkSoft,
                modifier = Modifier.fillMaxWidth().padding(top = 2.dp)
            )
            l.proposal?.let { Proposal(l, it, h) }
        }
        More(l, h, tomorrow = true)
    }
}

/** Dana thinks it is done, and says why: yes or no. */
@OptIn(ExperimentalLayoutApi::class)
@Composable
private fun Proposal(l: Loop, why: String, h: WaitingHandlers) = Column(Modifier.fillMaxWidth().padding(top = 8.dp)) {
    val c = circuitColors
    Text("Done already? ${isolate(why)}.", style = MaterialTheme.typography.bodyMedium, color = c.ink)
    FlowRow(Modifier.offset(x = (-12).dp)) {
        TextAction("It's done", c.accent) { h.act(l, "done", null) }
        TextAction("Not yet", c.accent) { h.act(l, "keep", null) }
    }
}

@Composable
private fun Line(text: String) = Text(text, style = MaterialTheme.typography.bodyMedium, color = circuitColors.inkSoft, modifier = Modifier.padding(bottom = 4.dp))

/** Their words, whole, as in the chat they were written in. */
@Composable
private fun Bubble(text: String) = Box(
    Modifier.clip(RoundedCornerShape(topStart = 4.dp, topEnd = 18.dp, bottomEnd = 18.dp, bottomStart = 18.dp))
        .background(MaterialTheme.colorScheme.surfaceContainerHighest).padding(horizontal = 14.dp, vertical = 10.dp)
) {
    Text(text, style = MaterialTheme.typography.bodyLarge.copy(textDirection = TextDirection.Content, textAlign = TextAlign.Start), color = circuitColors.ink)
}

@Composable
private fun More(l: Loop, h: WaitingHandlers, tomorrow: Boolean) = OverflowMenu(
    listOfNotNull(
        MenuEntry("Remind me tomorrow") { h.act(l, "snooze", null) }.takeIf { tomorrow },
        MenuEntry("Remind me in a week") { h.act(l, "snooze", 7 * 24 * 60) },
        MenuEntry("Not something to follow") { h.act(l, "dismiss", null) },
        l.sourceId?.takeIf { l.source == "call" }?.let { id -> MenuEntry("Open the call") { h.call(id) } },
        l.sourceId?.takeIf { l.source == "notification" }?.let { id -> MenuEntry("Show in Messages") { h.message(id) } }
    ),
    label = "More for ${l.title}"
)

/** On the Day: the people who ask now, then the way to everyone. */
@Composable
fun WaitingOnDay(loops: List<Loop>, more: Boolean, viewModel: WaitingUi, modifier: Modifier = Modifier) {
    val writing by viewModel.writing.collectAsState()
    Column(modifier.fillMaxWidth(), verticalArrangement = Arrangement.spacedBy(8.dp)) {
        WaitingModel.people(loops).forEachIndexed { i, p -> key(p.key) { WaitingPersonCard(p, viewModel.handlers, writing, lead = i == 0) } }
        if (more) Box(Modifier.padding(start = 4.dp)) { TextAction("Everyone waiting", circuitColors.accent, onClick = viewModel.handlers.all) }
    }
}

/** What [WaitingOnDay] needs besides the loops. */
class WaitingUi(
    val handlers: WaitingHandlers = WaitingHandlers(),
    val writing: kotlinx.coroutines.flow.StateFlow<Set<String>> = kotlinx.coroutines.flow.MutableStateFlow(emptySet())
)
