package io.github.ronganam.dana.ui.shell

import io.github.ronganam.dana.ui.screens.chat.talkPress
import io.github.ronganam.dana.ui.screens.chat.rememberTalkPress
import io.github.ronganam.dana.ui.screens.chat.listeningWords
import io.github.ronganam.dana.ui.screens.chat.heldScale
import io.github.ronganam.dana.ui.screens.chat.ListeningLevel
import io.github.ronganam.dana.ui.screens.chat.TalkPress
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.semantics.role
import androidx.compose.ui.semantics.disabled
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.graphics.graphicsLayer
import androidx.compose.ui.draw.alpha
import android.Manifest
import android.content.pm.PackageManager
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.PickVisualMediaRequest
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.Close
import androidx.compose.material.icons.filled.Mic
import androidx.compose.material.icons.filled.Stop
import androidx.compose.material3.Text
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.text.style.TextDirection
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.remember
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.focus.FocusRequester
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.input.TextFieldValue
import androidx.compose.ui.unit.dp
import androidx.core.content.ContextCompat
import io.github.ronganam.dana.ui.screens.chat.AskField
import io.github.ronganam.dana.ui.screens.chat.ContextPill
import io.github.ronganam.dana.ui.theme.circuitColors
import io.github.ronganam.dana.ui.viewmodels.MainViewModel
import io.github.ronganam.dana.ui.viewmodels.ScreenContext
import coil.compose.AsyncImage

/**
 * The conversation's ask bar (it comes with the open thread, under the
 * conversation pane unfolded): what goes with the next message as a small
 * pill ("On screen · Take the car to the garage ✕"), a picked photo, then
 * the one [AskField]: + (Take a photo / Choose a photo) inside at the start,
 * the text, the mic at the end that turns into Send with text (a tap listens
 * until you stop or Dana hears the end; a hold listens until you let go) and
 * stops Dana while she answers.
 */
@Composable
fun AskBar(viewModel: MainViewModel, modifier: Modifier = Modifier) {
    val shell = viewModel.shellController
    val layout = LocalShellLayout.current
    val sheet = layout != ShellLayout.FULL
    val screen by shell.screen.collectAsState()
    val isRecording by viewModel.chatController.isRecording.collectAsState()
    val heard by viewModel.chatController.heard.collectAsState()
    val voiceLevel by viewModel.chatController.voiceLevel.collectAsState()
    val isStreaming by viewModel.chatController.isStreaming.collectAsState()
    val isCallActive by viewModel.callController.isCallActive.collectAsState()
    val pendingImage by viewModel.chatController.pendingImageUri.collectAsState()
    val serverStatus by viewModel.serverStatus.collectAsState()
    val draft = shell.askDraft
    val c = circuitColors
    // The docked field asked for the keyboard: the cursor goes here once the bar is on screen.
    val focus = remember { FocusRequester() }
    val askFocus = shell.askFocus
    val keyboard = androidx.compose.ui.platform.LocalSoftwareKeyboardController.current
    LaunchedEffect(askFocus) {
        if (askFocus > 0) {
            // The sheet may still be arriving: try for a moment until the field is attached.
            for (i in 0 until 10) {
                kotlinx.coroutines.delay(100)
                if (runCatching { focus.requestFocus() }.isSuccess) {
                    keyboard?.show()
                    break
                }
            }
            // Taken: opening the conversation again later (its mic) must not bring the keyboard.
            shell.askFocus = 0
        }
    }

    val mic = rememberVoiceToggle(viewModel)
    val imagePicker = rememberLauncherForActivityResult(ActivityResultContracts.PickVisualMedia()) { uri ->
        if (uri != null) viewModel.chatController.setPendingImage(uri)
    }
    val takePhoto = io.github.ronganam.dana.ui.components.rememberTakePhoto { viewModel.chatController.setPendingImage(it) }

    fun send() {
        val text = draft.text.trim()
        if (text.isEmpty() && pendingImage == null) return
        // Open first: on the cover that pins what is open, so the message carries it.
        if (sheet) shell.openThread()
        // Keep the text when the server is unreachable so it can be sent again.
        if (viewModel.chatController.sendChatMessage(text)) shell.askDraft = TextFieldValue("")
    }

    Column(modifier.fillMaxWidth().padding(start = 12.dp, end = 12.dp, top = 4.dp, bottom = 12.dp)) {
        screen?.let { ref ->
            ContextPill(
                label = "On screen",
                title = ref.title.ifBlank { ScreenContext.kindLabel(ref.kind) },
                onDrop = { shell.dropScreen() },
                modifier = Modifier.padding(start = 4.dp, bottom = 8.dp)
            )
        }
        pendingImage?.let { uri ->
            Row(Modifier.padding(start = 4.dp, bottom = 8.dp), verticalAlignment = Alignment.CenterVertically) {
                AsyncImage(
                    model = uri,
                    contentDescription = "Image to send",
                    contentScale = ContentScale.Crop,
                    modifier = Modifier.size(56.dp).clip(RoundedCornerShape(12.dp))
                )
                IconButton(onClick = { viewModel.chatController.clearPendingImage() }) {
                    Icon(Icons.Filled.Close, contentDescription = "Remove the image", tint = c.inkSoft)
                }
            }
        }
        AskField(
            value = draft,
            onValueChange = { shell.askDraft = it },
            listening = isRecording || isCallActive,
            heard = heard,
            level = if (isRecording) voiceLevel else null,
            warming = isRecording && voiceLevel == null,
            streaming = isStreaming,
            canSend = draft.text.isNotBlank() || pendingImage != null,
            offline = serverStatus.isOffline,
            onSend = { send() },
            onMic = mic,
            onHold = viewModel.chatController::holdVoice,
            onStop = { viewModel.chatController.stopAssistant() },
            focusRequester = focus,
            attach = {
                io.github.ronganam.dana.ui.components.PhotoButton(
                    onTakePhoto = takePhoto,
                    onChoosePhoto = { imagePicker.launch(PickVisualMediaRequest(ActivityResultContracts.PickVisualMedia.ImageOnly)) },
                    tint = c.inkSoft
                )
            }
        )
    }
}

