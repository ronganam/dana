package io.github.ronganam.dana.ui.screens.now

import androidx.compose.foundation.background
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.remember
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.text.style.TextDirection
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import io.github.ronganam.dana.data.models.NowItem
import io.github.ronganam.dana.ui.components.MenuEntry
import io.github.ronganam.dana.ui.components.OverflowMenu
import io.github.ronganam.dana.ui.components.circuit.PageHeader
import io.github.ronganam.dana.ui.components.contentEdge
import io.github.ronganam.dana.ui.components.isolateRtlRuns
import io.github.ronganam.dana.ui.screens.common.isolatedParts
import io.github.ronganam.dana.ui.theme.circuitColors

/*
 * An item's page (Now's stage): beside the list unfolded, drilled into on
 * the cover. Everything the row leaves out: the whole title, where it came
 * from and why, the evidence, the choices, the reply box, and the buttons
 * (the one filled verb, up to two text ones, the rest under ⋯).
 */

/** What an item's page calls itself: the kind in words, or the app it came from. */
internal fun pageTitle(item: NowItem): String = when (item.kind) {
    "approval" -> "Approval"
    "notification" -> item.notification?.app?.takeIf { it.isNotBlank() } ?: NowModel.appNameOf(item.source) ?: "Notification"
    "reminder" -> "Reminder"
    "suggestion" -> if (item.ref?.type == "call") "From a call" else "Suggestion"
    "review" -> "Weekly review"
    "check", "reconnect" -> "Dana check"
    "loops" -> "Open loops"
    "money" -> "Money"
    "person_proposal" -> "People"
    else -> item.notification?.app ?: NowModel.appNameOf(item.source) ?: item.source.substringBefore(" · ").ifBlank { "Needs you" }
}

/** A Now item's page. [onBack] null: beside the list (no arrow). */
@Composable
fun NowItemStage(item: NowItem, draft: ItemDraft?, handlers: NowHandlers, onBack: (() -> Unit)?) {
    val c = circuitColors
    val actions = remember(item) { NowModel.rowActions(item) }
    val shown = actions.overflow.take(2)
    val rest = actions.overflow.drop(2)
    Column(Modifier.fillMaxSize()) {
        PageHeader(pageTitle(item), onBack, actions = {
            OverflowMenu(
                rest.map { a -> MenuEntry(a.label) { handlers.perform(item, a, false) } } +
                    listOfNotNull(
                        MenuEntry("Fewer like this") { handlers.fewer(item) }.takeIf { NowModel.canFewer(item) },
                        MenuEntry("Ask Dana about this") { handlers.ask(item) }
                    ),
                divideBefore = rest.size
            )
        })
        Column(
            Modifier.weight(1f).fillMaxWidth().verticalScroll(rememberScrollState())
                .padding(horizontal = 24.dp).padding(top = 8.dp, bottom = 32.dp)
                .widthIn(max = 640.dp)
        ) {
            Row(verticalAlignment = Alignment.Top) {
                ItemLead(item)
                Spacer(Modifier.width(16.dp))
                Column(Modifier.weight(1f)) {
                    val edge = contentEdge(item.title)
                    Text(
                        if (NowModel.isApproval(item)) isolateRtlRuns(item.title) else item.title,
                        style = MaterialTheme.typography.titleLarge.copy(
                            fontSize = 22.sp, lineHeight = 28.sp, fontWeight = FontWeight.Medium,
                            textDirection = TextDirection.Content, textAlign = edge
                        ),
                        color = c.ink,
                        modifier = Modifier.fillMaxWidth()
                    )
                    val meta = remember(item) { NowModel.metaLine(item, true) }
                    if (meta.isNotEmpty()) Text(
                        isolatedParts(meta),
                        style = MaterialTheme.typography.bodyMedium.copy(textDirection = TextDirection.Content, textAlign = edge),
                        color = c.inkSoft,
                        modifier = Modifier.fillMaxWidth().padding(top = 4.dp)
                    )
                }
            }
            Column(Modifier.fillMaxWidth().padding(top = 16.dp)) {
                // Evidence that only repeats the title (a one-message chat bubble) is left out.
                NowModel.evidence(item).forEach { EvidenceBlock(it) }
                item.blocks.filter { it.isDecide() }.forEach { b ->
                    DecideBlock(b, draft, { k, i -> handlers.choice(item, k, i) }, { k, i -> handlers.check(item, k, i) })
                }
                // The chosen option's confirmation, so the primary says what will happen.
                NowModel.choiceBlocks(item).firstNotNullOfOrNull { b -> b.options.getOrNull(NowModel.chosenIndex(b, draft))?.message }?.let {
                    Text(it, style = MaterialTheme.typography.bodyMedium, color = c.inkSoft, modifier = Modifier.padding(top = 8.dp))
                }
                ReplyBox(item, handlers)
            }
            Row(Modifier.fillMaxWidth().padding(top = 24.dp), verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                actions.primary?.let { p ->
                    FilledAction(NowModel.primaryLabel(item, p, draft)) { handlers.perform(item, p, true) }
                }
                shown.forEach { a -> TextAction(a.label, c.accent) { handlers.perform(item, a, false) } }
            }
        }
    }
}

