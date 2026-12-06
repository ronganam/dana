package io.github.ronganam.dana.ui.components.assistant

import android.content.Context
import android.widget.Toast
import androidx.compose.animation.core.RepeatMode
import androidx.compose.animation.core.animateFloat
import androidx.compose.animation.core.infiniteRepeatable
import androidx.compose.animation.core.rememberInfiniteTransition
import androidx.compose.animation.core.tween
import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.gestures.detectTapGestures
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.IntrinsicSize
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxHeight
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.layout.widthIn
import androidx.compose.foundation.layout.IntrinsicSize.Min
import androidx.compose.foundation.lazy.LazyRow
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.filled.Send
import androidx.compose.material.icons.filled.Close
import androidx.compose.material.icons.filled.MoreVert
import androidx.compose.material.icons.outlined.Image
import androidx.compose.material3.DropdownMenu
import androidx.compose.material3.DropdownMenuItem
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.material3.TextField
import androidx.compose.material3.TextFieldDefaults
import androidx.compose.runtime.Composable
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import io.github.ronganam.dana.ui.components.MenuEntry
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.graphicsLayer
import androidx.compose.ui.input.pointer.pointerInput
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.platform.LocalLayoutDirection
import androidx.compose.ui.text.font.FontStyle
import androidx.compose.ui.unit.LayoutDirection
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import io.github.ronganam.dana.data.models.ChatMessage
import io.github.ronganam.dana.ui.components.MetaLabel
import io.github.ronganam.dana.ui.components.serverImageRequest
import io.github.ronganam.dana.ui.screens.MarkdownText
import io.github.ronganam.dana.ui.screens.TypingIndicator
import io.github.ronganam.dana.ui.components.ReasoningBlock
import io.github.ronganam.dana.ui.components.ThinkingCaption
import io.github.ronganam.dana.ui.theme.DanaSerif
import coil.compose.AsyncImage
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale
import io.github.ronganam.dana.R

/** Header: live state on the left; ⋯ (the sheet's other actions) and ✕ Close on the right. */
@Composable
internal fun AssistantHeader(
    stateLabel: String,
    live: Boolean,
    /** Empty in the shared thread (no session to name). */
    sessionId: String,
    /** Null in the shared thread: there is one conversation, nothing to start. */
    onNewSession: (() -> Unit)?,
    onMinimize: () -> Unit,
    onMoveToApp: (() -> Unit)?,
    onDismiss: () -> Unit,
    onCopySession: () -> Unit,
    modifier: Modifier = Modifier,
    /** "New topic" in the shared thread (Dana forgets it so far); null while Dana remembers nothing. */
    onNewTopic: (() -> Unit)? = null,
    newTopicEnabled: Boolean = true
) {
    Row(
        modifier = modifier
            .fillMaxWidth()
            .padding(start = 20.dp, end = 8.dp),
        verticalAlignment = Alignment.CenterVertically
    ) {
        Column(modifier = Modifier.weight(1f)) {
            Row(verticalAlignment = Alignment.CenterVertically) {
                // Pulse through the layer's alpha: a redraw per frame, no recomposition.
                val pulse = if (live) {
                    rememberInfiniteTransition(label = "dot").animateFloat(
                        initialValue = 0.35f,
                        targetValue = 1f,
                        animationSpec = infiniteRepeatable(tween(700), RepeatMode.Reverse),
                        label = "dot_a"
                    )
                } else null
                Box(
                    modifier = Modifier
                        .size(7.dp)
                        .graphicsLayer { alpha = pulse?.value ?: 1f }
                        .clip(CircleShape)
                        .background(
                            if (live) MaterialTheme.colorScheme.primary
                            else MaterialTheme.colorScheme.onSurfaceVariant.copy(alpha = 0.5f)
                        )
                )
                Spacer(Modifier.width(8.dp))
                MetaLabel(stateLabel, color = if (live) MaterialTheme.colorScheme.primary else MaterialTheme.colorScheme.onSurfaceVariant)
            }
            if (sessionId.isNotEmpty()) {
                MetaLabel(
                    "#${sessionId.take(8)}",
                    color = MaterialTheme.colorScheme.onSurfaceVariant.copy(alpha = 0.6f),
                    modifier = Modifier
                        .padding(start = 15.dp)
                        .clickable { onCopySession() }
                )
            }
        }
        // One close and one more: the rest (new topic, open in Dana, minimise) in the ⋯ menu.
        val entries = buildList {
            if (onNewTopic != null && newTopicEnabled) add(MenuEntry("New topic", onNewTopic))
            if (onNewSession != null) add(MenuEntry("New conversation", onNewSession))
            if (onMoveToApp != null) add(MenuEntry("Open in Dana", onMoveToApp))
            add(MenuEntry("Minimise to a bubble", onMinimize))
        }
        HeaderMenu(entries)
        HeaderIcon(Icons.Default.Close, "Close", onDismiss)
    }
}

