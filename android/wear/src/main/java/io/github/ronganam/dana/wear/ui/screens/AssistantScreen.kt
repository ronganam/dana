package io.github.ronganam.dana.wear.ui.screens

import android.widget.Toast
import androidx.compose.animation.core.LinearEasing
import androidx.compose.animation.core.RepeatMode
import androidx.compose.animation.core.animateFloat
import androidx.compose.animation.core.infiniteRepeatable
import androidx.compose.animation.core.rememberInfiniteTransition
import androidx.compose.animation.core.tween
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.Mic
import androidx.compose.material.icons.filled.Stop
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.graphicsLayer
import androidx.compose.ui.platform.LocalConfiguration
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.text.style.TextDirection
import androidx.compose.ui.unit.dp
import androidx.wear.compose.foundation.ExperimentalWearFoundationApi
import androidx.wear.compose.foundation.lazy.ScalingLazyColumn
import androidx.wear.compose.foundation.lazy.items
import androidx.wear.compose.foundation.lazy.rememberScalingLazyListState
import androidx.wear.compose.material.*
import io.github.ronganam.dana.wear.R
import io.github.ronganam.dana.wear.cards.SnapshotStore
import io.github.ronganam.dana.wear.day.DayActivity
import io.github.ronganam.dana.wear.data.PhoneHandoff
import io.github.ronganam.dana.wear.data.WearPrefs
import io.github.ronganam.dana.wear.perf.WearPerf
import io.github.ronganam.dana.wear.speech.SpeakRule
import io.github.ronganam.dana.wear.ui.WearChatMessage
import io.github.ronganam.dana.wear.ui.WearToolApproval
import io.github.ronganam.dana.wear.ui.WearViewModel
import io.github.ronganam.dana.wear.ui.components.ApprovalCard
import io.github.ronganam.dana.wear.ui.components.EdgeButton
import io.github.ronganam.dana.wear.ui.components.EdgeButtonHeight
import io.github.ronganam.dana.wear.ui.components.FilledButton
import io.github.ronganam.dana.wear.ui.components.StepLine
import io.github.ronganam.dana.wear.ui.components.TextButton
import io.github.ronganam.dana.wear.ui.components.TonalButton
import io.github.ronganam.dana.wear.ui.components.WearMarkdownText
import io.github.ronganam.dana.wear.ui.components.rotaryScroll
import io.github.ronganam.dana.wear.ui.theme.DanaInsets
import io.github.ronganam.dana.wear.ui.theme.DanaMotion
import io.github.ronganam.dana.wear.ui.theme.DanaType
import io.github.ronganam.dana.wear.ui.theme.DanaWear
import kotlinx.coroutines.launch

/**
 * The main screen: the day at a glance while nothing has been said ([TodayBlock]), then the thread (your words on
 * the accent container, Dana's on the surface, her steps as lines), a prompt the run waits on inline at the end
 * (the approval card with its own yes / no), and the mic as the edge button. While a prompt waits the mic turns
 * tonal so the prompt's filled button stays the one emphasised action.
 */
