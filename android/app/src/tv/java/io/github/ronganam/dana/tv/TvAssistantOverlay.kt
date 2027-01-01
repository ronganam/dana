package io.github.ronganam.dana.tv

import androidx.compose.foundation.background
import androidx.compose.foundation.focusable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.layout.widthIn
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.rounded.AutoAwesome
import androidx.compose.material.icons.rounded.CloudOff
import androidx.compose.material.icons.rounded.Mic
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateMapOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import androidx.compose.runtime.snapshotFlow
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.alpha
import androidx.compose.ui.draw.drawBehind
import androidx.compose.ui.focus.FocusRequester
import androidx.compose.ui.focus.focusRequester
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.input.key.Key
import androidx.compose.ui.input.key.KeyEventType
import androidx.compose.ui.input.key.key
import androidx.compose.ui.input.key.onKeyEvent
import androidx.compose.ui.input.key.onPreviewKeyEvent
import androidx.compose.ui.input.key.type
import androidx.compose.ui.platform.LocalLayoutDirection
import androidx.compose.ui.res.stringResource
import io.github.ronganam.dana.R
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.text.style.TextDirection
import androidx.compose.ui.unit.LayoutDirection
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import io.github.ronganam.dana.data.answerui.ActionsBlock
import io.github.ronganam.dana.data.answerui.AnswerButton
import io.github.ronganam.dana.ui.components.answerui.AnswerUi
import io.github.ronganam.dana.ui.components.answerui.AnswerUiStyle
import io.github.ronganam.dana.ui.screens.MarkdownText
import io.github.ronganam.dana.ui.theme.DanaSans
import io.github.ronganam.dana.ui.theme.circuitColors
import io.github.ronganam.dana.ui.viewmodels.MainViewModel
import io.github.ronganam.dana.wake.MicHub
import androidx.compose.material.icons.automirrored.rounded.Send
import androidx.compose.material.icons.rounded.Bolt
import androidx.compose.material.icons.rounded.Delete
import androidx.compose.material.icons.rounded.KeyboardArrowDown
import io.github.ronganam.dana.data.chat.ApprovalReading
import io.github.ronganam.dana.data.models.SelectionRequest
import kotlinx.coroutines.flow.first
import kotlinx.coroutines.launch

// Read from the couch: larger than the phone's 16sp body.
private val UserText = TextStyle(fontFamily = DanaSans, fontSize = 22.sp, lineHeight = 30.sp)
private val ReplyText = TextStyle(fontFamily = DanaSans, fontSize = 21.sp, lineHeight = 30.sp)

/**
 * Dana over whatever is playing, made for the TV: one panel low on the screen
 * with only the exchange in progress (what you said, Dana's answer, a question
 * she asks back), so most of the picture stays visible. No scrim over the
 * picture, only a soft shade behind the panel; nothing animates per frame
 * except the listening ring, which is redrawn (not recomposed) with the mic level.
 *
 * An answer with UI shows it under the reply at the TV's scale (charts
 * read-only), its `ask` buttons as the panel's own buttons after it.
 *
 * Remote: OK talks again, Up / Down scroll a long answer (Down at its end
 * moves to its buttons), Back closes.
 */