/**
 * Push-to-talk, the ask bar's and the docked field's: ends a call or a recording
 * that is on, else asks for the microphone if needed and starts listening,
 * opening the thread sheet where the thread is a sheet ([opens] false: the caller does, once the
 * finger is lifted, as the button it holds goes with the place it is in).
 */
@Composable
internal fun rememberVoiceToggle(viewModel: MainViewModel, opensThread: Boolean = false, opens: Boolean = true): () -> Unit {
    val shell = viewModel.shellController
    val sheet = opensThread || LocalShellLayout.current != ShellLayout.FULL
    val context = LocalContext.current
    val isRecording by viewModel.chatController.isRecording.collectAsState()
    val isCallActive by viewModel.callController.isCallActive.collectAsState()
    val micPermission = rememberLauncherForActivityResult(ActivityResultContracts.RequestPermission()) { granted ->
        if (granted) {
            viewModel.chatController.startVoiceRecording()
            if (sheet) shell.openThread()
        }
    }
    return {
        when {
            isCallActive -> viewModel.callController.endCall()
            isRecording -> viewModel.chatController.stopVoiceRecording()
            ContextCompat.checkSelfPermission(context, Manifest.permission.RECORD_AUDIO) != PackageManager.PERMISSION_GRANTED ->
                micPermission.launch(Manifest.permission.RECORD_AUDIO)
            else -> {
                viewModel.chatController.startVoiceRecording()
                if (sheet && opens) shell.openThread()
            }
        }
    }
}

/**
 * The docked field (docs/design.md, "Docked field"): "Ask Dana" and a
 * microphone at the foot of every place, the way in to the conversation. A
 * tap opens it with the keyboard, the microphone opens it listening (held,
 * once it is let go: until then the words show here). It has
 * the ask bar's shape and spot, so the bar that takes its place doesn't move.
 * Words left unsent in the ask bar show here. It steps aside for a keyboard
 * (the place's own field is being typed in) and for a page with its own
 * field to Dana ([io.github.ronganam.dana.ui.viewmodels.ShellController.askHidden]).
 */