@OptIn(ExperimentalWearFoundationApi::class)
@Composable
fun AssistantScreen(
    viewModel: WearViewModel,
    active: Boolean = true
) {
    val status by viewModel.statusText.collectAsState()
    val isRecording by viewModel.isRecording.collectAsState()
    val chatMessages by viewModel.chatMessages.collectAsState()
    val pendingApproval by viewModel.pendingApproval.collectAsState()
    val pendingSelection by viewModel.pendingSelection.collectAsState()
    val pendingExtension by viewModel.pendingExtension.collectAsState()
    val conversationTitle by viewModel.conversationTitle.collectAsState()
    val currentSession by viewModel.currentSessionId.collectAsState()

    if (isRecording) {
        // DanaPerf: the first frame that shows the listening state.
        LaunchedEffect(Unit) {
            withFrameNanos { }
            WearPerf.mark("listening shown")
        }
    }

    // The phone's snapshot and the pairing's name, read off the main thread; again when the screen empties.
    val context = androidx.compose.ui.platform.LocalContext.current.applicationContext
    val today by produceState(WatchToday.build(null, java.time.LocalTime.now().hour, ""), chatMessages.isEmpty()) {
        value = kotlinx.coroutines.withContext(kotlinx.coroutines.Dispatchers.IO) {
            WatchToday.build(SnapshotStore.load(context), java.time.LocalTime.now().hour, WearPrefs(context).userName)
        }
    }

    val prompt = pendingApproval != null || pendingSelection != null || pendingExtension != null
    // A conversation picked from the list is never the idle day view: its title heads the screen.
    val picked = conversationTitle != null
    val idle = chatMessages.isEmpty() && !prompt && !picked
    val listState = rememberScalingLazyListState()
    val focusRequester = remember { androidx.compose.ui.focus.FocusRequester() }
    val coroutineScope = rememberCoroutineScope()

    // The newest line comes into view; a prompt that just arrived shows from its top (the target and the exact
    // words first, the buttons under them), not centred with its title cut off.
    val topInsetPx = with(androidx.compose.ui.platform.LocalDensity.current) { (LocalConfiguration.current.screenHeightDp * 0.12f).dp.roundToPx() }
    LaunchedEffect(chatMessages.size, prompt) {
        val last = listState.layoutInfo.totalItemsCount - 1
        if (idle || last <= 0) return@LaunchedEffect
        runCatching {
            listState.animateScrollToItem(last)
            if (prompt) {
                val info = listState.layoutInfo
                val size = info.visibleItemsInfo.firstOrNull { it.index == last }?.unadjustedSize ?: return@runCatching
                val room = info.viewportSize.height / 2 - topInsetPx
                if (size / 2 > room) listState.animateScrollToItem(last, room - size / 2)
            }
        }
    }

    val insets = DanaInsets.screen(extraBottom = EdgeButtonHeight)
    Scaffold(
        timeText = { TimeText() },
        positionIndicator = { PositionIndicator(scalingLazyListState = listState) }
    ) {
        val ready = stringResource(R.string.status_ready)
        val busy = setOf(stringResource(R.string.status_processing_voice), stringResource(R.string.status_thinking))
        Box(modifier = Modifier.fillMaxSize()) {
            ScalingLazyColumn(
                state = listState,
                modifier = Modifier
                    .fillMaxSize()
                    .rotaryScroll(listState, focusRequester, active = active),
                contentPadding = insets,
                // Idle, the day's block sits from the top (above the mic) instead of centring the first line.
                autoCentering = if (idle) null else androidx.wear.compose.foundation.lazy.AutoCenteringParams(),
                verticalArrangement = Arrangement.spacedBy(8.dp)
            ) {

                // (Idle, a status line takes the greeting's place: there is no room for both above the mic.)

                // Nothing said yet: the day at a glance.
                if (idle) {
                    item(key = "today") { TodayBlock(today, status = status.takeIf { it != ready }, modifier = Modifier.clickable { context.startActivity(DayActivity.intent(context)) }) }
                }

                // A conversation picked from the list: its title, and the one way back to the shared thread.
                conversationTitle?.let { title ->
                    item(key = "picked") {
                        Column(horizontalAlignment = Alignment.CenterHorizontally, modifier = Modifier.fillMaxWidth()) {
                            Text(
                                title, style = DanaType.Title.copy(textDirection = TextDirection.Content), color = DanaWear.Ink,
                                textAlign = TextAlign.Center, maxLines = 2, overflow = androidx.compose.ui.text.style.TextOverflow.Ellipsis
                            )
                            TextButton(stringResource(R.string.back_to_thread), onClick = { viewModel.showThread() })
                        }
                    }
                }

                items(chatMessages, key = { it.id }) { msg ->
                    ThreadLine(msg, onOpenOnPhone = {
                        coroutineScope.launch {
                            val ok = PhoneHandoff.openThread(context, currentSession)
                            Toast.makeText(context, if (ok) R.string.opened_on_phone else R.string.phone_not_reachable, Toast.LENGTH_SHORT).show()
                        }
                    })
                }

                if (!idle && status != ready) item(key = "status") { StatusLine(status, status in busy) }

                pendingApproval?.let { approval ->
                    item(key = "approval") {
                        ApprovalPrompt(
                            approval,
                            onAnswer = { viewModel.approveAction(it) },
                            onOpenOnPhone = {
                                coroutineScope.launch {
                                    val ok = PhoneHandoff.openThread(context, currentSession)
                                    Toast.makeText(context, if (ok) R.string.opened_on_phone else R.string.phone_not_reachable, Toast.LENGTH_SHORT).show()
                                }
                            }
                        )
                    }
                }

                pendingSelection?.let { selection ->
                    item(key = "selection") {
                        if (selection.phoneOnly) {
                            // A connected app's pick: made only on its card on the phone, as its approve (Cancel works here).
                            Column(verticalArrangement = Arrangement.spacedBy(6.dp)) {
                                ApprovalCard(
                                    title = selection.prompt.ifBlank { stringResource(R.string.choose_an_option) },
                                    body = selection.options.joinToString("\n") { it.label.ifBlank { it.value } },
                                    note = stringResource(R.string.waiting_app_pick, selection.asker)
                                )
                                TextButton(stringResource(R.string.cancel), onClick = { viewModel.submitSelection(emptyList()) })
                                TonalButton(stringResource(R.string.open_on_phone), onClick = {
                                    coroutineScope.launch {
                                        val ok = PhoneHandoff.openThread(context, currentSession)
                                        Toast.makeText(context, if (ok) R.string.opened_on_phone else R.string.phone_not_reachable, Toast.LENGTH_SHORT).show()
                                    }
                                })
                            }
                        } else Column(verticalArrangement = Arrangement.spacedBy(6.dp)) {
                            Text(
                                selection.prompt.ifBlank { stringResource(R.string.choose_an_option) },
                                style = DanaType.Title.copy(textDirection = TextDirection.Content), color = DanaWear.Ink,
                                textAlign = TextAlign.Center, modifier = Modifier.fillMaxWidth()
                            )
                            // The watch picks a single option per tap; for a multi-select that means choosing one.
                            selection.options.take(4).forEachIndexed { idx, option ->
                                TonalButton(option.label.ifBlank { option.value }, onClick = { viewModel.submitSelection(listOf(idx)) })
                            }
                        }
                    }
                }

                pendingExtension?.let { extension ->
                    item(key = "extension") {
                        Column(verticalArrangement = Arrangement.spacedBy(6.dp)) {
                            ApprovalCard(title = stringResource(R.string.step_limit_reached), body = extension.summary)
                            FilledButton(stringResource(R.string.give_more_steps), onClick = { viewModel.extendIterations() })
                            TextButton(stringResource(R.string.stop_here), onClick = { viewModel.declineIterations() })
                        }
                    }
                }
            }

            MicButton(
                isRecording = isRecording,
                filled = !prompt,
                onClick = { if (isRecording) viewModel.stopVoiceRecording() else viewModel.startVoiceRecording() },
                modifier = Modifier.align(Alignment.BottomCenter)
            )
        }
    }
}

