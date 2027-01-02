package io.github.ronganam.dana.ui.screens.chat

import android.widget.Toast
import androidx.compose.animation.core.RepeatMode
import androidx.compose.animation.core.animateFloat
import androidx.compose.animation.core.infiniteRepeatable
import androidx.compose.animation.core.rememberInfiniteTransition
import androidx.compose.animation.core.snap
import androidx.compose.animation.core.tween
import androidx.compose.foundation.ExperimentalFoundationApi
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.combinedClickable
import androidx.compose.foundation.gestures.detectTapGestures
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.BasicTextField
import androidx.compose.foundation.text.KeyboardActions
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.ArrowUpward
import androidx.compose.material.icons.filled.Close
import androidx.compose.material.icons.filled.KeyboardArrowDown
import androidx.compose.material.icons.filled.Mic
import androidx.compose.material.icons.filled.MoreHoriz
import androidx.compose.material.icons.filled.Stop
import androidx.compose.material3.DropdownMenu
import androidx.compose.material3.DropdownMenuItem
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.SideEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberUpdatedState
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.alpha
import androidx.compose.ui.draw.clip
import androidx.compose.ui.focus.FocusRequester
import androidx.compose.ui.focus.focusRequester
import androidx.compose.ui.graphics.SolidColor
import androidx.compose.ui.graphics.graphicsLayer
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.input.key.Key
import androidx.compose.ui.input.key.KeyEventType
import androidx.compose.ui.input.key.isShiftPressed
import androidx.compose.ui.input.key.key
import androidx.compose.ui.input.key.onPreviewKeyEvent
import androidx.compose.ui.input.key.type
import androidx.compose.ui.input.pointer.pointerInput
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.disabled
import androidx.compose.ui.semantics.role
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.ImeAction
import androidx.compose.ui.text.input.KeyboardCapitalization
import androidx.compose.ui.text.input.TextFieldValue
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import coil.compose.AsyncImage
import io.github.ronganam.dana.R
import io.github.ronganam.dana.data.chat.ConversationCost
import io.github.ronganam.dana.data.models.ChatMessage
import io.github.ronganam.dana.data.models.ModelOption
import io.github.ronganam.dana.ui.components.MenuEntry
import io.github.ronganam.dana.ui.components.ReasoningBlock
import io.github.ronganam.dana.ui.components.ThinkingCaption
import io.github.ronganam.dana.ui.components.accentFill
import io.github.ronganam.dana.ui.components.answerui.AnswerUi
import io.github.ronganam.dana.ui.components.answerui.AnswerUiActions
import io.github.ronganam.dana.ui.components.answerui.AnswerUiStyle
import io.github.ronganam.dana.ui.components.content
import io.github.ronganam.dana.ui.theme.motionOff
import io.github.ronganam.dana.ui.components.rememberCopyText
import io.github.ronganam.dana.ui.components.serverImageRequest
import io.github.ronganam.dana.ui.screens.MarkdownText
import io.github.ronganam.dana.ui.screens.TypingIndicator
import io.github.ronganam.dana.ui.theme.circuitColors
import io.github.ronganam.dana.ui.theme.tabular
import java.time.Instant
import java.time.ZoneId
import java.time.format.DateTimeFormatter

/*
 * The conversation's pieces, one set for the app's thread (pane, sheet,
 * page), the power-button assistant sheet and the kiosk: the header, a
 * message (yours in a bubble, Dana's as plain text), the topic divider, the
 * empty state, the context pill and the ask field. docs/design.md §3.
 */

/** Your bubble: 20dp corners, the one at the tail (bottom end) 6dp. */
private val UserBubbleShape = RoundedCornerShape(topStart = 20.dp, topEnd = 20.dp, bottomStart = 20.dp, bottomEnd = 6.dp)

/**
 * The conversation's header: the title (22/500) at the start, then the
 * model as a quiet text button with ▾ (or what Dana is doing while she works),
 * what the conversation has cost so far ([cost], once something was spent: a
 * quiet amount that opens its breakdown; [onCostOpen] reads it again), the ⋯
 * menu ([menu], hidden when empty) and ✕ when [onClose] is given.
 */
