package io.github.ronganam.dana.ui.screens.chat

import androidx.compose.animation.animateContentSize
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.outlined.Chat
import androidx.compose.material.icons.filled.KeyboardArrowDown
import androidx.compose.material.icons.filled.KeyboardArrowUp
import androidx.compose.material.icons.outlined.Bolt
import androidx.compose.material.icons.outlined.DeleteOutline
import androidx.compose.material.icons.outlined.Visibility
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateMapOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import io.github.ronganam.dana.data.chat.ApprovalKind
import io.github.ronganam.dana.data.chat.ApprovalReading
import io.github.ronganam.dana.data.chat.ThreadItem
import io.github.ronganam.dana.data.chat.ToolStep
import io.github.ronganam.dana.data.chat.approvalView
import io.github.ronganam.dana.data.chat.resultWords
import io.github.ronganam.dana.data.models.ToolCallEntry
import io.github.ronganam.dana.ui.components.circuit.StepRow
import io.github.ronganam.dana.ui.components.circuit.StepState
import io.github.ronganam.dana.ui.components.content
import io.github.ronganam.dana.ui.theme.circuitColors

/** Widest a conversation's column grows (a reply, a card) on a wide pane, the kiosk or the TV. */
val CARD_MAX = 560.dp

/**
 * Tools whose running step can be watched on a screen of the app: tool name →
 * its route (`ShellController.openRoute`). The step shows "Watch" while it runs.
 */
val WATCH_ROUTES: Map<String, String> = mapOf("browse" to "browser", "browser_continue" to "browser")

/** More steps than this fold under "N steps" (the running or failed one stays out). */
private const val OPEN_STEPS = 2

/**
 * What Dana did in one turn, with no card around it: one compact line per
 * tool step ([StepRow]), folded under "3 steps" when there are more than two
 * (the step that runs or failed stays in view), then Dana's reply as plain
 * text, else the last step's answer when it reads as words. A failed step
 * says why and offers [onRetry] (the latest turn only).
 */
@Composable
fun ToolTurn(
    item: ThreadItem.Tools,
    modifier: Modifier = Modifier,
    onRetry: (() -> Unit)? = null,
    /** Opens a [WATCH_ROUTES] screen; null hides "Watch". */
    onWatch: ((route: String) -> Unit)? = null,
    reply: (@Composable () -> Unit)? = null
) {
    val c = circuitColors
    val steps = item.steps
    var open by rememberSaveable(item.key) { mutableStateOf(false) }
    val last = steps.last()
    val failed = steps.lastOrNull { it.state == ToolStep.State.Failed }
    val running = steps.lastOrNull { it.state == ToolStep.State.Running }
    Column(modifier.widthIn(max = CARD_MAX).fillMaxWidth().animateContentSize()) {
        val folded = steps.size > OPEN_STEPS && !open
        if (steps.size > OPEN_STEPS) {
            val done = steps.count { it.state == ToolStep.State.Done }
            Row(
                Modifier
                    .heightIn(min = 36.dp)
                    .clip(RoundedCornerShape(18.dp))
                    .clickable(role = Role.Button) { open = !open }
                    .padding(end = 8.dp),
                verticalAlignment = Alignment.CenterVertically
            ) {
                Icon(
                    if (open) Icons.Filled.KeyboardArrowUp else Icons.Filled.KeyboardArrowDown,
                    contentDescription = null,
                    tint = c.mute,
                    modifier = Modifier.size(16.dp)
                )
                Text(
                    if (running != null) "${steps.size} steps · $done done" else "${steps.size} steps",
                    style = MaterialTheme.typography.bodyMedium,
                    color = c.inkSoft,
                    modifier = Modifier.padding(start = 10.dp)
                )
            }
        }
        val shown = if (folded) listOfNotNull(running ?: failed) else steps
        shown.forEach { s ->
            StepRow(
                s.label,
                s.state.toStep(),
                reason = s.reason?.takeIf { s === failed },
                onRetry = onRetry?.takeIf { s === failed }
            )
        }
        val watch = running?.let { WATCH_ROUTES[it.entry.toolName] }
        if (onWatch != null && watch != null) androidx.compose.material3.TextButton(
            onClick = { onWatch(watch) },
            modifier = Modifier.padding(start = 14.dp).heightIn(min = 48.dp)
        ) {
            Icon(androidx.compose.material.icons.Icons.Outlined.Visibility, contentDescription = null, modifier = Modifier.size(18.dp))
            Text("Watch", modifier = Modifier.padding(start = 8.dp))
        }
        val answer = if (reply != null) null else last.takeIf { it.state == ToolStep.State.Done }?.let { resultWords(it.entry.response) }
        if (reply != null) Box(Modifier.padding(top = 12.dp)) { reply() }
        else if (answer != null) Text(
            answer,
            style = MaterialTheme.typography.bodyLarge.content(),
            color = c.ink,
            modifier = Modifier.padding(top = 8.dp)
        )
        if (last.state == ToolStep.State.Skipped && reply == null) Text(
            "Not done: you moved on before saying yes.",
            style = MaterialTheme.typography.bodyMedium, color = c.inkSoft,
            modifier = Modifier.padding(start = 26.dp)
        )
    }
}