/** The sheet header's ⋯ (48dp, "More actions"): its other actions in a menu. */
@Composable
private fun HeaderMenu(entries: List<MenuEntry>) {
    var open by remember { mutableStateOf(false) }
    Box {
        HeaderIcon(Icons.Default.MoreVert, "More actions", { open = true })
        DropdownMenu(
            expanded = open,
            onDismissRequest = { open = false },
            shape = RoundedCornerShape(14.dp),
            containerColor = MaterialTheme.colorScheme.surfaceContainerHigh,
            tonalElevation = 0.dp
        ) {
            entries.forEach { e ->
                DropdownMenuItem(
                    text = { Text(e.label, style = MaterialTheme.typography.bodyLarge, color = MaterialTheme.colorScheme.onSurface) },
                    onClick = { open = false; e.onClick() }
                )
            }
        }
    }
}

@Composable
private fun HeaderIcon(
    icon: androidx.compose.ui.graphics.vector.ImageVector,
    description: String,
    onClick: () -> Unit,
    tint: Color = MaterialTheme.colorScheme.onSurfaceVariant,
    enabled: Boolean = true
) {
    IconButton(onClick = onClick, enabled = enabled, modifier = Modifier.size(48.dp)) {
        Icon(icon, contentDescription = description, tint = tint.copy(alpha = if (enabled) tint.alpha else 0.4f), modifier = Modifier.size(22.dp))
    }
}

/** Shown before the first exchange: the date and one plain line of what to do. */
@Composable
internal fun AssistantStage(isRecording: Boolean, modifier: Modifier = Modifier) {
    val date = remember { SimpleDateFormat("EEEE d MMM", Locale.getDefault()).format(Date()) }
    Column(
        modifier = modifier
            .fillMaxWidth()
            .padding(horizontal = 24.dp, vertical = 16.dp),
        verticalArrangement = Arrangement.spacedBy(6.dp)
    ) {
        MetaLabel(date, color = MaterialTheme.colorScheme.onSurfaceVariant)
        Text(
            text = if (isRecording) "I'm listening." else "Say it, or type it.",
            style = MaterialTheme.typography.displaySmall,
            color = MaterialTheme.colorScheme.onSurface
        )
        Text(
            text = if (isRecording) "Tap the dial when you're done." else "Tap the dial to talk.",
            style = MaterialTheme.typography.bodyMedium,
            color = MaterialTheme.colorScheme.onSurfaceVariant
        )
    }
}

/**
 * One conversation turn, as in the thread: your words in a violet bubble at
 * the end, Dana's reply on a tonal card at the start ([bare]: without its own
 * card, inside the card of the steps that led to it). Tap speaks a reply,
 * long-press copies. RTL-aware per message.
 */