@Composable
fun ConversationHeader(
    title: String,
    modifier: Modifier = Modifier,
    status: String = "",
    models: List<ModelOption> = emptyList(),
    model: String = "",
    onModel: (String) -> Unit = {},
    menu: List<MenuEntry> = emptyList(),
    onClose: (() -> Unit)? = null,
    cost: ConversationCost? = null,
    costIsTopic: Boolean = true,
    onCostOpen: () -> Unit = {}
) {
    val c = circuitColors
    Row(
        modifier.fillMaxWidth().heightIn(min = 64.dp).padding(start = 20.dp, end = 4.dp),
        verticalAlignment = Alignment.CenterVertically
    ) {
        Text(
            title,
            style = MaterialTheme.typography.titleLarge.copy(fontSize = 22.sp, fontWeight = FontWeight.Medium),
            color = c.ink,
            maxLines = 1,
            modifier = Modifier.padding(end = 8.dp)
        )
        if (status.isNotEmpty()) {
            Text(
                status,
                style = MaterialTheme.typography.bodyMedium,
                color = c.accent,
                maxLines = 1,
                overflow = TextOverflow.Ellipsis,
                modifier = Modifier.weight(1f).padding(start = 4.dp)
            )
        } else {
            if (models.isNotEmpty()) ModelPicker(models, model, onModel)
            Spacer(Modifier.weight(1f))
        }
        if (cost != null && cost.shown) CostButton(cost, costIsTopic, onCostOpen)
        if (menu.isNotEmpty()) HeaderMenu(menu)
        if (onClose != null) IconButton(onClick = onClose, modifier = Modifier.size(48.dp)) {
            Icon(Icons.Filled.Close, contentDescription = "Close the conversation", tint = c.inkSoft)
        }
    }
}

/** The model as a text button ("Balanced ▾") opening the catalog. */
@Composable
private fun ModelPicker(models: List<ModelOption>, selectedId: String, onSelect: (String) -> Unit) {
    val c = circuitColors
    var open by remember { mutableStateOf(false) }
    val selected = models.firstOrNull { it.id == selectedId } ?: models.first()
    Box {
        Row(
            Modifier
                .heightIn(min = 48.dp)
                .clip(RoundedCornerShape(24.dp))
                .clickable(role = Role.Button) { open = true }
                .semantics { contentDescription = "Model: ${selected.label}. Choose another" }
                .padding(start = 8.dp, end = 4.dp),
            verticalAlignment = Alignment.CenterVertically
        ) {
            Text(selected.label, style = MaterialTheme.typography.labelLarge, color = c.inkSoft, maxLines = 1)
            Icon(Icons.Filled.KeyboardArrowDown, contentDescription = null, tint = c.inkSoft, modifier = Modifier.size(18.dp))
        }
        DropdownMenu(
            expanded = open,
            onDismissRequest = { open = false },
            shape = RoundedCornerShape(16.dp),
            containerColor = MaterialTheme.colorScheme.surfaceContainerHigh
        ) {
            models.forEach { option ->
                DropdownMenuItem(
                    text = {
                        Column(Modifier.padding(vertical = 4.dp)) {
                            Text(
                                option.label,
                                style = MaterialTheme.typography.bodyLarge.copy(fontWeight = if (option.id == selected.id) FontWeight.SemiBold else FontWeight.Normal),
                                color = if (option.id == selected.id) c.accent else c.ink
                            )
                            if (option.description.isNotEmpty()) Text(option.description, style = MaterialTheme.typography.bodyMedium, color = c.inkSoft)
                        }
                    },
                    onClick = { open = false; onSelect(option.id) }
                )
            }
        }
    }
}

/**
 * What the conversation has cost so far, as a quiet amount ("$0.84", tabular
 * figures); a tap reads it again and opens the breakdown: what for and how
 * much, the costliest first. Dollars, as the models bill (server
 * `docs/usage.md`, "Per conversation").
 */