/** What the turn is doing ("Thinking…"), with a spinner while busy. */
@Composable
private fun StatusLine(status: String, busy: Boolean) {
    Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.Center, modifier = Modifier.fillMaxWidth()) {
        if (busy) {
            CircularProgressIndicator(modifier = Modifier.size(16.dp), strokeWidth = 2.dp, indicatorColor = DanaWear.Accent)
            Spacer(modifier = Modifier.width(6.dp))
        }
        Text(status, style = DanaType.Supporting, color = DanaWear.InkSoft, textAlign = TextAlign.Center)
    }
}

/** One line of the thread: your words, Dana's reply (with "Open on phone" when it is long), or a step. */
@Composable
private fun ThreadLine(msg: WearChatMessage, onOpenOnPhone: () -> Unit) {
    if (msg.isToolCall) StepLine(msg.text, failed = msg.failed, error = msg.error)
    else Bubble(msg, onOpenOnPhone)
}

@Composable
private fun Bubble(msg: WearChatMessage, onOpenOnPhone: () -> Unit) {
    val maxWidth = (LocalConfiguration.current.screenWidthDp * 0.78f).dp
    Column(modifier = Modifier.fillMaxWidth(), horizontalAlignment = if (msg.isUser) Alignment.End else Alignment.Start) {
        Box(
            modifier = Modifier
                .widthIn(max = maxWidth)
                .clip(RoundedCornerShape(18.dp))
                .background(if (msg.isUser) DanaWear.AccentContainer else DanaWear.Surface)
                .padding(horizontal = 12.dp, vertical = 8.dp)
        ) {
            if (msg.isUser) Text(msg.text, style = DanaType.Body, color = DanaWear.Ink)
            else WearMarkdownText(text = msg.text, color = DanaWear.Ink, style = DanaType.Body)
        }
        if (!msg.isUser && !msg.isStreaming && SpeakRule.isLong(msg.text)) {
            TextButton(stringResource(R.string.open_on_phone), onClick = onOpenOnPhone, modifier = Modifier.padding(top = 2.dp))
        }
    }
}