private fun ToolStep.State.toStep(): StepState = when (this) {
    ToolStep.State.Done -> StepState.Done
    ToolStep.State.Running -> StepState.Current
    ToolStep.State.Failed -> StepState.Failed
    ToolStep.State.Skipped -> StepState.Next
}

/**
 * A call that waits for the user's OK (docs/design.md §3 Approval card), the
 * same in the thread, the assistant sheet and the kiosk: the warm surface, an
 * icon square, the question naming the target ("Send a WhatsApp to Noa?"),
 * one line why it asks, the exact words on a raised warm surface, label ·
 * value facts, then the filled outcome verb ("Send", "Delete") and the text
 * no ("Don't send", "Keep it").
 */
@Composable
fun ApprovalCard(entry: ToolCallEntry, onApprove: (ApprovalReading.Read) -> Unit, onDeny: () -> Unit, modifier: Modifier = Modifier) {
    val view = remember(entry.toolName, entry.toolArgs, entry.approvalCard, entry.approvalReason) {
        approvalView(entry.toolName, entry.toolArgs.ifEmpty { entry.parameters }, entry.approvalCard, entry.approvalReason)
    }
    ApprovalCardView(view, onApprove, onDeny, modifier)
}

/**
 * The approval card itself, from its words ([ApprovalView]): the thread's, a connected app's
 * held call ([io.github.ronganam.dana.ui.components.HeldCallCard]) and a job's open approval on
 * its page ([open] there: the whole message from the start; [enabled] false while the answer is
 * on its way). Closed, it draws the body in [ApprovalReading.BODY_LINES] lines and the first
 * [ApprovalReading.FACTS] facts; when that leaves any text out, "Read all before answering"
 * opens the whole card in place and the yes waits until then ([ApprovalReading]). The no always
 * works. The yes hands [onApprove] the proof the card was read ([ApprovalReading.Read]), which
 * every route that approves takes; this card is the one place on the phone that makes it.
 */
