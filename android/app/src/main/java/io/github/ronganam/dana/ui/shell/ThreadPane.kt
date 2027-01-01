package io.github.ronganam.dana.ui.shell

import androidx.compose.foundation.ExperimentalFoundationApi
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.gestures.scrollBy
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.lazy.rememberLazyListState
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.derivedStateOf
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.alpha
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.text.style.TextDirection
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import io.github.ronganam.dana.data.chat.ThreadItem
import io.github.ronganam.dana.data.chat.ThreadModel
import io.github.ronganam.dana.data.chat.UndoItem
import io.github.ronganam.dana.data.models.ToolCallEntry
import io.github.ronganam.dana.data.network.pretty
import io.github.ronganam.dana.ui.components.ContextAttachmentCard
import io.github.ronganam.dana.ui.components.IterationPromptCard
import io.github.ronganam.dana.ui.components.MenuEntry
import io.github.ronganam.dana.ui.components.SelectionCard
import io.github.ronganam.dana.ui.components.TailArrivals
import io.github.ronganam.dana.ui.components.TapToSpeech
import io.github.ronganam.dana.ui.components.answerui.AnswerUiActions
import io.github.ronganam.dana.ui.components.isolateRtlRuns
import io.github.ronganam.dana.ui.components.riseIn
import io.github.ronganam.dana.ui.screens.chat.ApprovalCard
import io.github.ronganam.dana.ui.screens.chat.ConversationEmpty
import io.github.ronganam.dana.ui.screens.chat.ConversationHeader
import io.github.ronganam.dana.ui.screens.chat.ConversationMessage
import io.github.ronganam.dana.ui.screens.chat.ConversationTimeLine
import io.github.ronganam.dana.ui.screens.chat.FORGOTTEN_ALPHA
import io.github.ronganam.dana.ui.screens.chat.IGNORED_ALPHA
import io.github.ronganam.dana.ui.screens.chat.IgnoredNote
import io.github.ronganam.dana.ui.screens.chat.Suggestion
import io.github.ronganam.dana.ui.screens.chat.Suggestions
import io.github.ronganam.dana.ui.screens.chat.ToolTurn
import io.github.ronganam.dana.ui.screens.chat.TopicDivider
import io.github.ronganam.dana.ui.screens.chat.TryAgainButton
import io.github.ronganam.dana.ui.screens.chat.rememberMemoryNow
import io.github.ronganam.dana.ui.shell.destinations.openPath
import io.github.ronganam.dana.ui.theme.circuitColors
import io.github.ronganam.dana.ui.viewmodels.MainViewModel
import kotlinx.serialization.json.JsonPrimitive
import java.time.ZoneId

/**
 * The conversation with Dana — the one thread every device shares — as a
 * pane (unfolded, beside the place) or a sheet / page (the cover), always
 * with ✕ when [onClose] is given. docs/design.md §3; android/DESIGN.md
 * "Conversation". It renders [io.github.ronganam.dana.ui.viewmodels.ChatController]:
 * your messages in bubbles at the end, Dana's replies as plain text with the
 * turn's steps above them ([ToolTurn]), approvals in the warm card, a thin
 * "New topic" divider where Dana's memory starts, small time lines where a
 * new conversation started, the latest reply's receipts with Undo, selection
 * and step-limit prompts. Older messages load when scrolled to the top.
 * Typing and the mic are in the ask bar. The ⋯ menu has All conversations
 * (every conversation from any device, [ConversationsSheet]; one opens here as
 * a visit under "Back to the thread" and continues like the thread) and New topic.
 */