/**
 * The approval the run waits on: the card in the server's words (the title naming the target, the exact words),
 * then the filled yes and the text no. Cut words, or a connected app's request (who asks, as its pick shows),
 * offer only the no, and the phone.
 */
@Composable
private fun ApprovalPrompt(approval: WearToolApproval, onAnswer: (Boolean) -> Unit, onOpenOnPhone: () -> Unit) {
    val title = approval.title.ifBlank { stringResource(R.string.approval_fallback_title, approval.toolName.replace('_', ' ')) }
    Column(verticalArrangement = Arrangement.spacedBy(6.dp)) {
        ApprovalCard(
            title = title,
            bodyLabel = approval.bodyLabel,
            body = approval.body,
            note = when {
                approval.asker.isNotBlank() -> stringResource(R.string.waiting_app, approval.asker)
                approval.cut -> stringResource(R.string.waiting_cut)
                else -> ""
            }
        )
        if (!approval.phoneOnly) FilledButton(approval.yes.ifBlank { stringResource(R.string.approve) }, onClick = { onAnswer(true) })
        TextButton(approval.no.ifBlank { stringResource(R.string.deny) }, onClick = { onAnswer(false) })
        if (approval.phoneOnly) TonalButton(stringResource(R.string.open_on_phone), onClick = onOpenOnPhone)
    }
}

/** The mic at the bottom edge: filled (the screen's one primary action), tonal while a prompt waits. */
@Composable
private fun MicButton(isRecording: Boolean, filled: Boolean, onClick: () -> Unit, modifier: Modifier = Modifier) {
    val label = stringResource(if (isRecording) R.string.stop else R.string.speak)
    EdgeButton(onClick = onClick, contentDescription = label, filled = filled || isRecording, modifier = modifier) {
        val tint = if (filled || isRecording) DanaWear.OnFilled else DanaWear.Ink
        Box(contentAlignment = Alignment.Center) {
            // Only while listening, and never with motion turned off: it stops with the turn.
            if (isRecording && DanaMotion.enabled()) ListeningRing(tint)
            Icon(
                imageVector = if (isRecording) Icons.Default.Stop else Icons.Default.Mic,
                contentDescription = null,
                tint = tint,
                modifier = Modifier.size(26.dp)
            )
        }
    }
}

/**
 * The listening ring: an outline that grows from the mic and fades, over and over while listening. Composed only
 * while listening, so it stops with the turn; the frame reads its value in the layer only (no recomposition).
 */
@Composable
private fun ListeningRing(color: androidx.compose.ui.graphics.Color) {
    val transition = rememberInfiniteTransition(label = "listening")
    val t = transition.animateFloat(
        initialValue = 0f,
        targetValue = 1f,
        animationSpec = infiniteRepeatable(tween(1400, easing = LinearEasing), RepeatMode.Restart),
        label = "pulse"
    )
    Box(
        Modifier
            .size(30.dp)
            .graphicsLayer {
                val v = t.value
                scaleX = 1f + 0.5f * v
                scaleY = 1f + 0.5f * v
                alpha = 0.7f * (1f - v)
            }
            .border(2.dp, color, CircleShape)
    )
}