@Composable
fun TvAssistantOverlay(vm: MainViewModel, onListen: () -> Unit) {
    val messages by vm.chatController.chatMessages.collectAsState()
    val recording by vm.chatController.isRecording.collectAsState()
    val streaming by vm.chatController.isStreaming.collectAsState()
    val statusText by vm.chatController.chatStatusText.collectAsState()
    val approval by vm.chatController.pendingApproval.collectAsState()
    val selection by vm.chatController.selectionRequest.collectAsState()
    val server by vm.serverStatus.collectAsState()

    // The exchange in progress: the last thing said and everything after it.
    val lastUser = messages.indexOfLast { it.isUser }
    val said = messages.getOrNull(lastUser)?.takeIf { it.message.isNotBlank() }
    val after = if (lastUser >= 0) messages.drop(lastUser + 1) else emptyList()
    val reply = after.lastOrNull { !it.isUser && it.toolCall == null && it.message.isNotBlank() }
    // Its UI without the buttons (drawn as the TV's own); only `ask` ones: the TV has no screens to open.
    val surface = reply?.ui
    val answer = surface?.let { ui -> ui.copy(blocks = ui.blocks.filterNot { it is ActionsBlock }).takeIf { it.blocks.isNotEmpty() } }
    val asks = surface?.blocks.orEmpty().filterIsInstance<ActionsBlock>().flatMap { it.buttons }.filter { it.kind == AnswerButton.ASK }
    val tool = after.mapNotNull { it.toolCall }.lastOrNull { !io.github.ronganam.dana.data.chat.isInternalStep(it.toolName) }
    // The voice turn's own outcome (ChatVoice's status line), in the remote's words.
    val transcribing = !recording && !streaming && statusText == stringResource(R.string.voice_transcribing)
    val heardNothing = !recording && !streaming && statusText == stringResource(R.string.voice_heard_nothing)
    val didntCatch = !recording && !streaming && statusText == stringResource(R.string.voice_didnt_catch)
    val thinking = (streaming && reply == null) || transcribing

    val status = when {
        recording -> "Listening"
        server.isOffline -> "Can't reach Dana"
        transcribing -> "Got it"
        thinking && tool?.isRunning == true -> io.github.ronganam.dana.data.chat.stepWords(tool, io.github.ronganam.dana.data.chat.ToolStep.State.Running)
        streaming -> statusText.ifBlank { "Thinking" }
        approval != null -> "Waiting for you"
        heardNothing -> "Didn't hear anything"
        didntCatch -> "Didn't catch that"
        !streaming && said == null && statusText.isNotBlank() && statusText != stringResource(R.string.voice_listening) -> statusText
        else -> "Dana"
    }

    val scroll = rememberScrollState()
    val scope = rememberCoroutineScope()
    val body = remember { FocusRequester() }
    val prompt = approval != null || selection != null
    LaunchedEffect(prompt) { if (!prompt) runCatching { body.requestFocus() } }
    // Follow a reply while it streams in.
    LaunchedEffect(reply?.message?.length) { scroll.scrollTo(scroll.maxValue) }

    Box(Modifier.fillMaxSize()) {
        // A soft shade at the bottom so the panel reads over a bright picture.
        Box(Modifier.align(Alignment.BottomCenter).fillMaxWidth().height(260.dp)
            .background(Brush.verticalGradient(listOf(Color.Transparent, Color.Black.copy(alpha = 0.6f)))))

        Column(
            Modifier.align(Alignment.BottomCenter).padding(bottom = TvSafe.y).widthIn(max = 760.dp).fillMaxWidth(0.8f)
                .background(MaterialTheme.colorScheme.surfaceContainer, RoundedCornerShape(28.dp))
                .padding(horizontal = 28.dp, vertical = 20.dp)
                .onKeyEvent { ev ->
                    // OK anywhere the panel doesn't use it: talk again.
                    if (ev.type == KeyEventType.KeyUp && (ev.key == Key.DirectionCenter || ev.key == Key.Enter) && !prompt) {
                        onListen(); true
                    } else false
                },
            verticalArrangement = Arrangement.spacedBy(10.dp)
        ) {
            Row(verticalAlignment = Alignment.CenterVertically) {
                StatusOrb(recording = recording, thinking = thinking || streaming, offline = server.isOffline)
                Spacer(Modifier.width(14.dp))
                Text(status, style = TvType.name, color = MaterialTheme.colorScheme.onSurface, maxLines = 1,
                    overflow = TextOverflow.Ellipsis, modifier = Modifier.weight(1f))
                Text(if (prompt) "Back to close" else "OK to talk · Back to close", style = TvType.small,
                    color = MaterialTheme.colorScheme.outline)
            }

            Column(
                Modifier.fillMaxWidth().heightIn(max = if (answer != null) 300.dp else 200.dp)
                    .focusRequester(body).focusable()
                    .onPreviewKeyEvent { ev ->
                        if (ev.type != KeyEventType.KeyDown) return@onPreviewKeyEvent false
                        when (ev.key) {
                            // At the end of the answer Down moves on to its buttons.
                            Key.DirectionDown -> if (scroll.value >= scroll.maxValue && asks.isNotEmpty()) false
                                else { scope.launch { scroll.animateScrollTo(scroll.value + 160) }; true }
                            Key.DirectionUp -> { scope.launch { scroll.animateScrollTo(scroll.value - 160) }; true }
                            else -> false
                        }
                    }
                    .verticalScroll(scroll),
                verticalArrangement = Arrangement.spacedBy(10.dp)
            ) {
                when {
                    // The words said: their own direction (a Hebrew line on the right), the overlay stays left to right.
                    said != null -> Text(
                        io.github.ronganam.dana.ui.components.isolate(said.message), style = UserText.copy(textDirection = TextDirection.Content),
                        color = MaterialTheme.colorScheme.onSurfaceVariant,
                        modifier = Modifier.fillMaxWidth().then(if (said.ignored) Modifier.alpha(io.github.ronganam.dana.ui.screens.chat.IGNORED_ALPHA) else Modifier)
                    )
                    recording -> Text("Say something, like “turn off the living room lights”.", style = UserText,
                        color = MaterialTheme.colorScheme.onSurfaceVariant)
                    heardNothing || didntCatch -> Text("Press OK and speak, or say “Hey Dana” again.", style = UserText,
                        color = MaterialTheme.colorScheme.onSurfaceVariant)
                }
                // Heard, but it didn't sound meant for Dana (the TV itself, a conversation): nothing ran.
                if (said != null && said.ignored) io.github.ronganam.dana.ui.screens.chat.IgnoredNote(onRunAnyway = { vm.chatController.runAnyway(said) })
                if (reply != null) Directional(reply.message) {
                    MarkdownText(reply.message, color = MaterialTheme.colorScheme.onSurface, style = ReplyText)
                }
                // The answer's UI under it, read-only at the TV's scale (its buttons follow, focusable).
                answer?.let { AnswerUi(it, Modifier.padding(top = 6.dp), style = answerStyle()) }
            }
            if (asks.isNotEmpty() && !prompt && !streaming) ChipRow {
                asks.forEach { b ->
                    TvButton(b.label, primary = b.style == AnswerButton.FILLED) { surface?.let { vm.chatController.tapAnswer(it, b) } }
                }
            }

            approval?.let { a ->
                ApprovalRow(
                    io.github.ronganam.dana.data.chat.approvalView(a.toolName, a.toolArgs, a.card, a.reason),
                    onApprove = { read -> vm.chatController.approveAction(read, a.toolCallId) },
                    onDeny = { vm.chatController.denyAction(a.toolCallId) }
                )
            }
            selection?.let { sel ->
                SelectionRows(sel,
                    onPick = { picked -> vm.chatController.sendSelection(picked) },
                    onPickOwn = { vm.chatController.sendOwnSelection(listOf(it)) },
                    onCancel = { vm.chatController.cancelSelection() })
            }
        }
    }
}