@Composable
internal fun AssistantTurn(
    msg: ChatMessage,
    context: Context,
    copy: (String) -> Unit,
    tapToSpeech: io.github.ronganam.dana.ui.components.TapToSpeech,
    serverUrl: String,
    apiToken: String,
    modifier: Modifier = Modifier,
    bare: Boolean = false
) {
    val isHebrew = remember(msg.message) { msg.message.any { it in '֐'..'׿' } }
    val direction = if (isHebrew) LayoutDirection.Rtl else LayoutDirection.Ltr
    val isUser = msg.isUser
    val c = io.github.ronganam.dana.ui.theme.circuitColors
    val userColor = io.github.ronganam.dana.ui.screens.chat.userBubbleColor()
    val cardColor = MaterialTheme.colorScheme.surfaceContainerLow

    Row(
        modifier.fillMaxWidth().padding(horizontal = if (bare) 0.dp else 16.dp),
        horizontalArrangement = if (isUser) Arrangement.End else Arrangement.Start
    ) {
        CompositionLocalProvider(LocalLayoutDirection provides direction) {
            Column(
                modifier = Modifier
                    .then(
                        when {
                            isUser -> Modifier
                                .widthIn(max = 320.dp)
                                .clip(RoundedCornerShape(topStart = 20.dp, topEnd = 20.dp, bottomStart = 20.dp, bottomEnd = 6.dp))
                                .background(userColor)
                                .padding(horizontal = 16.dp, vertical = 12.dp)
                            bare -> Modifier.fillMaxWidth()
                            else -> Modifier
                                .widthIn(max = io.github.ronganam.dana.ui.screens.chat.CARD_MAX)
                                .fillMaxWidth()
                                .clip(RoundedCornerShape(20.dp))
                                .background(cardColor)
                                .padding(horizontal = 16.dp, vertical = 12.dp)
                        }
                    )
                    .pointerInput(msg.id) {
                        detectTapGestures(
                            onTap = {
                                if (!msg.isThinking && !isUser) tapToSpeech.speak(msg.message)
                            },
                            onLongPress = {
                                if (!msg.isThinking) {
                                    copy(msg.message)
                                    Toast.makeText(context, R.string.toast_copied_to_clipboard, Toast.LENGTH_SHORT).show()
                                }
                            }
                        )
                    },
                verticalArrangement = Arrangement.spacedBy(6.dp)
            ) {
                if (isUser) {
                    if (msg.images.isNotEmpty()) {
                        msg.images.forEach { url ->
                            AsyncImage(
                                model = serverImageRequest(context, url, serverUrl, apiToken),
                                contentDescription = if (msg.screen.isNotEmpty()) "Screen sent with the message" else "Attached image",
                                // A sent screen is a small portrait thumbnail, not a full-width picture.
                                modifier = if (msg.screen.isNotEmpty()) Modifier
                                    .height(120.dp)
                                    .clip(RoundedCornerShape(10.dp))
                                else Modifier
                                    .widthIn(max = 220.dp)
                                    .clip(RoundedCornerShape(10.dp)),
                                contentScale = if (msg.screen.isNotEmpty()) ContentScale.FillHeight else ContentScale.FillWidth
                            )
                        }
                    }
                    if (msg.screen.isNotEmpty()) ScreenCaption(msg)
                    if (msg.message.isNotBlank()) {
                        Text(text = msg.message, style = MaterialTheme.typography.bodyLarge, color = c.ink)
                    }
                } else {
                    if (msg.isThinking) {
                        TypingIndicator()
                        ThinkingCaption(msg.thinkingLabel)
                    } else if (msg.isStreaming && msg.message.isEmpty() && msg.reasoning.isEmpty()) {
                        TypingIndicator()
                    } else {
                        if (msg.reasoning.isNotEmpty()) {
                            ReasoningBlock(text = msg.reasoning, thinking = msg.isStreaming && msg.message.isEmpty())
                        }
                        if (msg.images.isNotEmpty()) {
                            msg.images.forEach { url ->
                                AsyncImage(
                                    model = serverImageRequest(context, url, serverUrl, apiToken),
                                    contentDescription = "Attached image",
                                    modifier = Modifier
                                        .fillMaxWidth()
                                        .clip(RoundedCornerShape(10.dp)),
                                    contentScale = ContentScale.FillWidth
                                )
                            }
                        }
                        if (msg.message.isNotEmpty()) {
                            MarkdownText(text = msg.message, color = c.ink, style = MaterialTheme.typography.bodyLarge)
                        }
                        // A learned phrase ran without the model: said quietly under it.
                        if (msg.shortcut) Text("Learned phrase, no model", style = MaterialTheme.typography.bodySmall, color = c.mute)
                    }
                }
            }
        }
    }
}

/** Under a message sent with the screen: "Screen · Chrome" (and "text only" without a screenshot). */
@Composable
internal fun ScreenCaption(msg: ChatMessage, modifier: Modifier = Modifier) {
    val parts = listOfNotNull("Screen", msg.screen.takeIf { it != "Screen" }, if (msg.images.isEmpty()) "text only" else null)
    MetaLabel(
        io.github.ronganam.dana.ui.screens.common.isolatedParts(parts.joinToString(" · ")),
        color = MaterialTheme.colorScheme.primary,
        modifier = modifier
    )
}

/** One-tap starters. Items with [prefill] drop text into the field for completion; others send right away. */
internal data class QuickAction(val label: String, val send: String? = null, val prefill: String? = null)

internal val DefaultQuickActions = listOf(
    QuickAction("What's on today?", send = "What's on my agenda today?"),
    QuickAction("Remind me…", prefill = "Remind me to "),
    QuickAction("Remember…", prefill = "Remember that "),
    QuickAction("Last call summary", send = "Summarise my last call")
)

@Composable
internal fun QuickActionRow(
    actions: List<QuickAction>,
    onAction: (QuickAction) -> Unit,
    modifier: Modifier = Modifier
) {
    LazyRow(
        modifier = modifier.fillMaxWidth(),
        contentPadding = androidx.compose.foundation.layout.PaddingValues(horizontal = 20.dp),
        horizontalArrangement = Arrangement.spacedBy(8.dp)
    ) {
        items(actions, key = { it.label }) { action ->
            Surface(
                onClick = { onAction(action) },
                shape = RoundedCornerShape(50),
                color = Color.Transparent,
                border = BorderStroke(1.dp, MaterialTheme.colorScheme.outline.copy(alpha = 0.55f))
            ) {
                Text(
                    text = action.label,
                    style = MaterialTheme.typography.labelLarge,
                    color = MaterialTheme.colorScheme.onSurface,
                    modifier = Modifier.padding(horizontal = 14.dp, vertical = 9.dp)
                )
            }
        }
    }
}