@Composable
private fun CostButton(cost: ConversationCost, topic: Boolean, onOpen: () -> Unit) {
    val c = circuitColors
    var open by remember { mutableStateOf(false) }
    val summary = cost.summary(topic)
    Box {
        Box(
            Modifier
                .heightIn(min = 48.dp)
                .clip(RoundedCornerShape(24.dp))
                .clickable(role = Role.Button) { onOpen(); open = true }
                .semantics { contentDescription = "$summary. Show what it was for" }
                .padding(horizontal = 8.dp),
            contentAlignment = Alignment.Center
        ) {
            Text(ConversationCost.usd(cost.total), style = MaterialTheme.typography.labelLarge.tabular(), color = c.inkSoft, maxLines = 1)
        }
        DropdownMenu(
            expanded = open,
            onDismissRequest = { open = false },
            shape = RoundedCornerShape(16.dp),
            containerColor = MaterialTheme.colorScheme.surfaceContainerHigh
        ) {
            Text(
                (if (topic) "This topic so far" else "This chat so far") + " · " + ConversationCost.usd(cost.total),
                style = MaterialTheme.typography.labelLarge.tabular(),
                color = c.inkSoft,
                modifier = Modifier.padding(horizontal = 16.dp, vertical = 8.dp)
            )
            cost.lines().forEach { (label, value) ->
                Row(
                    Modifier.widthIn(min = 220.dp).padding(horizontal = 16.dp, vertical = 10.dp),
                    verticalAlignment = Alignment.CenterVertically
                ) {
                    Text(
                        label,
                        style = MaterialTheme.typography.bodyLarge,
                        color = if (value.isEmpty()) c.inkSoft else c.ink,
                        modifier = Modifier.weight(1f).padding(end = 16.dp)
                    )
                    if (value.isNotEmpty()) Text(value, style = MaterialTheme.typography.bodyLarge.tabular(), color = c.ink)
                }
            }
        }
    }
}

@Composable
private fun HeaderMenu(entries: List<MenuEntry>) {
    var open by remember { mutableStateOf(false) }
    Box {
        IconButton(onClick = { open = true }, modifier = Modifier.size(48.dp)) {
            Icon(Icons.Filled.MoreHoriz, contentDescription = "More actions", tint = circuitColors.inkSoft)
        }
        DropdownMenu(
            expanded = open,
            onDismissRequest = { open = false },
            shape = RoundedCornerShape(16.dp),
            containerColor = MaterialTheme.colorScheme.surfaceContainerHigh
        ) {
            entries.forEach { e ->
                DropdownMenuItem(
                    text = { Text(e.label, style = MaterialTheme.typography.bodyLarge, color = circuitColors.ink) },
                    onClick = { open = false; e.onClick() }
                )
            }
        }
    }
}

/**
 * One message. Yours: an accent-container bubble at the end, at most 80% of
 * the width, the text in its own direction. Dana's: no bubble, plain text
 * from the start edge (16sp, markdown), with her streamed thoughts and the
 * typing dots while she works, and the answer's UI under it when it has
 * one ([AnswerUi]: charts, lists, tables, facts, buttons). A long press
 * opens Copy / Read aloud with the time and device; nothing else carries meta.
 */