/** An answer's UI at the TV's scale ([TvType]), its groups a step above the panel. */
@Composable
private fun answerStyle() = AnswerUiStyle(
    title = TvType.heading,
    body = TvType.body,
    supporting = TvType.small,
    axis = TvType.small,
    chartHeight = 150.dp,
    rowHeight = 52.dp,
    group = MaterialTheme.colorScheme.surfaceContainerHigh
)

/**
 * The reply block only (its list bullets follow it): right to left when its
 * first strong character is, as on the phone. An English reply quoting a
 * Hebrew name stays left to right; the overlay's chrome never mirrors.
 */
@Composable
private fun Directional(text: String, content: @Composable () -> Unit) {
    val rtl = remember(text) { io.github.ronganam.dana.ui.components.isRtlText(text) }
    CompositionLocalProvider(LocalLayoutDirection provides if (rtl) LayoutDirection.Rtl else LayoutDirection.Ltr) { content() }
}

/** Mic while listening (its ring follows the voice), a spinner while working. */
@Composable
private fun StatusOrb(recording: Boolean, thinking: Boolean, offline: Boolean) {
    val cs = MaterialTheme.colorScheme
    Box(Modifier.size(40.dp), contentAlignment = Alignment.Center) {
        when {
            offline -> Icon(Icons.Rounded.CloudOff, null, Modifier.size(24.dp), tint = cs.error)
            recording -> {
                val level = MicHub.level.collectAsState()
                Box(
                    Modifier.size(40.dp).drawBehind {
                        // Read in the draw: the ring redraws with the voice, nothing recomposes.
                        // How far above the room it is (the TV's mic is very quiet in absolute terms).
                        val l = level.value
                        val db = 20 * kotlin.math.log10(l.rms.coerceAtLeast(1.0) / l.noiseFloor.coerceAtLeast(1.0))
                        val v = (db / 24.0).toFloat().coerceIn(0f, 1f)
                        drawCircle(cs.primary.copy(alpha = 0.28f), radius = size.minDimension / 2 * (0.72f + 0.28f * v))
                    }.padding(6.dp).background(cs.primary, CircleShape),
                    contentAlignment = Alignment.Center
                ) { Icon(Icons.Rounded.Mic, "Listening", Modifier.size(18.dp), tint = cs.onPrimary) }
            }
            thinking -> CircularProgressIndicator(Modifier.size(26.dp), strokeWidth = 2.5.dp)
            else -> Icon(Icons.Rounded.AutoAwesome, null, Modifier.size(24.dp), tint = cs.primary)
        }
    }
}