/**
 * Thumb-zone dock: [leading] (the power-button sheet's "Screen" control),
 * the text field with its photo "+" (Take a photo / Choose a photo), and the
 * voice dial; [above] sits over the row.
 */
@Composable
internal fun AssistantDock(
    inputText: String,
    onInputTextChange: (String) -> Unit,
    mode: VoiceDialMode,
    pendingImageUri: android.net.Uri?,
    onSend: () -> Unit,
    onVoiceToggle: () -> Unit,
    onPickImage: () -> Unit,
    onTakePhoto: () -> Unit,
    onClearImage: () -> Unit,
    modifier: Modifier = Modifier,
    leading: (@Composable () -> Unit)? = null,
    above: (@Composable () -> Unit)? = null
) {
    Column(modifier = modifier.fillMaxWidth().padding(horizontal = 14.dp)) {
        above?.invoke()
        if (pendingImageUri != null) {
            Row(
                modifier = Modifier.fillMaxWidth().padding(start = 6.dp, bottom = 8.dp),
                verticalAlignment = Alignment.CenterVertically
            ) {
                AsyncImage(
                    model = pendingImageUri,
                    contentDescription = "Selected image",
                    modifier = Modifier.size(52.dp).clip(RoundedCornerShape(10.dp)),
                    contentScale = ContentScale.Crop
                )
                IconButton(onClick = onClearImage, modifier = Modifier.size(48.dp)) {
                    Icon(
                        Icons.Default.Close,
                        contentDescription = "Remove image",
                        tint = MaterialTheme.colorScheme.error,
                        modifier = Modifier.size(18.dp)
                    )
                }
            }
        }
        Row(
            modifier = Modifier.fillMaxWidth(),
            verticalAlignment = Alignment.CenterVertically
        ) {
            if (leading != null) {
                leading()
                Spacer(Modifier.width(6.dp))
            }
            // A tonal field (no outline), as the app's ask bar.
            TextField(
                value = inputText,
                onValueChange = onInputTextChange,
                placeholder = {
                    when (mode) {
                        VoiceDialMode.LISTENING -> MetaLabel("Listening…", color = MaterialTheme.colorScheme.primary)
                        VoiceDialMode.THINKING -> MetaLabel("Working on it…")
                        VoiceDialMode.IDLE -> Text("Type instead…", style = MaterialTheme.typography.bodyMedium)
                    }
                },
                modifier = Modifier.weight(1f).heightIn(min = 52.dp),
                shape = RoundedCornerShape(26.dp),
                // "+": Take a photo / Choose a photo, inside the field so the row keeps its room.
                leadingIcon = {
                    io.github.ronganam.dana.ui.components.PhotoButton(
                        onTakePhoto = onTakePhoto,
                        onChoosePhoto = onPickImage,
                        tint = MaterialTheme.colorScheme.onSurfaceVariant,
                        size = 40.dp,
                        icon = Icons.Outlined.Image
                    )
                },
                // A Hebrew request starts at the right.
                textStyle = MaterialTheme.typography.bodyLarge.copy(textDirection = androidx.compose.ui.text.style.TextDirection.Content),
                maxLines = 3,
                colors = TextFieldDefaults.colors(
                    focusedContainerColor = MaterialTheme.colorScheme.surfaceContainerHigh,
                    unfocusedContainerColor = MaterialTheme.colorScheme.surfaceContainerHigh,
                    focusedIndicatorColor = Color.Transparent,
                    unfocusedIndicatorColor = Color.Transparent,
                    disabledIndicatorColor = Color.Transparent
                ),
                trailingIcon = {
                    if (inputText.isNotBlank() || pendingImageUri != null) {
                        IconButton(onClick = onSend, modifier = Modifier.size(48.dp)) {
                            Icon(
                                Icons.AutoMirrored.Filled.Send,
                                contentDescription = "Send",
                                tint = MaterialTheme.colorScheme.primary,
                                modifier = Modifier.size(20.dp)
                            )
                        }
                    }
                }
            )
            Spacer(Modifier.width(6.dp))
            VoiceDial(mode = mode, onClick = onVoiceToggle, size = 80.dp)
        }
    }
}