@OptIn(ExperimentalFoundationApi::class)
@Composable
fun ConversationMessage(
    msg: ChatMessage,
    serverUrl: String,
    apiToken: String,
    onSpeak: (String) -> Unit,
    modifier: Modifier = Modifier,
    /** What an answer's buttons and links do here; null draws its UI without them. */
    answer: AnswerUiActions? = null,
    /** The answer's sizes and group colour (the sheet's groups sit a step higher); the phone's by default. */
    answerStyle: AnswerUiStyle? = null
) {
    val context = LocalContext.current
    val copy = rememberCopyText()
    val c = circuitColors
    var menu by remember { mutableStateOf(false) }
    val press = Modifier.combinedClickable(
        interactionSource = null,
        indication = null,
        onClick = {},
        onLongClick = { if (!msg.isThinking && msg.message.isNotBlank()) menu = true }
    )
    val menuBox: @Composable () -> Unit = {
        DropdownMenu(
            expanded = menu,
            onDismissRequest = { menu = false },
            shape = RoundedCornerShape(16.dp),
            containerColor = MaterialTheme.colorScheme.surfaceContainerHigh
        ) {
            messageMeta(msg)?.let { meta ->
                Text(meta, style = MaterialTheme.typography.labelMedium, color = c.mute, modifier = Modifier.padding(horizontal = 16.dp, vertical = 8.dp))
            }
            DropdownMenuItem(text = { Text("Copy") }, onClick = {
                menu = false
                copy(msg.message)
                Toast.makeText(context, R.string.toast_copied_to_clipboard, Toast.LENGTH_SHORT).show()
            })
            DropdownMenuItem(text = { Text("Read aloud") }, onClick = { menu = false; onSpeak(msg.message) })
        }
    }

    if (msg.isUser) {
        BoxWithConstraints(modifier.fillMaxWidth()) {
            Box(Modifier.align(Alignment.CenterEnd).widthIn(max = maxWidth * 0.8f)) {
                Column(
                    Modifier
                        .clip(UserBubbleShape)
                        .background(MaterialTheme.colorScheme.primaryContainer)
                        .then(press)
                        .padding(horizontal = 16.dp, vertical = 10.dp),
                    verticalArrangement = Arrangement.spacedBy(6.dp)
                ) {
                    msg.images.forEach { url ->
                        AsyncImage(
                            model = serverImageRequest(context, url, serverUrl, apiToken),
                            contentDescription = if (msg.screen.isNotEmpty()) "Screen sent with the message" else "Attached image",
                            modifier = if (msg.screen.isNotEmpty()) Modifier.height(120.dp).clip(RoundedCornerShape(12.dp))
                            else Modifier.widthIn(max = 240.dp).clip(RoundedCornerShape(12.dp)),
                            contentScale = if (msg.screen.isNotEmpty()) ContentScale.FillHeight else ContentScale.FillWidth
                        )
                    }
                    if (msg.screen.isNotEmpty()) io.github.ronganam.dana.ui.components.assistant.ScreenCaption(msg)
                    if (msg.message.isNotBlank()) Text(
                        msg.message,
                        style = MaterialTheme.typography.bodyLarge.content(),
                        // Its own side: a Hebrew message's shorter lines end on the right.
                        textAlign = if (io.github.ronganam.dana.ui.components.isRtlText(msg.message)) TextAlign.Right else TextAlign.Left,
                        color = MaterialTheme.colorScheme.onPrimaryContainer
                    )
                }
                menuBox()
            }
        }
    } else {
        Box(modifier.fillMaxWidth()) {
            Column(Modifier.widthIn(max = CARD_MAX).fillMaxWidth()) {
                Column(Modifier.fillMaxWidth().then(press), verticalArrangement = Arrangement.spacedBy(6.dp)) {
                    when {
                        msg.isThinking -> {
                            TypingIndicator(Modifier.offset(x = (-8).dp))
                            ThinkingCaption(msg.thinkingLabel, Modifier.offset(x = (-8).dp))
                        }
                        msg.isStreaming && msg.message.isEmpty() && msg.reasoning.isEmpty() -> TypingIndicator(Modifier.offset(x = (-8).dp))
                        else -> {
                            if (msg.reasoning.isNotEmpty()) ReasoningBlock(text = msg.reasoning, thinking = msg.isStreaming && msg.message.isEmpty())
                            msg.images.forEach { url ->
                                AsyncImage(
                                    model = serverImageRequest(context, url, serverUrl, apiToken),
                                    contentDescription = "Attached image",
                                    modifier = Modifier.fillMaxWidth().clip(RoundedCornerShape(16.dp)),
                                    contentScale = ContentScale.FillWidth
                                )
                            }
                            if (msg.message.isNotEmpty()) MarkdownText(text = msg.message, color = c.ink, style = MaterialTheme.typography.bodyLarge)
                            if (msg.shortcut) Text("Learned phrase, no model", style = MaterialTheme.typography.bodySmall, color = c.mute)
                        }
                    }
                }
                // The answer's UI under the reply, outside the long press (a chart takes its own taps).
                if (msg.ui != null && !msg.isThinking) AnswerUi(msg.ui, Modifier.padding(top = 16.dp), answer, answerStyle ?: AnswerUiStyle.phone())
            }
            menuBox()
        }
    }
}

/** "Sun 6 Dec, 14:02 · watch" for a message's long-press menu; null when nothing is known. */
private fun messageMeta(msg: ChatMessage): String? {
    val time = msg.timestamp?.let {
        DateTimeFormatter.ofPattern("EEE d MMM, HH:mm").format(Instant.ofEpochMilli(it).atZone(ZoneId.systemDefault()))
    }
    val device = msg.device.takeIf { it.isNotBlank() }?.let { if (it == "tv" || it == "mac") it.uppercase().replace("MAC", "Mac") else it }
    return listOfNotNull(time, device).joinToString(" · ").ifEmpty { null }
}

/**
 * Where Dana's memory of the thread starts or stops: a hairline with the
 * words in mute ("New topic"), nothing else.
 */