@OptIn(ExperimentalFoundationApi::class)
@Composable
fun ThreadPane(viewModel: MainViewModel, onClose: (() -> Unit)?, modifier: Modifier = Modifier) {
    val chat = viewModel.chatController
    val messages by chat.chatMessages.collectAsState()
    val sessionContext by chat.sessionContext.collectAsState()
    val selectionRequest by chat.selectionRequest.collectAsState()
    val pendingExtension by chat.pendingExtension.collectAsState()
    val pendingApproval by chat.pendingApproval.collectAsState()
    val statusText by chat.chatStatusText.collectAsState()
    val chatModels by chat.models.collectAsState()
    val chatModel by chat.chatModel.collectAsState()
    val gapMinutes by chat.gapMinutes.collectAsState()
    val hasOlder by chat.hasOlder.collectAsState()
    val loadingOlder by chat.loadingOlder.collectAsState()
    val undos by chat.undos.collectAsState()
    val inThread by chat.inThread.collectAsState()
    val memory by chat.memory.collectAsState()
    val clearing by chat.clearing.collectAsState()
    val isStreaming by chat.isStreaming.collectAsState()
    val currentSession by chat.currentSessionId.collectAsState()
    val conversations by viewModel.conversationsController.state.collectAsState()
    var showConversations by remember { mutableStateOf(false) }
    val cost by chat.cost.collectAsState()
    val memoryNow = rememberMemoryNow(memory)
    // An answer's buttons: an ask goes as your message (not while Dana answers or waits for you), an open goes there.
    val askEnabled = !isStreaming && pendingApproval == null && selectionRequest == null && pendingExtension == null
    val answer = remember(askEnabled) {
        AnswerUiActions(
            onAsk = { surface, button -> chat.tapAnswer(surface, button) },
            onOpen = { path -> openPath(viewModel, path) },
            askEnabled = askEnabled
        )
    }
    val context = LocalContext.current
    val speech = remember(context) { TapToSpeech(context) }
    DisposableEffect(speech) { onDispose { speech.shutdown() } }
    val listState = rememberLazyListState()
    val shownMemory = if (inThread) memory else ThreadModel.Memory.Unknown
    val rows = remember(messages, gapMinutes, shownMemory, memoryNow) {
        ThreadModel.rows(messages, gapMinutes, memoryNow, ZoneId.systemDefault(), shownMemory)
    }
    // A turn's tool calls joined with its reply, a waiting one in the warm card.
    val threadItems = remember(rows) { ThreadItem.of(rows) }
    // Messages that just arrived at the end rise in (not the ones there on opening, not older pages).
    val arrivals = remember { TailArrivals() }
    val fresh = remember(threadItems) { arrivals.fresh(threadItems.map { it.key }) }

    // Follow the conversation: jump to a new last message (not when older ones are
    // added on top), keep up with a streaming reply unless the user scrolled up to read.
    val lastId = messages.lastOrNull()?.id
    val lastRowKey = rows.lastOrNull()?.key
    LaunchedEffect(lastId, lastRowKey, undos.size) {
        if (lastId != null) listState.animateScrollToItem(listState.layoutInfo.totalItemsCount.coerceAtLeast(1) - 1)
    }
    val streamingLength = messages.lastOrNull()?.takeIf { it.isStreaming }?.let { it.message.length + it.reasoning.length } ?: -1
    LaunchedEffect(streamingLength) {
        if (streamingLength < 0) return@LaunchedEffect
        val info = listState.layoutInfo
        val lastVisible = info.visibleItemsInfo.lastOrNull()?.index ?: return@LaunchedEffect
        if (lastVisible >= info.totalItemsCount - 2) listState.scrollBy(10_000f)
    }
    LaunchedEffect(selectionRequest, pendingExtension, pendingApproval) {
        if ((selectionRequest != null || pendingExtension != null || pendingApproval != null) && listState.layoutInfo.totalItemsCount > 0) {
            kotlinx.coroutines.delay(150)
            listState.animateScrollToItem(listState.layoutInfo.totalItemsCount - 1)
        }
    }
    // Older pages: when the top of the list comes into view.
    val atTop by remember { derivedStateOf { listState.firstVisibleItemIndex <= 1 && listState.layoutInfo.totalItemsCount > 0 } }
    LaunchedEffect(atTop, hasOlder, loadingOlder) {
        if (atTop && hasOlder && !loadingOlder && listState.isScrollInProgress.not()) chat.loadOlder()
    }

    Column(modifier.fillMaxSize()) {
        val menu = buildList {
            if (chat.isThreadMode) add(MenuEntry("All conversations") { showConversations = true })
            if (inThread && chat.isThreadMode && memory.remembersAt(memoryNow) && !clearing && statusText.isEmpty()) {
                add(MenuEntry("New topic") { chat.clearThread() })
            }
        }
        ConversationHeader(
            title = "Conversation",
            status = statusText,
            models = chatModels,
            model = chatModel,
            onModel = { chat.setChatModel(it) },
            menu = menu,
            onClose = onClose,
            // What this conversation has cost (the thread: its current topic), the browsing it started included.
            cost = cost,
            costIsTopic = currentSession == ThreadModel.MAIN,
            onCostOpen = { chat.refreshCost() }
        )
        // A conversation opened from elsewhere (Now, a notification): fetch the list once to name it.
        LaunchedEffect(currentSession, inThread) {
            if (!inThread && chat.isThreadMode && conversations.titleOf(currentSession) == null) viewModel.conversationsController.refresh()
        }
        if (!inThread && chat.isThreadMode) {
            OtherConversationBar(conversations.titleOf(currentSession) ?: "Another conversation", onBack = { chat.returnToThread() })
        }
        if (showConversations) {
            ConversationsSheet(
                controller = viewModel.conversationsController,
                currentId = currentSession,
                onOpen = { id -> showConversations = false; viewModel.showConversation(id) },
                onDismiss = { showConversations = false }
            )
        }
        LazyColumn(
            state = listState,
            modifier = Modifier.weight(1f).fillMaxWidth(),
            verticalArrangement = Arrangement.spacedBy(12.dp),
            contentPadding = PaddingValues(start = 20.dp, end = 16.dp, top = 4.dp, bottom = 16.dp)
        ) {
            if (hasOlder || loadingOlder) {
                item(key = "older") {
                    Text(
                        if (loadingOlder) "Loading earlier…" else "Show earlier",
                        style = MaterialTheme.typography.labelLarge,
                        color = if (loadingOlder) circuitColors.mute else circuitColors.accent,
                        textAlign = TextAlign.Center,
                        modifier = Modifier.fillMaxWidth().clickable { chat.loadOlder() }.padding(vertical = 12.dp)
                    )
                }
            }
            val ctxCard = sessionContext
            if (ctxCard != null) {
                item(key = "context_card") {
                    ContextAttachmentCard(
                        context = ctxCard,
                        onPrompt = { prompt -> chat.sendChatMessage(prompt) },
                        onOpenSource = ctxCard.callId?.let { cid -> { io.github.ronganam.dana.CallDebriefActivity.open(context, cid) } },
                        showPrompts = messages.none { it.isUser }
                    )
                }
            } else if (messages.isEmpty() && pendingApproval == null) {
                item(key = "empty") {
                    val addons by viewModel.addons.collectAsState()
                    val suggestions = remember(addons) { Suggestions.of(java.time.LocalTime.now(), addons) }
                    ConversationEmpty(suggestions, onPick = { s -> pickSuggestion(viewModel, s) }, modifier = Modifier.padding(top = 8.dp))
                }
            }
            val lastToolsKey = threadItems.lastOrNull { it is ThreadItem.Tools }?.key
            items(threadItems, key = { it.key }) { item ->
                val anim = Modifier.animateItem(fadeInSpec = null, fadeOutSpec = null)
                when (item) {
                    is ThreadItem.Plain -> when (val row = item.row) {
                        is ThreadModel.Row.Separator -> ConversationTimeLine(row.label, anim)
                        is ThreadModel.Row.MemoryLine -> TopicDivider(row.label, anim)
                        is ThreadModel.Row.Message -> {
                            val msg = row.msg
                            val faded = if (row.forgotten) Modifier.alpha(FORGOTTEN_ALPHA) else Modifier
                            Column(anim.riseIn(row.key in fresh).then(faded)) {
                                ConversationMessage(
                                    msg = msg,
                                    serverUrl = viewModel.serverConfig.url, apiToken = viewModel.serverConfig.token,
                                    onSpeak = { speech.speak(it) },
                                    modifier = if (msg.ignored) Modifier.alpha(IGNORED_ALPHA) else Modifier,
                                    answer = answer
                                )
                                if (msg.ignored && msg.isUser) IgnoredNote(onRunAnyway = { chat.runAnyway(msg) })
                                if (msg.failed && msg.id == lastId) TryAgainButton(onClick = { chat.retry(msg) }, modifier = Modifier.offset(x = (-12).dp))
                            }
                        }
                    }
                    // The steps of one turn on their lines, Dana's answer under them.
                    is ThreadItem.Tools -> ToolTurn(
                        item,
                        modifier = anim.riseIn(item.key in fresh).then(if (item.forgotten) Modifier.alpha(FORGOTTEN_ALPHA) else Modifier),
                        onRetry = if (item.key == lastToolsKey && !isStreaming) ({ chat.retryLast() }) else null,
                        onWatch = { route -> viewModel.navigateTo(route) },
                        reply = item.reply?.let { r ->
                            {
                                ConversationMessage(
                                    msg = r,
                                    serverUrl = viewModel.serverConfig.url, apiToken = viewModel.serverConfig.token,
                                    onSpeak = { speech.speak(it) },
                                    answer = answer
                                )
                            }
                        }
                    )
                    is ThreadItem.Approval -> ApprovalCard(
                        item.entry,
                        onApprove = { read -> chat.approveAction(read, item.entry.toolCallId) }, onDeny = { chat.denyAction(item.entry.toolCallId) },
                        modifier = anim.riseIn(item.key in fresh)
                    )
                }
            }
            // A tool that asks first but has no card in the loaded messages (an older
            // conversation opened from Now, or the card is on an earlier page): ask here.
            val orphanApproval = pendingApproval?.takeIf { messages.none { it.toolCall?.requiresApproval == true } }
            orphanApproval?.let { p ->
                item(key = "pending_approval_card") {
                    ApprovalCard(
                        ToolCallEntry(
                            toolName = p.toolName,
                            toolSummary = "",
                            parameters = JsonPrimitive(p.toolArgs).pretty(),
                            requiresApproval = true,
                            toolCallId = p.toolCallId,
                            toolArgs = p.toolArgs,
                            approvalReason = p.reason,
                            approvalCard = p.card
                        ),
                        onApprove = { read -> chat.approveAction(read, p.toolCallId) }, onDeny = { chat.denyAction(p.toolCallId) },
                        modifier = Modifier.animateItem(fadeInSpec = null, fadeOutSpec = null)
                    )
                }
            }
            if (undos.isNotEmpty()) {
                item(key = "undos") { UndoRows(undos, onUndo = { chat.undo(it) }, modifier = Modifier.animateItem(fadeInSpec = null, fadeOutSpec = null)) }
            }
            selectionRequest?.let { sel ->
                item(key = "selection_request_card") {
                    SelectionCard(
                        request = sel,
                        onSelect = { picked -> chat.sendSelection(picked) },
                        onCancel = { chat.cancelSelection() },
                        modifier = Modifier.animateItem(fadeInSpec = null, fadeOutSpec = null)
                    )
                }
            }
            pendingExtension?.let { ext ->
                item(key = "pending_extension_card") {
                    IterationPromptCard(
                        summary = ext.summary,
                        onExtend = { chat.extendIterations() },
                        onStop = { chat.declineIterations() },
                        modifier = Modifier.animateItem(fadeInSpec = null, fadeOutSpec = null)
                    )
                }
            }
        }
    }
}