@Composable
fun ApprovalCardView(
    view: io.github.ronganam.dana.data.chat.ApprovalView,
    onApprove: (ApprovalReading.Read) -> Unit,
    onDeny: () -> Unit,
    modifier: Modifier = Modifier,
    open: Boolean = false,
    enabled: Boolean = true,
    maxWidth: androidx.compose.ui.unit.Dp = CARD_MAX,
    /** Why it can't be approved now (every connected app paused, the server's sentence): shown, and no yes. */
    blocked: String? = null,
) {
    val c = circuitColors
    var opened by rememberSaveable(view) { mutableStateOf(open) }
    // What the closed card's layout cut, per text: -1 the body, 2i fact i's label, 2i + 1 its value.
    val cuts = remember(view) { mutableStateMapOf<Int, Boolean>() }
    val drawn = ApprovalReading.Drawn(bodyCut = cuts[-1] == true, factCut = cuts.any { (k, v) -> k >= 0 && v })
    val measured = cuts.size >= ApprovalReading.textsDrawn(view)
    val hides = ApprovalReading.hidesText(view, drawn)
    // The proof the card was read, while the rule lets yes be pressed (null otherwise: the yes is off).
    val read = ApprovalReading.Read.of(view, drawn, measured, opened)?.takeIf { enabled }
    val yesEnabled = read != null
    Column(
        modifier
            .widthIn(max = maxWidth)
            .fillMaxWidth()
            .clip(RoundedCornerShape(24.dp))
            .background(c.warmSurface)
            .animateContentSize()
            .padding(start = 16.dp, end = 16.dp, top = 16.dp, bottom = 12.dp)
    ) {
        Row(verticalAlignment = Alignment.Top) {
            Box(
                Modifier.size(40.dp).clip(RoundedCornerShape(12.dp)).background(c.warmSurfaceHigh),
                contentAlignment = Alignment.Center
            ) {
                Icon(
                    when (view.kind) {
                        ApprovalKind.Send -> Icons.AutoMirrored.Outlined.Chat
                        ApprovalKind.Delete -> Icons.Outlined.DeleteOutline
                        ApprovalKind.Other -> Icons.Outlined.Bolt
                    },
                    contentDescription = null, tint = c.warm, modifier = Modifier.size(20.dp)
                )
            }
            Column(Modifier.padding(start = 12.dp).weight(1f)) {
                // A chrome sentence with the target isolated inside it: it keeps the interface's direction.
                Text(
                    view.title,
                    style = MaterialTheme.typography.titleMedium.copy(fontWeight = FontWeight.SemiBold),
                    color = c.ink
                )
                Text(view.note, style = MaterialTheme.typography.bodyMedium, color = c.inkSoft, modifier = Modifier.padding(top = 2.dp))
            }
        }
        view.body?.let { body ->
            Text(
                body,
                style = MaterialTheme.typography.bodyLarge.content(),
                color = c.ink,
                maxLines = if (opened) Int.MAX_VALUE else ApprovalReading.BODY_LINES,
                overflow = TextOverflow.Ellipsis,
                onTextLayout = { if (!opened) cuts[-1] = it.hasVisualOverflow },
                modifier = Modifier
                    .padding(top = 12.dp)
                    .fillMaxWidth()
                    .clip(RoundedCornerShape(16.dp))
                    .background(c.warmSurfaceHigh)
                    .padding(horizontal = 14.dp, vertical = 12.dp)
            )
        }
        if (view.details.isNotEmpty()) Column(Modifier.padding(top = 12.dp), verticalArrangement = Arrangement.spacedBy(4.dp)) {
            val facts = if (opened) view.details else view.details.take(ApprovalReading.FACTS)
            facts.forEachIndexed { i, (label, value) ->
                Row {
                    Text(
                        label, style = MaterialTheme.typography.bodyMedium, color = c.inkSoft,
                        maxLines = if (opened) Int.MAX_VALUE else 1, overflow = TextOverflow.Ellipsis,
                        onTextLayout = { if (!opened) cuts[2 * i] = it.hasVisualOverflow },
                        modifier = Modifier.width(96.dp)
                    )
                    Text(
                        value,
                        style = MaterialTheme.typography.bodyMedium.content(),
                        color = c.ink,
                        maxLines = if (opened) Int.MAX_VALUE else ApprovalReading.FACT_LINES, overflow = TextOverflow.Ellipsis,
                        onTextLayout = { if (!opened) cuts[2 * i + 1] = it.hasVisualOverflow },
                        modifier = Modifier.weight(1f)
                    )
                }
            }
        }
        // Some of it is left out: the whole card opens in place (the list around it scrolls), and only then the yes.
        if (!opened && hides) Row(
            Modifier
                .padding(top = 8.dp)
                .heightIn(min = 36.dp)
                .clip(RoundedCornerShape(18.dp))
                .clickable(role = Role.Button) { opened = true }
                .padding(end = 8.dp),
            verticalAlignment = Alignment.CenterVertically
        ) {
            Icon(Icons.Filled.KeyboardArrowDown, contentDescription = null, tint = c.mute, modifier = Modifier.size(16.dp))
            Text(
                "Read all before answering",
                style = MaterialTheme.typography.bodyMedium,
                color = c.inkSoft,
                modifier = Modifier.padding(start = 10.dp)
            )
        }
        if (blocked != null) Text(
            blocked,
            style = MaterialTheme.typography.bodyMedium,
            color = c.ink,
            modifier = Modifier.padding(top = 12.dp)
        )
        Row(Modifier.padding(top = 16.dp).fillMaxWidth(), verticalAlignment = Alignment.CenterVertically) {
            // Blocked, the card offers no yes at all: only its no, which always works.
            if (blocked == null) Box(
                Modifier
                    .heightIn(min = 48.dp)
                    .clip(RoundedCornerShape(24.dp))
                    .background(io.github.ronganam.dana.ui.components.accentFill(yesEnabled))
                    .clickable(enabled = yesEnabled, role = Role.Button) { read?.let(onApprove) }
                    .padding(horizontal = 24.dp, vertical = 12.dp),
                contentAlignment = Alignment.Center
            ) { Text(view.yes, style = MaterialTheme.typography.labelLarge, color = c.onAccentFilled, maxLines = 1) }
            if (blocked == null) Spacer(Modifier.width(8.dp))
            Box(
                Modifier
                    .heightIn(min = 48.dp)
                    .clip(RoundedCornerShape(24.dp))
                    .clickable(enabled = enabled, role = Role.Button) { onDeny() }
                    .padding(horizontal = 16.dp, vertical = 12.dp),
                contentAlignment = Alignment.Center
            ) { Text(view.no, style = MaterialTheme.typography.labelLarge, color = c.accent, maxLines = 1) }
        }
    }
}