@Composable
fun TopicDivider(label: String, modifier: Modifier = Modifier) {
    val c = circuitColors
    val line = MaterialTheme.colorScheme.outlineVariant
    Row(modifier.fillMaxWidth().padding(vertical = 12.dp), verticalAlignment = Alignment.CenterVertically) {
        HorizontalDivider(Modifier.weight(1f), thickness = 1.dp, color = line)
        Text(label, style = MaterialTheme.typography.labelMedium, color = c.mute, maxLines = 1, modifier = Modifier.padding(horizontal = 12.dp))
        HorizontalDivider(Modifier.weight(1f), thickness = 1.dp, color = line)
    }
}

/** "14:02 · watch": a small line where a new conversation started (centred, mute). */
@Composable
fun ConversationTimeLine(label: String, modifier: Modifier = Modifier) {
    Text(
        label,
        style = MaterialTheme.typography.labelMedium,
        color = circuitColors.mute,
        textAlign = TextAlign.Center,
        modifier = modifier.fillMaxWidth().padding(top = 12.dp, bottom = 4.dp)
    )
}

/**
 * The empty conversation: one line, then up to three suggestions as plain
 * rows (one tap sends or drafts), nothing more.
 */
@Composable
fun ConversationEmpty(suggestions: List<Suggestion>, onPick: (Suggestion) -> Unit, modifier: Modifier = Modifier) {
    val c = circuitColors
    Column(modifier.fillMaxWidth()) {
        Text(
            "Ask about your day, reminders, calls or the house.",
            style = MaterialTheme.typography.bodyLarge,
            color = c.inkSoft,
            modifier = Modifier.padding(bottom = 8.dp)
        )
        suggestions.take(3).forEach { s ->
            Row(
                Modifier
                    .fillMaxWidth()
                    .heightIn(min = 52.dp)
                    .clip(RoundedCornerShape(16.dp))
                    .clickable(role = Role.Button) { onPick(s) }
                    .padding(horizontal = 4.dp),
                verticalAlignment = Alignment.CenterVertically
            ) {
                Text(s.label, style = MaterialTheme.typography.bodyLarge, color = c.accent, maxLines = 1, overflow = TextOverflow.Ellipsis)
            }
        }
    }
}

/**
 * What goes with the next message ("On screen · WhatsApp"): a small tonal
 * pill above the ask field, the name in its own direction, ✕ drops it.
 * [leading]: a thumbnail or an icon.
 */
@Composable
fun ContextPill(
    label: String,
    title: String,
    onDrop: (() -> Unit)?,
    modifier: Modifier = Modifier,
    leading: (@Composable () -> Unit)? = null,
    onClick: (() -> Unit)? = null,
    dropLabel: String = "Don't show this to Dana"
) {
    val c = circuitColors
    Row(
        modifier
            .heightIn(min = 36.dp)
            .clip(RoundedCornerShape(18.dp))
            .background(MaterialTheme.colorScheme.surfaceContainerHigh)
            .then(if (onClick != null) Modifier.clickable(role = Role.Button, onClick = onClick) else Modifier)
            .padding(start = if (leading != null) 6.dp else 14.dp, end = if (onDrop != null) 0.dp else 14.dp),
        verticalAlignment = Alignment.CenterVertically
    ) {
        if (leading != null) {
            leading()
            Spacer(Modifier.width(8.dp))
        }
        Text(label, style = MaterialTheme.typography.labelLarge, color = c.inkSoft, maxLines = 1)
        if (title.isNotBlank()) {
            Text(" · ", style = MaterialTheme.typography.labelLarge, color = c.mute, maxLines = 1)
            Text(
                title,
                style = MaterialTheme.typography.labelLarge.content(),
                color = c.ink,
                maxLines = 1,
                overflow = TextOverflow.Ellipsis,
                modifier = Modifier.weight(1f, fill = false)
            )
        }
        if (onDrop != null) Box(
            Modifier.size(36.dp).clip(CircleShape).clickable(role = Role.Button, onClick = onDrop).semantics { contentDescription = dropLabel },
            contentAlignment = Alignment.Center
        ) {
            Icon(Icons.Filled.Close, contentDescription = null, tint = c.inkSoft, modifier = Modifier.size(16.dp))
        }
    }
}

/** How long a press on the mic must last to count as a hold (let go = stop listening). */
const val HOLD_TO_TALK_MS = 500L