/**
 * A tool that asks first: the approval card of every surface (`docs/design.md`,
 * "Approval card"), in the phone's words ([io.github.ronganam.dana.data.chat.approvalView]).
 * Warm surface, an icon square, the question naming the target, one line why it
 * asks, the exact words on a raised warm surface, label · value facts, then the
 * outcome verb (filled) and the no.
 *
 * Yes only for what could be read ([TvApprovalReading]): when the closed card leaves
 * text out, focus starts on "Read all before answering" and the yes is dimmed and
 * takes no focus. OK on it opens the card's text as a region the D-pad scrolls (focus
 * on it; Up / Down scroll, Down at its end moves on to the buttons); the yes comes
 * once its end was on screen. A card drawn whole puts focus on the yes as before.
 * The yes hands [onApprove] the proof the card was read ([ApprovalReading.Read]). The no always works.
 */
@Composable
internal fun ApprovalRow(view: io.github.ronganam.dana.data.chat.ApprovalView, onApprove: (ApprovalReading.Read) -> Unit, onDeny: () -> Unit) {
    val c = circuitColors
    val content = TvType.body.copy(textDirection = TextDirection.Content)
    var opened by remember(view) { mutableStateOf(false) }
    var seenEnd by remember(view) { mutableStateOf(false) }
    // What the closed card's layout cut, per text: -1 the body, 2i fact i's label, 2i + 1 its value.
    val cuts = remember(view) { mutableStateMapOf<Int, Boolean>() }
    val drawn = ApprovalReading.Drawn(bodyCut = cuts[-1] == true, factCut = cuts.any { (k, v) -> k >= 0 && v })
    val measured = cuts.size >= TvApprovalReading.textsDrawn(view)
    val hides = TvApprovalReading.hidesText(view, drawn)
    // The proof the card was read, which the yes hands on (null: the yes is off).
    val read = TvApprovalReading.read(view, drawn, measured, opened, seenEnd)
    val yesEnabled = read != null
    val focusOn = TvApprovalReading.focus(view, drawn, measured, opened)

    val yes = remember { FocusRequester() }
    val readAll = remember { FocusRequester() }
    val text = remember { FocusRequester() }
    LaunchedEffect(view, focusOn) {
        runCatching {
            when (focusOn) {
                TvApprovalReading.Focus.Yes -> yes.requestFocus()
                TvApprovalReading.Focus.ReadAll -> readAll.requestFocus()
                TvApprovalReading.Focus.Text -> text.requestFocus()
                TvApprovalReading.Focus.None -> Unit
            }
        }
    }
    val scroll = rememberScrollState()
    val scope = rememberCoroutineScope()
    // Opened, the yes waits until the text's end was on screen (maxValue is Int.MAX_VALUE until laid out).
    LaunchedEffect(view, opened) {
        if (opened) {
            snapshotFlow { scroll.maxValue != Int.MAX_VALUE && scroll.value >= scroll.maxValue }.first { it }
            seenEnd = true
        }
    }

    Column(
        Modifier.fillMaxWidth().background(c.warmSurface, RoundedCornerShape(20.dp)).padding(18.dp),
        verticalArrangement = Arrangement.spacedBy(10.dp)
    ) {
        Row(verticalAlignment = Alignment.CenterVertically) {
            Box(Modifier.size(40.dp).background(c.warm, RoundedCornerShape(12.dp)), contentAlignment = Alignment.Center) {
                Icon(
                    when (view.kind) {
                        io.github.ronganam.dana.data.chat.ApprovalKind.Send -> Icons.AutoMirrored.Rounded.Send
                        io.github.ronganam.dana.data.chat.ApprovalKind.Delete -> Icons.Rounded.Delete
                        io.github.ronganam.dana.data.chat.ApprovalKind.Other -> Icons.Rounded.Bolt
                    }, null, Modifier.size(22.dp), tint = c.onWarm
                )
            }
            Spacer(Modifier.width(14.dp))
            Column(Modifier.weight(1f)) {
                Text(view.title, style = TvType.name.copy(fontSize = 20.sp, textDirection = TextDirection.Content), color = c.ink)
                Text(view.note, style = TvType.small, color = c.inkSoft)
            }
        }
        if (view.body != null || view.details.isNotEmpty()) Column(
            Modifier.fillMaxWidth()
                .then(
                    if (opened) Modifier.heightIn(max = 220.dp)
                        .focusRequester(text).focusable()
                        .onPreviewKeyEvent { ev ->
                            if (ev.type != KeyEventType.KeyDown) return@onPreviewKeyEvent false
                            when (ev.key) {
                                // At its end Down moves on to the buttons.
                                Key.DirectionDown -> if (scroll.value >= scroll.maxValue) false
                                    else { scope.launch { scroll.animateScrollTo(scroll.value + 120) }; true }
                                Key.DirectionUp -> { scope.launch { scroll.animateScrollTo(scroll.value - 120) }; true }
                                else -> false
                            }
                        }
                        .verticalScroll(scroll)
                    else Modifier
                ),
            verticalArrangement = Arrangement.spacedBy(10.dp)
        ) {
            view.body?.let { body ->
                Text(body, style = content, color = c.ink,
                    maxLines = if (opened) Int.MAX_VALUE else TvApprovalReading.BODY_LINES, overflow = TextOverflow.Ellipsis,
                    onTextLayout = { if (!opened) cuts[-1] = it.hasVisualOverflow },
                    modifier = Modifier.fillMaxWidth().background(c.warmSurfaceHigh, RoundedCornerShape(12.dp)).padding(horizontal = 16.dp, vertical = 12.dp))
            }
            val facts = if (opened) view.details else view.details.take(TvApprovalReading.FACTS)
            facts.forEachIndexed { i, (label, value) ->
                Row {
                    Text(label, style = TvType.small, color = c.inkSoft, modifier = Modifier.width(120.dp),
                        maxLines = if (opened) Int.MAX_VALUE else 1, overflow = TextOverflow.Ellipsis,
                        onTextLayout = { if (!opened) cuts[2 * i] = it.hasVisualOverflow })
                    Text(value, style = TvType.small.copy(textDirection = TextDirection.Content), color = c.ink,
                        maxLines = if (opened) Int.MAX_VALUE else TvApprovalReading.FACT_LINES, overflow = TextOverflow.Ellipsis,
                        onTextLayout = { if (!opened) cuts[2 * i + 1] = it.hasVisualOverflow })
                }
            }
        }
        if (!opened && hides) TvButton("Read all before answering", icon = Icons.Rounded.KeyboardArrowDown, focusRequester = readAll) { opened = true }
        else if (opened && !seenEnd) Text("Scroll to the end to answer", style = TvType.small, color = c.inkSoft)
        ChipRow {
            TvButton(view.yes, primary = true, focusRequester = yes, enabled = yesEnabled) { read?.let(onApprove) }
            TvButton(view.no) { onDeny() }
        }
    }
}