/** A waiting run's page: what it is, what it wants (in words), its buttons (the first filled), and Open for its conversation. */
@Composable
fun NowLiveStage(row: NowLiveRow, handlers: LiveHandlers, onBack: (() -> Unit)?) {
    val c = circuitColors
    Column(Modifier.fillMaxSize()) {
        PageHeader(if (row.waiting) "Waiting for you" else "Going on", onBack)
        Column(
            Modifier.weight(1f).fillMaxWidth().verticalScroll(rememberScrollState())
                .padding(horizontal = 24.dp).padding(top = 8.dp, bottom = 32.dp)
                .widthIn(max = 640.dp)
        ) {
            Row(verticalAlignment = Alignment.Top) {
                IconCircle(row.glyph.vector(), if (row.waiting) c.warm else c.accent)
                Spacer(Modifier.width(16.dp))
                Column(Modifier.weight(1f)) {
                    Text(
                        row.title,
                        style = MaterialTheme.typography.titleLarge.copy(fontSize = 22.sp, lineHeight = 28.sp, fontWeight = FontWeight.Medium, textDirection = TextDirection.Content),
                        color = c.ink
                    )
                    val line = NowLive.friendlyLine(row.line)
                    if (line.isNotBlank()) Text(
                        line,
                        style = MaterialTheme.typography.bodyLarge.copy(textDirection = TextDirection.Content, textAlign = TextAlign.Start),
                        color = c.inkSoft,
                        modifier = Modifier.padding(top = 8.dp)
                    )
                    // What it asks to run, exactly (a command is code: the one place it shows as is).
                    if (row.waiting && line != row.line.trim() && row.line.isNotBlank()) Text(
                        row.line.trim(),
                        style = MaterialTheme.typography.bodyMedium.copy(fontFamily = androidx.compose.ui.text.font.FontFamily.Monospace),
                        color = c.ink,
                        modifier = Modifier.padding(top = 12.dp).fillMaxWidth()
                            .background(MaterialTheme.colorScheme.surfaceContainerHigh, androidx.compose.foundation.shape.RoundedCornerShape(12.dp))
                            .padding(12.dp)
                    )
                }
            }
            Row(Modifier.fillMaxWidth().padding(top = 24.dp), verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                row.actions.forEachIndexed { i, a ->
                    if (i == 0) FilledAction(a.label) { handlers.act(row, a.id) } else TextAction(a.label, c.accent) { handlers.act(row, a.id) }
                }
                if (row.open.isNotBlank()) TextAction("Open the conversation", c.accent) { handlers.open(row) }
            }
        }
    }
}
