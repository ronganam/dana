package io.github.ronganam.dana.ui.components

import android.Manifest
import android.content.pm.PackageManager
import android.widget.Toast
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.PickVisualMediaRequest
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.animation.AnimatedContent
import androidx.compose.animation.AnimatedVisibility
import androidx.compose.animation.EnterTransition
import androidx.compose.animation.ExitTransition
import androidx.compose.animation.core.Animatable
import androidx.compose.animation.core.FastOutSlowInEasing
import androidx.compose.animation.core.LinearEasing
import androidx.compose.animation.core.Spring
import androidx.compose.animation.core.animateFloatAsState
import androidx.compose.animation.core.spring
import androidx.compose.animation.core.tween
import androidx.compose.animation.fadeIn
import androidx.compose.animation.fadeOut
import androidx.compose.animation.scaleIn
import androidx.compose.animation.scaleOut
import androidx.compose.animation.slideInVertically
import androidx.compose.animation.slideOutVertically
import androidx.compose.animation.togetherWith
import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.ExperimentalFoundationApi
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.gestures.awaitEachGesture
import androidx.compose.foundation.gestures.awaitFirstDown
import androidx.compose.foundation.gestures.awaitTouchSlopOrCancellation
import androidx.compose.foundation.gestures.detectVerticalDragGestures
import androidx.compose.foundation.gestures.scrollBy
import androidx.compose.foundation.interaction.MutableInteractionSource
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.BoxWithConstraints
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.WindowInsets
import androidx.compose.foundation.layout.consumeWindowInsets
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.imePadding
import androidx.compose.foundation.layout.navigationBars
import androidx.compose.foundation.layout.navigationBarsPadding
import androidx.compose.foundation.layout.offset
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.statusBars
import androidx.compose.foundation.layout.statusBarsPadding
import androidx.compose.foundation.layout.widthIn
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.lazy.rememberLazyListState
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.Close
import androidx.compose.material.icons.filled.Mic
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableFloatStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.alpha
import androidx.compose.ui.draw.clip
import androidx.compose.ui.draw.drawBehind
import androidx.compose.ui.draw.shadow
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.graphicsLayer
import androidx.compose.ui.input.pointer.pointerInput
import androidx.compose.ui.input.pointer.positionChange
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.text.TextRange
import androidx.compose.ui.text.input.TextFieldValue
import androidx.compose.ui.unit.IntOffset
import androidx.compose.ui.unit.dp
import androidx.core.content.ContextCompat
import coil.compose.AsyncImage
import io.github.ronganam.dana.data.chat.ThreadItem
import io.github.ronganam.dana.data.chat.ThreadModel
import io.github.ronganam.dana.ui.components.assistant.AssistantNow
import io.github.ronganam.dana.ui.components.answerui.AnswerUiActions
import io.github.ronganam.dana.ui.components.answerui.AnswerUiStyle
import io.github.ronganam.dana.ui.components.assistant.ScreenPill
import io.github.ronganam.dana.ui.screens.chat.ApprovalCard
import io.github.ronganam.dana.ui.screens.chat.AskField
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
import io.github.ronganam.dana.ui.theme.Motion
import io.github.ronganam.dana.ui.theme.circuitColors
import io.github.ronganam.dana.ui.theme.richMotion
import io.github.ronganam.dana.ui.viewmodels.MainViewModel
import kotlinx.coroutines.launch
import kotlin.math.roundToInt

enum class AssistantOverlayState {
    EXPANDED,
    MINIMIZED
}

/**
 * Power-button assistant: a bottom sheet (28dp top corners, full width up to
 * 600dp, centred beyond) over whatever app is underneath, with the
 * conversation's own pieces (docs/design.md §5 "Assistant sheet"): the
 * header with ✕ (the one way to close; the scrim and a pull down minimise),
 * the same messages, steps and approval card as the thread, the screen as
 * the context pill and the same ask field at the bottom. Minimised: a
 * draggable bubble. android/DESIGN.md "Power-button assistant".
 */