/**
 * Dana asks to choose: the options as rows (the first has focus), then Cancel. A pick carries the
 * card's proof ([ApprovalReading.Picked]) when the rows drew every option, each label whole; a
 * connected app's pick ([SelectionRequest.asker]) with more options than the panel holds
 * ([TV_OPTIONS]) is not picked here ("Open Dana on your phone to pick"; Cancel still works).
 */
@Composable
private fun SelectionRows(request: SelectionRequest, onPick: (ApprovalReading.Picked) -> Unit, onPickOwn: (Int) -> Unit, onCancel: () -> Unit) {
    val first = remember { FocusRequester() }
    val options = request.options.map { it.label }
    LaunchedEffect(options) { runCatching { first.requestFocus() } }
    val drawn = minOf(options.size, TV_OPTIONS)
    val offered = !request.byApp || drawn == options.size
    Column(verticalArrangement = Arrangement.spacedBy(6.dp)) {
        if (request.byApp) Text("${request.asker} asks", style = TvType.small, color = MaterialTheme.colorScheme.outline)
        if (request.prompt.isNotBlank()) Text(request.prompt, style = TvType.body, color = MaterialTheme.colorScheme.onSurface)
        if (offered) {
            options.take(drawn).forEachIndexed { i, label ->
                TvRow(label, focusRequester = if (i == 0) first else null, titleLines = Int.MAX_VALUE) {
                    // Every option drawn whole: the proof. Dana's own pick with more options than the panel holds goes without
                    // one (it needs none); an app's is not offered then (above).
                    val picked = ApprovalReading.Picked.of(request, listOf(i), drawn = drawn)
                    if (picked != null) onPick(picked) else onPickOwn(i)
                }
            }
            if (request.multiple) Text("Pick one here; say more to choose several.", style = TvType.small, color = MaterialTheme.colorScheme.outline)
        } else {
            Text("Open Dana on your phone to pick: it has more options than fit here.", style = TvType.small, color = MaterialTheme.colorScheme.outline)
        }
        TvButton("Cancel", onClick = onCancel, focusRequester = if (offered) null else first)
    }
}

/** The most options the TV's panel draws as rows. */
private const val TV_OPTIONS = 6
