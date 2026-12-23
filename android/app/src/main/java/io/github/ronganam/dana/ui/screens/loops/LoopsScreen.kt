package io.github.ronganam.dana.ui.screens.loops

import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.itemsIndexed
import androidx.compose.foundation.rememberScrollState
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.outlined.Chat
import androidx.compose.material.icons.filled.Call
import androidx.compose.material.icons.automirrored.filled.CallMissed
import androidx.compose.material3.Icon
import androidx.compose.material3.FilterChip
import androidx.compose.material3.TextButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.*
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import io.github.ronganam.dana.data.models.Loop
import io.github.ronganam.dana.ui.components.MenuEntry
import io.github.ronganam.dana.ui.components.OverflowMenu
import io.github.ronganam.dana.ui.components.circuit.PageHeader
import io.github.ronganam.dana.ui.components.arrive
import io.github.ronganam.dana.ui.components.contentEdge
import io.github.ronganam.dana.ui.components.content
import io.github.ronganam.dana.ui.components.isolate
import io.github.ronganam.dana.ui.components.quoted
import io.github.ronganam.dana.ui.components.circuit.CircuitNode
import io.github.ronganam.dana.ui.components.circuit.LocalNodeSurface
import io.github.ronganam.dana.ui.components.circuit.NodeShape
import io.github.ronganam.dana.ui.components.circuit.NodeSize
import io.github.ronganam.dana.ui.components.circuit.NodeState
import io.github.ronganam.dana.ui.components.circuit.groupItemShape
import io.github.ronganam.dana.ui.components.relativeAge
import io.github.ronganam.dana.ui.screens.common.QuietEmptyState
import io.github.ronganam.dana.ui.screens.now.DraftBlock
import io.github.ronganam.dana.ui.screens.now.DraftHandlers
import io.github.ronganam.dana.ui.screens.now.DraftModel
import io.github.ronganam.dana.ui.screens.common.byScript
import io.github.ronganam.dana.ui.screens.common.isolatedParts
import io.github.ronganam.dana.ui.theme.circuitColors
import io.github.ronganam.dana.ui.theme.hues
import io.github.ronganam.dana.ui.viewmodels.LoopMath
import io.github.ronganam.dana.ui.viewmodels.LoopView
import io.github.ronganam.dana.ui.viewmodels.MainViewModel
import io.github.ronganam.dana.ui.viewmodels.ThreadContext
import androidx.compose.foundation.background
import androidx.compose.ui.draw.clip
import androidx.compose.runtime.CompositionLocalProvider

/**
 * Open loops (the Inbox's Open loops row: loops come from messages and
 * calls; server docs/notifications.md → "Open loops"): what waits on you and
 * what you wait for, self-clearing. The views are filter chips (Waiting on
 * you / Waiting on them / Snoozed / Done / Dismissed, with their counts);
 * each loop is a row of one tonal group: a node (warm when it waits on you),
 * the title, one line (who · app · when · due), the words it came from
 * (quoted, in their own direction), "Done? …" when Dana thinks it is, and at
 * the end the one visible action as a text button (Done, or Restore when
 * closed) with the rest in ⋯. An answer Dana prepared is under it, with the
 * same block, words and sending as the Day's Open loops card ([DraftBlock]);
 * of several one is open.
 */