@Composable
fun AskDock(viewModel: MainViewModel, modifier: Modifier = Modifier) {
    val shell = viewModel.shellController
    val imeVisible = WindowInsets.ime.getBottom(androidx.compose.ui.platform.LocalDensity.current) > 0
    if (!shell.askHidden && !imeVisible) {
        val isRecording by viewModel.chatController.isRecording.collectAsState()
        val heard by viewModel.chatController.heard.collectAsState()
        val isCallActive by viewModel.callController.isCallActive.collectAsState()
        val level by viewModel.chatController.voiceLevel.collectAsState()
        val isStreaming by viewModel.chatController.isStreaming.collectAsState()
        val press = rememberTalkPress(
            TalkPress.Now(
                isRecording || isCallActive, resting = isStreaming, toggle = rememberVoiceToggle(viewModel, opensThread = true, opens = false),
                hold = viewModel.chatController::holdVoice,
                lifted = { if (viewModel.chatController.isRecording.value) shell.openThread() }
            ),
            hearing = level != null
        )
        AskDockField(
            draft = shell.askDraft.text,
            listening = isRecording || isCallActive,
            heard = heard,
            onType = { shell.openThread(); shell.askFocus++ },
            press = press,
            level = level,
            warming = isRecording && level == null,
            resting = isStreaming,
            modifier = modifier
        )
    }
}

/** What [AskDock] draws. */
@Composable
internal fun AskDockField(draft: String, listening: Boolean, heard: String, onType: () -> Unit, press: TalkPress, level: Float?, warming: Boolean, resting: Boolean, modifier: Modifier = Modifier) {
    val c = circuitColors
    val shape = RoundedCornerShape(28.dp)
    Row(
        modifier.fillMaxWidth().padding(start = 12.dp, end = 12.dp, top = 4.dp, bottom = 12.dp)
            .heightIn(min = 56.dp).clip(shape).background(MaterialTheme.colorScheme.surfaceContainerHigh)
            .clickable(role = Role.Button, onClickLabel = "Type to Dana", onClick = onType)
            .padding(start = 10.dp, end = 4.dp),
        verticalAlignment = Alignment.CenterVertically
    ) {
        Box(Modifier.size(36.dp).clip(androidx.compose.foundation.shape.CircleShape).background(c.accentFilled), contentAlignment = Alignment.Center) {
            io.github.ronganam.dana.ui.components.DanaFigure(c.onAccentFilled, c.accentFilled, size = 22.dp)
        }
        Spacer(Modifier.width(12.dp))
        if (listening) {
            ListeningLevel(level = level, dim = warming)
            Spacer(Modifier.width(10.dp))
        }
        val text = if (listening) heard.ifBlank { listeningWords(warming, press.holding) } else draft.trim().ifEmpty { "Ask Dana" }
        Text(
            text,
            style = MaterialTheme.typography.bodyLarge.copy(textDirection = TextDirection.Content),
            color = when { listening && heard.isBlank() -> c.accent; listening || draft.isNotBlank() -> c.ink; else -> c.inkSoft },
            // The newest words stay in view as the sentence grows.
            maxLines = 1, overflow = if (listening && heard.isNotBlank()) TextOverflow.StartEllipsis else TextOverflow.Ellipsis, modifier = Modifier.weight(1f)
        )
        val label = if (listening && press.pressed) "Release to send" else if (listening) "Stop listening" else "Talk to Dana (hold to talk)"
        val grown by heldScale(press, level.takeIf { listening })
        Box(
            Modifier.size(48.dp).semantics { role = Role.Button; contentDescription = label; if (resting && !listening) disabled() }.talkPress(press),
            contentAlignment = Alignment.Center
        ) {
            Box(
                Modifier.size(40.dp).graphicsLayer { scaleX = grown; scaleY = grown }.clip(androidx.compose.foundation.shape.CircleShape)
                    .then(if (listening) Modifier.background(c.accentFilled) else Modifier).alpha(if (resting && !listening) 0.38f else 1f),
                contentAlignment = Alignment.Center
            ) {
                Icon(if (listening && !press.pressed) Icons.Filled.Stop else Icons.Filled.Mic, contentDescription = null, tint = if (listening) c.onAccentFilled else c.accent)
            }
        }
    }
}