/**
 * The ask field, one 56dp rounded field (surface high): [attach] (the +)
 * inside at the start, the text, and at the end the mic, which turns into a
 * filled Send arrow when there is something to send. Listening: the field
 * says so with a calm level and a filled Stop. While Dana answers, her Stop
 * is a button of its own before the end one, and the mic rests: the end
 * button never stops her, so a tap that came just after she heard the end
 * ([LateTap]) costs nothing. The mic: a tap listens until tapped again (or
 * Dana hears the end), a hold listens until let go.
 */
@Composable
fun AskField(
    value: TextFieldValue,
    onValueChange: (TextFieldValue) -> Unit,
    listening: Boolean,
    streaming: Boolean,
    canSend: Boolean,
    onSend: () -> Unit,
    onMic: () -> Unit,
    onStop: () -> Unit,
    modifier: Modifier = Modifier,
    offline: Boolean = false,
    attach: (@Composable () -> Unit)? = null,
    focusRequester: FocusRequester? = null,
    placeholder: String = "Message Dana",
    heard: String = "",
    /** The mic's loudness while listening (0..1); null when unknown. */
    level: Float? = null,
    /** Listening was asked for but the mic isn't hearing yet (the recognizer is starting). */
    warming: Boolean = false
) {
    val c = circuitColors
    BasicTextField(
        value = value,
        onValueChange = onValueChange,
        textStyle = MaterialTheme.typography.bodyLarge.copy(color = c.ink).content(),
        cursorBrush = SolidColor(c.accent),
        maxLines = 5,
        keyboardOptions = KeyboardOptions(capitalization = KeyboardCapitalization.Sentences, imeAction = ImeAction.Send),
        keyboardActions = KeyboardActions(onSend = { onSend() }),
        modifier = modifier
            .fillMaxWidth()
            .then(if (focusRequester != null) Modifier.focusRequester(focusRequester) else Modifier)
            // A hardware Enter sends (Shift+Enter keeps a new line).
            .onPreviewKeyEvent { e ->
                if (e.key == Key.Enter && !e.isShiftPressed) {
                    if (e.type == KeyEventType.KeyDown) onSend()
                    true
                } else false
            },
        decorationBox = { inner ->
            Row(
                Modifier
                    .heightIn(min = 56.dp)
                    .clip(RoundedCornerShape(28.dp))
                    .background(MaterialTheme.colorScheme.surfaceContainerHigh)
                    .padding(start = if (attach != null) 4.dp else 20.dp, end = 4.dp),
                verticalAlignment = Alignment.CenterVertically
            ) {
                if (attach != null) attach()
                Box(Modifier.weight(1f).padding(vertical = 16.dp), contentAlignment = Alignment.CenterStart) {
                    if (value.text.isEmpty()) {
                        if (listening) Row(verticalAlignment = Alignment.CenterVertically) {
                            ListeningLevel(level = level, dim = warming)
                            Spacer(Modifier.width(10.dp))
                            Text(
                                heard.ifBlank { if (warming) "One moment…" else "Listening…" },
                                color = if (heard.isBlank()) c.accent else c.ink,
                                style = MaterialTheme.typography.bodyLarge.content(),
                                maxLines = 1,
                                // The newest words stay in view as the sentence grows.
                                overflow = if (heard.isBlank()) TextOverflow.Ellipsis else TextOverflow.StartEllipsis
                            )
                        } else Text(placeholder, color = c.mute, style = MaterialTheme.typography.bodyLarge, maxLines = 1, overflow = TextOverflow.Ellipsis)
                    }
                    // Full width, so a Hebrew line starts at the right.
                    Box(Modifier.fillMaxWidth(), propagateMinConstraints = true) { inner() }
                }
                if (streaming && !listening) StopDanaButton(onStop)
                AskEndButton(listening, canSend, streaming, offline, onMic, onSend)
            }
        }
    )
}

/** Stops Dana's answer: beside the end button, never in its place. */
@Composable
private fun StopDanaButton(onStop: () -> Unit) {
    Box(
        Modifier
            .size(48.dp)
            .clip(CircleShape)
            .clickable(role = Role.Button, onClick = onStop)
            .semantics { contentDescription = "Stop Dana" },
        contentAlignment = Alignment.Center
    ) {
        Box(Modifier.size(40.dp).clip(CircleShape).background(MaterialTheme.colorScheme.primaryContainer), contentAlignment = Alignment.Center) {
            Icon(Icons.Filled.Stop, contentDescription = null, tint = MaterialTheme.colorScheme.onPrimaryContainer, modifier = Modifier.size(24.dp))
        }
    }
}