@OptIn(ExperimentalFoundationApi::class)
@Composable
fun FloatingAssistantOverlay(
    viewModel: MainViewModel,
    /** Null hides "Open in Dana" (the kiosk has no app to move to). */
    onMoveToApp: (() -> Unit)?,
    onDismiss: () -> Unit,
    onUpdateTouchableRegion: (Boolean, android.graphics.Region) -> Unit = { _, _ -> },
    /** When set, "minimise" (scrim tap, pull down, the menu) calls this instead of showing the bubble. */
    onMinimizeOverride: (() -> Unit)? = null,
    modifier: Modifier = Modifier,
    /**
     * The phone's power-button sheet: the screen (include the app underneath
     * with the next message). Null on the kiosk.
     */
    screenShare: io.github.ronganam.dana.ui.viewmodels.ScreenShareController? = null,
    /** Opens the system's assistant settings (the screen pill's fix). */
    onOpenAssistSettings: () -> Unit = {},
    /**
     * The phone sheet's photo "+" ([camera]: Take a photo, else Choose a
     * photo): its `:session` process has no activity to return a result to,
     * so the session hands it to a helper activity. Null (kiosk): this
     * composable's own launchers.
     */
    onPhoto: ((camera: Boolean) -> Unit)? = null,
    /** A running step's "Watch" (the browser): opens that screen of the app. Null hides it (the kiosk). */
    onWatch: ((route: String) -> Unit)? = null,
    /** An answer's `open` button or list item: goes to that Dana path in the app. Null leaves them out (the kiosk). */
    onOpenPath: ((path: String) -> Unit)? = null,
    /**
     * Show a connected app's held calls waiting for the owner ([MainViewModel.heldController]) and the short Now
     * block ([AssistantNow]): the phone's sheet. False on the kiosk: a shared screen in the room is no place to
     * approve another app's send, and it shows the day itself.
     */
    heldCalls: Boolean = false
) {
    val context = LocalContext.current
    val density = LocalDensity.current
    val scope = rememberCoroutineScope()
    val c = circuitColors

    val chat = viewModel.chatController
    val messages by chat.chatMessages.collectAsState()
    val isRecording by chat.isRecording.collectAsState()
    val heard by chat.heard.collectAsState()
    val voiceLevel by chat.voiceLevel.collectAsState()
    val isStreaming by chat.isStreaming.collectAsState()
    val statusText by chat.chatStatusText.collectAsState()
    val currentSessionId by chat.currentSessionId.collectAsState()
    val pendingImageUri by chat.pendingImageUri.collectAsState()
    val selectionRequest by chat.selectionRequest.collectAsState()
    val serverStatus by viewModel.serverStatus.collectAsState()
    val undos by chat.undos.collectAsState()
    val threadMode = chat.isThreadMode
    val memoryState by chat.memory.collectAsState()
    val clearing by chat.clearing.collectAsState()
    val inThread by chat.inThread.collectAsState()
    val memory = if (threadMode && inThread) memoryState else ThreadModel.Memory.Unknown
    val memoryNow = rememberMemoryNow(memory)
    // The transcript with the "New topic" divider; older rows dimmed.
    val rows = remember(messages, memory, memoryNow) {
        ThreadModel.withMemory(messages.map { ThreadModel.Row.Message(it) }, messages, memory, memoryNow)
    }
    // Turns that arrive while the sheet is open rise in (not the ones there when it opened).
    val arrivals = remember { TailArrivals() }
    // As in the thread: a turn's steps with its reply, a call that asks first in the warm card.
    val items = remember(rows) { ThreadItem.of(rows) }
    val fresh = remember(items) { arrivals.fresh(items.map { it.key }) }
    val rich = richMotion
    // The sheet's fresh view hides older messages Dana may still have in mind: say so.
    val remembersHidden = remember(messages, memory, memoryNow) { ThreadModel.remembersEarlier(messages, memory, memoryNow) }
    val newTopic: (() -> Unit)? = if (memory.remembersAt(memoryNow)) ({
        chat.clearThread { Toast.makeText(context, it, Toast.LENGTH_SHORT).show() }
    }) else null
    val screenState = screenShare?.state?.collectAsState()?.value

    var overlayState by remember { mutableStateOf(AssistantOverlayState.EXPANDED) }
    val minimize: () -> Unit = {
        if (onMinimizeOverride != null) onMinimizeOverride() else overlayState = AssistantOverlayState.MINIMIZED
    }
    var input by remember { mutableStateOf(TextFieldValue("")) }
    val listState = rememberLazyListState()

    // Vertical drag of the sheet (px, only downward is meaningful)
    var sheetDragY by remember { mutableFloatStateOf(0f) }

    // Bubble position with edge-snapping physics
    val bubbleAnimX = remember { Animatable(0f) }
    val bubbleAnimY = remember { Animatable(300f) }
    var hasInitializedBubblePos by remember { mutableStateOf(false) }
    var isBubbleDragging by remember { mutableStateOf(false) }

    // Reads a reply aloud from its long-press menu (the engine binds on first use).
    val tapToSpeech = remember(context) { TapToSpeech(context) }
    DisposableEffect(tapToSpeech) { onDispose { tapToSpeech.shutdown() } }

    val registryOwner = androidx.activity.compose.LocalActivityResultRegistryOwner.current
    val recordAudioPermissionLauncher = if (registryOwner != null) {
        rememberLauncherForActivityResult(ActivityResultContracts.RequestPermission()) { granted ->
            if (granted) chat.startVoiceRecording()
        }
    } else null
    val imagePickerLauncher = rememberLauncherForActivityResult(ActivityResultContracts.PickVisualMedia()) { uri ->
        if (uri != null) chat.setPendingImage(uri)
    }
    val takePhoto = rememberTakePhoto { chat.setPendingImage(it) }

    // Keep the latest turn in view
    LaunchedEffect(messages.size, rows.size) {
        if (messages.isNotEmpty() && listState.layoutInfo.totalItemsCount > 0) {
            listState.animateScrollToItem(listState.layoutInfo.totalItemsCount - 1)
        }
    }
    // Follow a reply while it streams in, unless the user scrolled up to read.
    val streamingLength = messages.lastOrNull()?.takeIf { it.isStreaming }?.let { it.message.length + it.reasoning.length } ?: -1
    LaunchedEffect(streamingLength) {
        if (streamingLength < 0) return@LaunchedEffect
        val info = listState.layoutInfo
        val lastVisible = info.visibleItemsInfo.lastOrNull()?.index ?: return@LaunchedEffect
        if (lastVisible >= info.totalItemsCount - 2) listState.scrollBy(10_000f)
    }
    // A turn just finished: show the end (receipts and "Open the thread" come after the reply).
    LaunchedEffect(isStreaming, undos.size) {
        if (!isStreaming && listState.layoutInfo.totalItemsCount > 0) {
            kotlinx.coroutines.delay(150)
            listState.animateScrollToItem(listState.layoutInfo.totalItemsCount - 1)
        }
    }
    // A connected app's calls waiting for the owner: the chat's approval card, after the conversation.
    val heldAll by viewModel.heldController.calls.collectAsState()
    val heldAnswers by viewModel.heldController.answers.collectAsState()
    val heldPaused by viewModel.heldController.paused.collectAsState()
    val heldRefusals by viewModel.heldController.refusals.collectAsState()
    val held = if (heldCalls) heldAll else emptyList()
    // Scroll to reveal a prompt: a selection, or a tool that asks first.
    val pendingApproval by chat.pendingApproval.collectAsState()
    val pendingExtension by chat.pendingExtension.collectAsState()
    // An answer's buttons, as in the thread; its groups a step above the sheet.
    val askEnabled = !isStreaming && pendingApproval == null && selectionRequest == null && pendingExtension == null
    val answer = remember(askEnabled, onOpenPath) {
        AnswerUiActions(onAsk = { surface, button -> chat.tapAnswer(surface, button) }, onOpen = onOpenPath, askEnabled = askEnabled)
    }
    val answerStyle = AnswerUiStyle.phone(group = MaterialTheme.colorScheme.surfaceContainerHigh)
    val heldIds = held.map { it.id }
    LaunchedEffect(selectionRequest, pendingApproval, heldIds) {
        if ((selectionRequest != null || pendingApproval != null || heldIds.isNotEmpty()) && listState.layoutInfo.totalItemsCount > 0) {
            kotlinx.coroutines.delay(150)
            listState.animateScrollToItem(listState.layoutInfo.totalItemsCount - 1)
        }
    }
    // Expand whenever a new session starts
    LaunchedEffect(currentSessionId) {
        if (currentSessionId.isNotEmpty()) overlayState = AssistantOverlayState.EXPANDED
    }

    val toggleVoice: () -> Unit = {
        val hasPermission = ContextCompat.checkSelfPermission(context, Manifest.permission.RECORD_AUDIO) == PackageManager.PERMISSION_GRANTED
        when {
            !hasPermission -> recordAudioPermissionLauncher?.launch(Manifest.permission.RECORD_AUDIO)
            isRecording -> chat.stopVoiceRecording()
            else -> chat.startVoiceRecording()
        }
    }

    BoxWithConstraints(
        modifier = modifier
            .fillMaxSize()
            .statusBarsPadding()
            .navigationBarsPadding()
    ) {
        val screenWidthPx = with(density) { maxWidth.toPx() }
        val screenHeightPx = with(density) { maxHeight.toPx() }
        val bubbleSizeDp = 64.dp
        val bubbleSizePx = with(density) { bubbleSizeDp.toPx() }

        if (!hasInitializedBubblePos && screenWidthPx > 0f) {
            LaunchedEffect(screenWidthPx) {
                bubbleAnimX.snapTo(screenWidthPx - bubbleSizePx - with(density) { 16.dp.toPx() })
                bubbleAnimY.snapTo(screenHeightPx * 0.4f)
                hasInitializedBubblePos = true
            }
        }

        // Touches pass through around the bubble when minimised
        LaunchedEffect(overlayState, bubbleAnimX.value, bubbleAnimY.value, isBubbleDragging, screenWidthPx, screenHeightPx) {
            if (overlayState == AssistantOverlayState.MINIMIZED && screenWidthPx > 0f) {
                val pad = with(density) { 10.dp.toPx() }
                val region = android.graphics.Region(
                    android.graphics.Rect(
                        (bubbleAnimX.value - pad).roundToInt().coerceAtLeast(0),
                        (bubbleAnimY.value - pad).roundToInt().coerceAtLeast(0),
                        (bubbleAnimX.value + bubbleSizePx + pad).roundToInt(),
                        (bubbleAnimY.value + bubbleSizePx + pad).roundToInt()
                    )
                )
                if (isBubbleDragging) {
                    val dismissWidth = with(density) { 180.dp.toPx() }
                    val dismissHeight = with(density) { 120.dp.toPx() }
                    region.union(
                        android.graphics.Rect(
                            ((screenWidthPx - dismissWidth) / 2).roundToInt().coerceAtLeast(0),
                            (screenHeightPx - dismissHeight).roundToInt().coerceAtLeast(0),
                            ((screenWidthPx + dismissWidth) / 2).roundToInt(),
                            screenHeightPx.roundToInt()
                        )
                    )
                }
                onUpdateTouchableRegion(true, region)
            } else {
                onUpdateTouchableRegion(false, android.graphics.Region())
            }
        }

        // Scrim (no AnimatedVisibility so the clickable can't intercept touches during exit)
        if (overlayState == AssistantOverlayState.EXPANDED) {
            val scrimAlpha = (0.5f - (sheetDragY / (screenHeightPx.coerceAtLeast(1f))) * 0.6f).coerceIn(0.15f, 0.5f)
            val scrimIn = remember { Animatable(if (rich) 0f else 1f) }
            LaunchedEffect(Unit) { scrimIn.animateTo(1f, Motion.base()) }
            Box(
                modifier = Modifier
                    .fillMaxSize()
                    .drawBehind { drawRect(Color.Black.copy(alpha = scrimAlpha * scrimIn.value)) }
                    .clickable(indication = null, interactionSource = remember { MutableInteractionSource() }) { minimize() }
            )
        }

        AnimatedContent(
            targetState = overlayState,
            transitionSpec = {
                if (!rich) {
                    EnterTransition.None togetherWith ExitTransition.None
                } else if (targetState == AssistantOverlayState.EXPANDED) {
                    (fadeIn(Motion.arrive(Motion.BASE)) + slideInVertically(Motion.arrive(Motion.SLOW)) { it / 3 })
                        .togetherWith(fadeOut(Motion.leave()))
                } else {
                    fadeIn(tween(220, easing = FastOutSlowInEasing)) + scaleIn(
                        initialScale = 0.85f,
                        animationSpec = spring(dampingRatio = 0.75f, stiffness = Spring.StiffnessMediumLow)
                    ) togetherWith (fadeOut(tween(150, easing = LinearEasing)) + slideOutVertically(tween(200)) { it / 4 })
                }
            },
            label = "overlay_transition"
        ) { state ->
            when (state) {
                AssistantOverlayState.EXPANDED -> {
                    val sheetMaxHeight = if (maxHeight > 760.dp) maxHeight * 0.72f else maxHeight * 0.86f
                    val hasUserTurn = messages.any { it.isUser }
                    val status = when {
                        isRecording -> "Listening"
                        isStreaming -> statusText.ifBlank { "Working" }
                        // Why listening ended without a message ("Didn't catch that", unreachable…): never just go quiet.
                        statusText.isNotBlank() -> statusText
                        serverStatus.isOffline -> "Server unreachable"
                        else -> ""
                    }
                    Box(Modifier.fillMaxSize().imePadding(), contentAlignment = Alignment.BottomCenter) {
                        val sheetShape = RoundedCornerShape(topStart = 28.dp, topEnd = 28.dp)
                        val sheetColor = MaterialTheme.colorScheme.surfaceContainerLow
                        val navBottom = WindowInsets.navigationBars.getBottom(density).toFloat()
                        Surface(
                            modifier = Modifier
                                .offset { IntOffset(0, sheetDragY.coerceAtLeast(0f).roundToInt()) }
                                .padding(top = 8.dp)
                                .widthIn(max = 600.dp)
                                .fillMaxWidth()
                                .heightIn(min = 280.dp, max = sheetMaxHeight)
                                // Its colour runs on under the navigation bar so nothing shows below it.
                                .drawBehind {
                                    drawRect(sheetColor, topLeft = Offset(0f, size.height - 1f), size = androidx.compose.ui.geometry.Size(size.width, navBottom + 1f))
                                }
                                // No shadow: the scrim sets it apart, and a shadow would seam it from its colour under the bar.
                                .clip(sheetShape)
                                // Taps inside the sheet never reach the scrim
                                .clickable(indication = null, interactionSource = remember { MutableInteractionSource() }) { },
                            color = sheetColor,
                            shape = sheetShape
                        ) {
                            Column(Modifier.fillMaxWidth()) {
                                // Grab zone: pull down to minimise
                                Column(
                                    Modifier
                                        .fillMaxWidth()
                                        .pointerInput(Unit) {
                                            detectVerticalDragGestures(
                                                onDragEnd = {
                                                    if (sheetDragY > with(density) { 96.dp.toPx() }) minimize()
                                                    sheetDragY = 0f
                                                },
                                                onDragCancel = { sheetDragY = 0f }
                                            ) { change, dy ->
                                                change.consume()
                                                sheetDragY = (sheetDragY + dy).coerceAtLeast(0f)
                                            }
                                        }
                                ) {
                                    Box(
                                        Modifier
                                            .align(Alignment.CenterHorizontally)
                                            .padding(top = 10.dp)
                                            .size(width = 32.dp, height = 4.dp)
                                            .clip(RoundedCornerShape(2.dp))
                                            .background(MaterialTheme.colorScheme.outlineVariant)
                                    )
                                    val menu = buildList {
                                        if (newTopic != null && !clearing && !isStreaming) add(MenuEntry("New topic", newTopic))
                                        if (!threadMode) add(MenuEntry("New conversation") { viewModel.startNewSession(saveOld = true) })
                                        if (onMoveToApp != null) add(MenuEntry("Open in Dana", onMoveToApp))
                                        add(MenuEntry("Minimise to a bubble", minimize))
                                    }
                                    ConversationHeader(title = "Dana", status = status, menu = menu, onClose = onDismiss)
                                }

                                ServerStatusBanner(
                                    status = serverStatus,
                                    onRetry = { viewModel.recheckServer() },
                                    modifier = Modifier.align(Alignment.CenterHorizontally).consumeWindowInsets(WindowInsets.statusBars)
                                )

                                LazyColumn(
                                    state = listState,
                                    modifier = Modifier.weight(1f, fill = false).fillMaxWidth(),
                                    contentPadding = PaddingValues(start = 20.dp, end = 16.dp, top = 4.dp, bottom = 12.dp),
                                    verticalArrangement = Arrangement.spacedBy(12.dp)
                                ) {
                                    if (!hasUserTurn && messages.none { it.toolCall != null } && pendingApproval == null && held.isEmpty()) {
                                        if (heldCalls && onWatch != null) item(key = "now") {
                                            AssistantNow(viewModel.nowController, onOpen = onWatch)
                                        }
                                        item(key = "empty") {
                                            val addons by viewModel.addons.collectAsState()
                                            ConversationEmpty(
                                                remember(addons) { Suggestions.of(java.time.LocalTime.now(), addons) },
                                                onPick = { s ->
                                                    when (s) {
                                                        is Suggestion.Draft -> input = TextFieldValue(s.prefix, TextRange(s.prefix.length))
                                                        is Suggestion.Send -> chat.sendChatMessage(s.text)
                                                    }
                                                }
                                            )
                                        }
                                    }
                                    if (remembersHidden) {
                                        item(key = "remembers_hidden") {
                                            ConversationTimeLine(
                                                if (messages.any { !it.isThinking }) "Dana also remembers earlier messages" else "Dana remembers the last conversation",
                                                Modifier.animateItem(fadeInSpec = null, fadeOutSpec = null)
                                            )
                                        }
                                    }
                                    val lastToolsKey = items.lastOrNull { it is ThreadItem.Tools }?.key
                                    items(items, key = { it.key }) { item ->
                                        val anim = Modifier.animateItem(fadeInSpec = null, fadeOutSpec = null).riseIn(item.key in fresh)
                                        when (item) {
                                            is ThreadItem.Plain -> when (val row = item.row) {
                                                is ThreadModel.Row.MemoryLine -> TopicDivider(row.label, Modifier.animateItem(fadeInSpec = null, fadeOutSpec = null))
                                                is ThreadModel.Row.Message -> Column(anim.then(if (row.forgotten) Modifier.alpha(FORGOTTEN_ALPHA) else Modifier)) {
                                                    ConversationMessage(
                                                        msg = row.msg,
                                                        serverUrl = viewModel.serverConfig.url,
                                                        apiToken = viewModel.serverConfig.token,
                                                        onSpeak = { tapToSpeech.speak(it) },
                                                        modifier = if (row.msg.ignored) Modifier.alpha(IGNORED_ALPHA) else Modifier,
                                                        answer = answer,
                                                        answerStyle = answerStyle
                                                    )
                                                    // Spoken words that didn't sound meant for Dana: nothing ran.
                                                    if (row.msg.ignored && row.msg.isUser) IgnoredNote(onRunAnyway = { chat.runAnyway(row.msg) })
                                                    if (row.msg.failed && row.msg.id == messages.lastOrNull()?.id) TryAgainButton(
                                                        onClick = { chat.retry(row.msg) },
                                                        modifier = Modifier.offset(x = (-12).dp)
                                                    )
                                                }
                                                is ThreadModel.Row.Separator -> {}
                                            }
                                            is ThreadItem.Tools -> ToolTurn(
                                                item,
                                                modifier = anim.then(if (item.forgotten) Modifier.alpha(FORGOTTEN_ALPHA) else Modifier),
                                                onRetry = if (item.key == lastToolsKey && !isStreaming) ({ chat.retryLast() }) else null,
                                                onWatch = onWatch,
                                                reply = item.reply?.let { r ->
                                                    {
                                                        ConversationMessage(
                                                            msg = r,
                                                            serverUrl = viewModel.serverConfig.url,
                                                            apiToken = viewModel.serverConfig.token,
                                                            onSpeak = { tapToSpeech.speak(it) },
                                                            answer = answer,
                                                            answerStyle = answerStyle
                                                        )
                                                    }
                                                }
                                            )
                                            is ThreadItem.Approval -> ApprovalCard(
                                                item.entry,
                                                onApprove = { read -> chat.approveAction(read, item.entry.toolCallId) }, onDeny = { chat.denyAction(item.entry.toolCallId) },
                                                modifier = anim
                                            )
                                        }
                                    }
                                    // A connected app waits on these: answered here as on Now.
                                    items(held, key = { "held_" + it.id }) { call ->
                                        io.github.ronganam.dana.ui.components.HeldCallCard(
                                            call, heldAnswers[call.id],
                                            onApprove = { read -> viewModel.heldController.approve(call, read) },
                                            onDeny = { viewModel.heldController.deny(call) },
                                            modifier = Modifier.animateItem(fadeInSpec = null, fadeOutSpec = null),
                                            refusal = heldPaused ?: heldRefusals[call.id]
                                        )
                                    }
                                    // Receipts under the reply, as in the thread.
                                    if (undos.isNotEmpty()) {
                                        item(key = "undos") {
                                            io.github.ronganam.dana.ui.shell.UndoRows(
                                                undos,
                                                onUndo = { chat.undo(it) },
                                                modifier = Modifier.animateItem(fadeInSpec = null, fadeOutSpec = null)
                                            )
                                        }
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
                                    // Continue where there is room: the same conversation in the app.
                                    if (hasUserTurn && !isStreaming && onMoveToApp != null) {
                                        item(key = "open_thread") {
                                            TextButton(onClick = onMoveToApp, modifier = Modifier.offset(x = (-12).dp).heightIn(min = 48.dp)) {
                                                Text("Open the conversation in Dana", style = MaterialTheme.typography.labelLarge, color = c.accent)
                                            }
                                        }
                                    }
                                }

                                // The bottom: what goes with the message, a picked photo, the ask field.
                                Column(Modifier.fillMaxWidth().padding(start = 12.dp, end = 12.dp, top = 4.dp, bottom = 14.dp)) {
                                    if (screenShare != null && screenState != null) {
                                        ScreenPill(
                                            state = screenState,
                                            onTap = { screenShare.tap() },
                                            onRemove = { screenShare.remove() },
                                            onOpenSettings = onOpenAssistSettings,
                                            modifier = Modifier.padding(start = 4.dp, bottom = 8.dp)
                                        )
                                    }
                                    pendingImageUri?.let { uri ->
                                        Row(Modifier.padding(start = 4.dp, bottom = 8.dp), verticalAlignment = Alignment.CenterVertically) {
                                            AsyncImage(
                                                model = uri,
                                                contentDescription = "Image to send",
                                                contentScale = ContentScale.Crop,
                                                modifier = Modifier.size(56.dp).clip(RoundedCornerShape(12.dp))
                                            )
                                            IconButton(onClick = { chat.clearPendingImage() }) {
                                                Icon(Icons.Default.Close, contentDescription = "Remove the image", tint = c.inkSoft)
                                            }
                                        }
                                    }
                                    AskField(
                                        value = input,
                                        onValueChange = { input = it },
                                        listening = isRecording,
                                        heard = heard,
                                        level = voiceLevel,
                                        warming = isRecording && voiceLevel == null,
                                        streaming = isStreaming,
                                        canSend = input.text.isNotBlank() || pendingImageUri != null,
                                        offline = serverStatus.isOffline,
                                        onSend = {
                                            if (input.text.isNotBlank() || pendingImageUri != null) {
                                                if (chat.sendChatMessage(input.text.trim())) input = TextFieldValue("")
                                            }
                                        },
                                        onMic = toggleVoice,
                                        onHold = chat::holdVoice,
                                        onStop = { chat.stopAssistant() },
                                        attach = {
                                            PhotoButton(
                                                onTakePhoto = { if (onPhoto != null) onPhoto(true) else takePhoto() },
                                                onChoosePhoto = {
                                                    if (onPhoto != null) onPhoto(false)
                                                    else imagePickerLauncher.launch(PickVisualMediaRequest(ActivityResultContracts.PickVisualMedia.ImageOnly))
                                                },
                                                tint = c.inkSoft
                                            )
                                        }
                                    )
                                }
                            }
                        }
                    }
                }

                AssistantOverlayState.MINIMIZED -> {
                    val dismissCenterY = screenHeightPx - with(density) { 60.dp.toPx() }
                    val centerX = screenWidthPx / 2
                    val bubbleCenterX = bubbleAnimX.value + bubbleSizePx / 2
                    val bubbleCenterY = bubbleAnimY.value + bubbleSizePx / 2
                    val distToDismiss = kotlin.math.hypot(bubbleCenterX - centerX, bubbleCenterY - dismissCenterY)
                    val isOverDismissTarget = isBubbleDragging && (
                        distToDismiss < with(density) { 100.dp.toPx() } ||
                            (bubbleCenterY > screenHeightPx - with(density) { 130.dp.toPx() } && kotlin.math.abs(bubbleCenterX - centerX) < with(density) { 100.dp.toPx() })
                        )

                    Box(modifier = Modifier.fillMaxSize()) {
                        // Dismiss target (shown while dragging the bubble)
                        AnimatedVisibility(
                            visible = isBubbleDragging,
                            enter = fadeIn(animationSpec = tween(150)) + scaleIn(initialScale = 0.8f),
                            exit = fadeOut(animationSpec = tween(150)) + scaleOut(targetScale = 0.8f),
                            modifier = Modifier.align(Alignment.BottomCenter).padding(bottom = 28.dp)
                        ) {
                            val danger = MaterialTheme.colorScheme.error
                            Surface(
                                shape = CircleShape,
                                color = if (isOverDismissTarget) danger else MaterialTheme.colorScheme.surfaceContainerHigh,
                                border = BorderStroke(
                                    if (isOverDismissTarget) 2.dp else 1.dp,
                                    if (isOverDismissTarget) MaterialTheme.colorScheme.onError else MaterialTheme.colorScheme.outline
                                ),
                                modifier = Modifier.size(if (isOverDismissTarget) 72.dp else 56.dp)
                            ) {
                                Box(contentAlignment = Alignment.Center) {
                                    Icon(
                                        imageVector = Icons.Default.Close,
                                        contentDescription = "Dismiss",
                                        tint = if (isOverDismissTarget) MaterialTheme.colorScheme.onError else MaterialTheme.colorScheme.onSurfaceVariant,
                                        modifier = Modifier.size(if (isOverDismissTarget) 34.dp else 24.dp)
                                    )
                                }
                            }
                        }

                        AssistantBubble(
                            bubbleX = bubbleAnimX.value,
                            bubbleY = bubbleAnimY.value,
                            live = isRecording || isStreaming,
                            isOverDismiss = isOverDismissTarget,
                            onTap = { overlayState = AssistantOverlayState.EXPANDED },
                            onDragStart = { isBubbleDragging = true },
                            onDrag = { dx, dy ->
                                scope.launch {
                                    bubbleAnimX.snapTo(bubbleAnimX.value + dx)
                                    bubbleAnimY.snapTo(
                                        (bubbleAnimY.value + dy).coerceIn(
                                            with(density) { 16.dp.toPx() },
                                            screenHeightPx - bubbleSizePx - with(density) { 16.dp.toPx() }
                                        )
                                    )
                                }
                            },
                            onDragEnd = {
                                val currentCenterX = bubbleAnimX.value + bubbleSizePx / 2
                                val currentCenterY = bubbleAnimY.value + bubbleSizePx / 2
                                val currentDist = kotlin.math.hypot(currentCenterX - centerX, currentCenterY - dismissCenterY)
                                val shouldDismiss = currentDist < with(density) { 100.dp.toPx() } ||
                                    (currentCenterY > screenHeightPx - with(density) { 130.dp.toPx() } && kotlin.math.abs(currentCenterX - centerX) < with(density) { 100.dp.toPx() })
                                if (shouldDismiss) {
                                    onDismiss()
                                } else {
                                    scope.launch {
                                        val leftTarget = with(density) { 16.dp.toPx() }
                                        val rightTarget = screenWidthPx - bubbleSizePx - with(density) { 16.dp.toPx() }
                                        val targetX = if (bubbleAnimX.value + bubbleSizePx / 2 < screenWidthPx / 2) leftTarget else rightTarget
                                        bubbleAnimX.animateTo(targetX, spring(dampingRatio = 0.72f, stiffness = Spring.StiffnessMediumLow))
                                    }
                                }
                                isBubbleDragging = false
                            }
                        )
                    }
                }
            }
        }
    }
}

/**
 * Minimised: a 56dp accent-container disc with the mic, ringed in the accent
 * while Dana listens or works (a still ring: nothing loops). Drag to move,
 * snap to an edge, drop on the target to dismiss; a tap opens the sheet.
 */
@Composable
private fun AssistantBubble(
    bubbleX: Float,
    bubbleY: Float,
    live: Boolean,
    isOverDismiss: Boolean = false,
    onTap: () -> Unit,
    onDragStart: () -> Unit,
    onDrag: (Float, Float) -> Unit,
    onDragEnd: () -> Unit
) {
    val bubbleScale by animateFloatAsState(
        targetValue = if (isOverDismiss) 0.85f else 1.0f,
        animationSpec = spring(dampingRatio = 0.7f, stiffness = Spring.StiffnessMediumLow),
        label = "bubble_scale"
    )
    Box(
        modifier = Modifier
            .offset { IntOffset(bubbleX.roundToInt(), bubbleY.roundToInt()) }
            .size(64.dp)
            .graphicsLayer {
                scaleX = bubbleScale
                scaleY = bubbleScale
            }
            .pointerInput(Unit) {
                awaitEachGesture {
                    val down = awaitFirstDown(requireUnconsumed = false)
                    var isDragStarted = false
                    val dragResult = awaitTouchSlopOrCancellation(down.id) { change, over ->
                        change.consume()
                        isDragStarted = true
                        onDragStart()
                        onDrag(over.x, over.y)
                    }
                    if (isDragStarted && dragResult != null) {
                        val pointerId = dragResult.id
                        while (true) {
                            val event = awaitPointerEvent()
                            val change = event.changes.firstOrNull { it.id == pointerId } ?: break
                            if (!change.pressed) {
                                change.consume()
                                break
                            }
                            val changeAmount = change.positionChange()
                            if (changeAmount != Offset.Zero) {
                                change.consume()
                                onDrag(changeAmount.x, changeAmount.y)
                            }
                        }
                        onDragEnd()
                    } else {
                        onTap()
                    }
                }
            },
        contentAlignment = Alignment.Center
    ) {
        Box(
            Modifier
                .size(56.dp)
                .shadow(8.dp, CircleShape, spotColor = Color.Black.copy(alpha = 0.4f))
                .clip(CircleShape)
                .background(MaterialTheme.colorScheme.primaryContainer)
                .then(if (live) Modifier.border(2.dp, MaterialTheme.colorScheme.primary, CircleShape) else Modifier),
            contentAlignment = Alignment.Center
        ) {
            Icon(Icons.Filled.Mic, contentDescription = "Open Dana", tint = MaterialTheme.colorScheme.onPrimaryContainer, modifier = Modifier.size(26.dp))
        }
    }
}