/** A suggestion was tapped: a question goes as is, "Remind me…" fills the ask bar for the rest. */
internal fun pickSuggestion(viewModel: MainViewModel, s: Suggestion) {
    when (s) {
        is Suggestion.Send -> viewModel.chatController.sendChatMessage(s.text)
        is Suggestion.Draft ->
            viewModel.shellController.askDraft = androidx.compose.ui.text.input.TextFieldValue(s.prefix, androidx.compose.ui.text.TextRange(s.prefix.length))
    }
}

/**
 * The receipts under the latest reply (docs/design.md §3 Receipt): per
 * reversible thing Dana did, one line with what it was (the server's label,
 * a title inside isolated) and Undo at its end; then what pressing it did.
 */
@Composable
internal fun UndoRows(items: List<UndoItem>, onUndo: (String) -> Unit, modifier: Modifier = Modifier) {
    val c = circuitColors
    Column(modifier.fillMaxWidth(), verticalArrangement = Arrangement.spacedBy(0.dp)) {
        items.forEach { u ->
            val (line, action) = when (u.status) {
                UndoItem.Status.READY -> u.label to "Undo"
                UndoItem.Status.BUSY -> u.label to "Undoing…"
                UndoItem.Status.FAILED -> u.label to "Try again"
                UndoItem.Status.DONE -> "Undone: ${u.label}" to null
                UndoItem.Status.TOO_LATE -> "Too late to undo (15 minutes): ${u.label}" to null
            }
            Row(Modifier.fillMaxWidth().heightIn(min = 40.dp), verticalAlignment = Alignment.CenterVertically) {
                Text(
                    isolateRtlRuns(line),
                    style = MaterialTheme.typography.bodyMedium.copy(textDirection = TextDirection.Ltr),
                    color = c.inkSoft,
                    maxLines = 1,
                    overflow = TextOverflow.Ellipsis,
                    modifier = Modifier.weight(1f, fill = false)
                )
                if (action != null) TextButton(
                    onClick = { onUndo(u.id) },
                    enabled = u.status != UndoItem.Status.BUSY,
                    modifier = Modifier.heightIn(min = 40.dp)
                ) { Text(action, style = MaterialTheme.typography.labelLarge, color = c.accent) }
            }
            u.error?.let { Text(it, style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.error) }
        }
    }
}

/** "<its title> · Back to the thread" (a conversation opened from the list, or an approval from Now in a Telegram chat). */
@Composable
private fun OtherConversationBar(label: String, onBack: () -> Unit) {
    Row(
        Modifier.fillMaxWidth().background(MaterialTheme.colorScheme.surfaceContainerHigh).padding(start = 20.dp, end = 6.dp),
        verticalAlignment = Alignment.CenterVertically
    ) {
        Text(
            label,
            style = MaterialTheme.typography.labelLarge.copy(textDirection = TextDirection.Content),
            color = MaterialTheme.colorScheme.onSurfaceVariant,
            maxLines = 1,
            overflow = TextOverflow.Ellipsis,
            modifier = Modifier.weight(1f)
        )
        TextButton(onClick = onBack) { Text("Back to the thread") }
    }
}