@Composable
fun LoopsScreen(viewModel: MainViewModel, onBack: (() -> Unit)?) {
    val c = viewModel.loopsController
    val view by c.view.collectAsState()
    val loops by c.loops.collectAsState()
    val counts by c.counts.collectAsState()
    val failed by c.failed.collectAsState()
    LaunchedEffect(Unit) { c.fetch() }
    val nc = viewModel.nowController
    // A loop just answered goes until the server says what is left.
    val hidden by nc.hidden.collectAsState()
    val drafts = remember(nc) {
        DraftHandlers(
            edit = nc.replies::edit,
            type = { _, d, text -> nc.replies.type(d, text) },
            choose = { _, d, i -> nc.replies.choose(d, i) },
            send = nc.replies::send,
            another = nc.replies::another,
            find = { d -> viewModel.shellController.openThread(ThreadContext("loop", d.loopId, d.to)) }
        )
    }

    Column(Modifier.fillMaxSize().imePadding()) {
        PageHeader(
            "Open loops", onBack,
            supporting = "${counts.waitingOnMe} waiting on you · ${counts.waitingOnThem} on others"
        )
        Row(
            Modifier.fillMaxWidth().horizontalScroll(rememberScrollState()).padding(horizontal = 16.dp, vertical = 4.dp),
            horizontalArrangement = Arrangement.spacedBy(8.dp)
        ) {
            // A count only where there is one ("Waiting on you · 2", not "· 0").
            LoopView.entries.forEach { v ->
                val n = v.count(counts)
                FilterChip(
                    selected = v == view, onClick = { c.select(v) },
                    label = { Text(if (n > 0) "${v.label} · $n" else v.label) }
                )
            }
        }
        val list = remember(loops, hidden) { loops?.filter { it.cardId !in hidden } }
        var openDraft by rememberSaveable { mutableStateOf<String?>(null) }
        val openLoop = list?.let { DraftModel.openOne(it.mapNotNull { l -> l.draft }, openDraft, drafts.edit) }
        when {
            list == null && failed -> QuietEmptyState("Can't reach Dana.", "Your loops show here once the server answers.", actionLabel = "Try again", onAction = { c.fetch() })
            list == null -> Text("Looking…", style = MaterialTheme.typography.bodyMedium, color = MaterialTheme.colorScheme.onSurfaceVariant,
                modifier = Modifier.padding(16.dp))
            list.isEmpty() -> QuietEmptyState(
                view.empty,
                "A question shows after 15 minutes without your answer, a missed call or a promise after two hours. They clear themselves when you reply or talk.",
                hue = hues.teal
            )
            else -> LazyColumn(Modifier.fillMaxSize(), contentPadding = PaddingValues(start = 16.dp, end = 16.dp, top = 12.dp, bottom = 32.dp),
                verticalArrangement = Arrangement.spacedBy(2.dp)) {
                itemsIndexed(list, key = { _, l -> l.id }) { i, l ->
                    LoopRow(
                        l, i, list.size,
                        modifier = Modifier.arrive("loops", i),
                        onAct = { action, minutes -> c.act(l, action, minutes) },
                        onPerson = l.personId?.let { id -> { viewModel.openPerson(id) } },
                        onCall = if (l.source == "call" && l.sourceId != null) ({ viewModel.openCall(l.sourceId) }) else null,
                        draft = l.draft?.let { d -> { DraftBlock(l.cardId, d, drafts, open = d.loopId == openLoop, onOpen = { openDraft = d.loopId }) } }
                    )
                }
            }
        }
    }
}