/** The field's end: mic (tap or hold; resting while Dana answers), filled Send with something to send, filled Stop while listening. */
@Composable
private fun AskEndButton(
    listening: Boolean,
    canSend: Boolean,
    streaming: Boolean,
    offline: Boolean,
    onMic: () -> Unit,
    onSend: () -> Unit
) {
    val c = circuitColors
    val toggle by rememberUpdatedState(onMic)
    val send by rememberUpdatedState(onSend)
    val isListening by rememberUpdatedState(listening)
    val withText by rememberUpdatedState(canSend)
    val answering by rememberUpdatedState(streaming)
    val late = remember { LateTap() }
    SideEffect { late.listening(listening) }
    val resting = streaming && !listening && !canSend
    val (icon: ImageVector, label: String) = when {
        listening -> Icons.Filled.Stop to "Stop listening"
        canSend -> Icons.Filled.ArrowUpward to "Send"
        else -> Icons.Filled.Mic to "Talk to Dana (hold to talk)"
    }
    val filled = listening || canSend
    Box(
        Modifier
            .size(48.dp)
            .semantics { role = Role.Button; contentDescription = label; if (resting) disabled() }
            // Keyed on nothing: listening starts mid-press, and the hold must survive it.
            .pointerInput(Unit) {
                detectTapGestures(onPress = {
                    when {
                        // Dana may hear the end during the press itself: then there is nothing left to stop.
                        isListening -> if (tryAwaitRelease() && isListening) { late.ended(); toggle() }
                        late.isLate() -> Unit
                        withText -> if (tryAwaitRelease()) send()
                        answering -> Unit
                        else -> {
                            val down = System.currentTimeMillis()
                            toggle()
                            tryAwaitRelease()
                            if (System.currentTimeMillis() - down > HOLD_TO_TALK_MS && isListening) { late.ended(); toggle() }
                        }
                    }
                })
            },
        contentAlignment = Alignment.Center
    ) {
        Box(
            Modifier
                .size(40.dp)
                .clip(CircleShape)
                .then(if (filled) Modifier.background(accentFill()) else Modifier)
                .alpha(if (resting) 0.38f else if (offline && !listening) 0.5f else 1f),
            contentAlignment = Alignment.Center
        ) {
            Icon(
                icon,
                contentDescription = null,
                tint = if (filled) c.onAccentFilled else c.inkSoft,
                modifier = Modifier.size(if (filled) 20.dp else 24.dp)
            )
        }
    }
}

/**
 * A calm level while listening: three accent bars rising and settling
 * slowly (only while listening; still under reduced motion).
 */
@Composable
fun ListeningLevel(modifier: Modifier = Modifier, level: Float? = null, dim: Boolean = false) {
    val accent = circuitColors.accent
    val still = motionOff()
    val bases = listOf(0.55f, 1f, 0.7f)
    if (level != null) {
        // The real loudness: the bars move when the mic hears the user.
        val shown by androidx.compose.animation.core.animateFloatAsState(
            level, if (still) snap() else tween(90), label = "mic_level"
        )
        Row(modifier.height(20.dp), horizontalArrangement = Arrangement.spacedBy(3.dp), verticalAlignment = Alignment.CenterVertically) {
            bases.forEach { base ->
                Box(
                    Modifier
                        .size(width = 3.dp, height = 18.dp)
                        .graphicsLayer { scaleY = base * (0.25f + 0.75f * shown) }
                        .background(accent, RoundedCornerShape(2.dp))
                )
            }
        }
        return
    }
    val t = if (still) null else rememberInfiniteTransition(label = "level").animateFloat(
        0f, 1f, infiniteRepeatable(tween(1600), RepeatMode.Reverse), label = "level_t"
    )
    Row(modifier.height(20.dp).graphicsLayer { alpha = if (dim) 0.35f else 1f }, horizontalArrangement = Arrangement.spacedBy(3.dp), verticalAlignment = Alignment.CenterVertically) {
        bases.forEachIndexed { i, base ->
            Box(
                Modifier
                    .size(width = 3.dp, height = 18.dp)
                    .graphicsLayer {
                        val v = t?.value ?: 0.5f
                        val phase = if (i == 1) v else 1f - v
                        scaleY = base * (0.45f + 0.55f * phase)
                    }
                    .background(accent, RoundedCornerShape(2.dp))
            )
        }
    }
}
