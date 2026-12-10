package io.github.ronganam.dana.ui.shell

import io.github.ronganam.dana.ui.components.pulseRing
import android.Manifest
import android.content.pm.PackageManager
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.PickVisualMediaRequest
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.Close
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
import io.github.ronganam.dana.ui.components.circuit.AskDanaButton
import io.github.ronganam.dana.ui.components.circuit.ConversationButton
import io.github.ronganam.dana.ui.screens.chat.AskField
import io.github.ronganam.dana.ui.screens.chat.ContextPill
import io.github.ronganam.dana.ui.screens.chat.HOLD_TO_TALK_MS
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
    // Now's ask field asked for the keyboard: the cursor goes here once the bar is on screen.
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

/** How long a press must last to count as a hold (let go = stop listening). */
internal const val HOLD_MS = HOLD_TO_TALK_MS

/**
 * Push-to-talk, the ask bar's and the header's: ends a call or a recording
 * that is on, else asks for the microphone if needed and starts listening,
 * opening the thread sheet where the thread is a sheet.
 */
@Composable
internal fun rememberVoiceToggle(viewModel: MainViewModel, opensThread: Boolean = false): () -> Unit {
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
                if (sheet) shell.openThread()
            }
        }
    }
}

/**
 * Ask Dana from a place's header (the top-right slot on the cover, the top
 * of the rail unfolded): starts listening like the ask bar's mic, and stops
 * it while listening.
 */
@Composable
fun HeaderAsk(viewModel: MainViewModel, modifier: Modifier = Modifier, conversation: Boolean = false, vertical: Boolean = false) {
    // Unfolded, the rail has Ask Dana and the conversation; a place's header doesn't repeat them.
    if (LocalRailShown.current) return
    val toggle = rememberVoiceToggle(viewModel)
    val isRecording by viewModel.chatController.isRecording.collectAsState()
    val isCallActive by viewModel.callController.isCallActive.collectAsState()
    val listening = isRecording || isCallActive
    val ask = @Composable {
        AskDanaButton(
            onClick = toggle,
            modifier = Modifier.pulseRing(listening, MaterialTheme.colorScheme.primary),
            label = if (listening) "Stop listening" else "Ask Dana"
        )
    }
    // No place docks the ask bar, so the thread opens from here too (the rail: under the mic).
    if (vertical) Column(modifier, horizontalAlignment = Alignment.CenterHorizontally, verticalArrangement = Arrangement.spacedBy(8.dp)) {
        ask()
        if (conversation) ConversationButton(onClick = { viewModel.shellController.openThread() })
    } else Row(modifier, horizontalArrangement = Arrangement.spacedBy(8.dp), verticalAlignment = Alignment.CenterVertically) {
        if (conversation) ConversationButton(onClick = { viewModel.shellController.openThread() })
        ask()
    }
}

/** True inside the unfolded shell, where the rail carries Ask Dana and the conversation toggle. */
val LocalRailShown = androidx.compose.runtime.compositionLocalOf { false }