@Composable
private fun LoopRow(
    l: Loop, index: Int, count: Int, modifier: Modifier,
    onAct: (String, Int?) -> Unit, onPerson: (() -> Unit)?, onCall: (() -> Unit)?, draft: (@Composable () -> Unit)?
) {
    val cc = circuitColors
    val needsYou = l.isOpen && l.onMe
    val surface = if (needsYou) cc.warmSurface else MaterialTheme.colorScheme.surfaceContainerLow
    Box(modifier.fillMaxWidth().clip(groupItemShape(index, count)).background(surface)) {
        CompositionLocalProvider(LocalNodeSurface provides surface) {
            Column(Modifier.fillMaxWidth()) {
                Row(Modifier.fillMaxWidth().padding(start = 16.dp, end = 4.dp, top = 12.dp, bottom = if (draft != null) 0.dp else 12.dp), verticalAlignment = Alignment.Top) {
                    val icon = when (l.source) {
                        "missed_call" -> Icons.AutoMirrored.Filled.CallMissed
                        "call" -> Icons.Filled.Call
                        else -> Icons.AutoMirrored.Outlined.Chat
                    }
                    Box(Modifier.width(32.dp).padding(top = 2.dp), contentAlignment = Alignment.Center) {
                        when (l.state) {
                            "done" -> CircuitNode(NodeShape.RoundedSquare, NodeState.Done, size = NodeSize.Leading, icon = icon)
                            "dismissed" -> CircuitNode(NodeShape.Circle, NodeState.Paused, size = NodeSize.Leading, icon = icon, glyphColor = cc.mute)
                            "snoozed" -> CircuitNode(NodeShape.Circle, NodeState.Paused, size = NodeSize.Leading, icon = icon, glyphColor = cc.inkSoft)
                            else -> CircuitNode(NodeShape.Circle, NodeState.Idle, size = NodeSize.Leading, icon = icon,
                                strokeColor = if (needsYou) cc.warm else androidx.compose.ui.graphics.Color.Unspecified, glyphColor = if (needsYou) cc.warm else cc.inkSoft)
                        }
                    }
                    Spacer(Modifier.width(12.dp))
                    Column(Modifier.weight(1f)) {
                        Text(l.title, style = MaterialTheme.typography.titleMedium.content().copy(textAlign = contentEdge(l.title)), color = cc.ink, maxLines = 2,
                            overflow = TextOverflow.Ellipsis, modifier = Modifier.fillMaxWidth())
                        // The line takes the title's edge, so a Hebrew loop reads as one block.
                        val meta = LoopMath.meta(l) { relativeAge(it) }
                        if (meta.isNotBlank()) Text(isolatedParts(meta), style = MaterialTheme.typography.bodyMedium.copy(textAlign = contentEdge(l.title)),
                            color = cc.inkSoft, maxLines = 2, overflow = TextOverflow.Ellipsis, modifier = Modifier.fillMaxWidth())
                        if (l.detail.isNotBlank() && l.detail != l.title) Text(
                            quoted(l.detail), style = MaterialTheme.typography.bodyMedium.content().copy(textAlign = contentEdge(l.detail)), color = cc.inkSoft, maxLines = if (draft != null) Int.MAX_VALUE else 3,
                            overflow = TextOverflow.Ellipsis, modifier = Modifier.fillMaxWidth().padding(top = 2.dp)
                        )
                        if (l.isOpen && l.proposal != null) Text(
                            "Done? ${isolate(l.proposal)}", style = MaterialTheme.typography.bodyMedium.copy(textAlign = contentEdge(l.title)), color = cc.accent,
                            modifier = Modifier.fillMaxWidth().padding(top = 4.dp)
                        )
                    }
                    Spacer(Modifier.width(8.dp))
                    val (action, label) = LoopMath.primary(l)
                    TextButton(onClick = { onAct(action, null) }, modifier = Modifier.heightIn(min = 48.dp)) { Text(label, color = cc.accent) }
                    val more = buildList {
                            if (l.isOpen) {
                                add(MenuEntry("Snooze until tomorrow") { onAct("snooze", null) })
                                add(MenuEntry("Snooze for a week") { onAct("snooze", 7 * 24 * 60) })
                                if (l.proposal != null) add(MenuEntry("Not done yet") { onAct("keep", null) })
                                add(MenuEntry("Dismiss") { onAct("dismiss", null) })
                            }
                            onPerson?.let { add(MenuEntry("Open the person", it)) }
                            onCall?.let { add(MenuEntry("Open the call", it)) }
                        }
                    if (more.isNotEmpty()) OverflowMenu(more, label = "Loop actions") else Spacer(Modifier.width(12.dp))
                }
                // The answer has the whole width: its field is what the user reads and edits.
                if (draft != null) Box(Modifier.fillMaxWidth().padding(horizontal = 16.dp).padding(bottom = 8.dp)) { draft() }
            }
        }
    }
}
