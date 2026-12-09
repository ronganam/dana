package io.github.ronganam.dana.ui.shell

import android.text.format.DateUtils
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.itemsIndexed
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.outlined.Send
import androidx.compose.material.icons.outlined.AttachFile
import androidx.compose.material.icons.outlined.ChatBubbleOutline
import androidx.compose.material.icons.outlined.Devices
import androidx.compose.material.icons.outlined.Keyboard
import androidx.compose.material.icons.outlined.Language
import androidx.compose.material.icons.outlined.Visibility
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.ModalBottomSheet
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.material3.rememberModalBottomSheetState
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.semantics.selected
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import io.github.ronganam.dana.data.chat.Conversation
import io.github.ronganam.dana.data.chat.ConversationWords
import io.github.ronganam.dana.ui.components.ContentTitle
import io.github.ronganam.dana.ui.components.circuit.SectionHeader
import io.github.ronganam.dana.ui.components.circuit.groupItemShape
import io.github.ronganam.dana.ui.theme.circuitColors
import io.github.ronganam.dana.ui.theme.tabular
import io.github.ronganam.dana.ui.viewmodels.ConversationsController

/**
 * "All conversations" (the thread's ⋯): every conversation from any device
 * (`GET /api/conversations`) in a sheet — the shared one first, then "Other
 * conversations" newest first as one group of joined rows: the source's icon
 * in a tonal circle, the title, one line (what it waits for in warm, else
 * Dana's or your latest words) and the time. The open one is selected. A tap
 * opens it in the conversation ([onOpen]), where it continues like the thread
 * (send, voice, approvals, more steps, a running reply followed live); the
 * shared one is one tap back. "Show more" loads older ones.
 */
@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun ConversationsSheet(
    controller: ConversationsController,
    currentId: String,
    onOpen: (String) -> Unit,
    onDismiss: () -> Unit,
) {
    val state by controller.state.collectAsState()
    LaunchedEffect(Unit) { controller.refresh() }
    val c = circuitColors
    val now = System.currentTimeMillis()
    fun ago(t: Long): String =
        DateUtils.getRelativeTimeSpanString(t, now, DateUtils.MINUTE_IN_MILLIS, DateUtils.FORMAT_ABBREV_RELATIVE).toString()

    ModalBottomSheet(
        onDismissRequest = onDismiss,
        sheetState = rememberModalBottomSheetState(skipPartiallyExpanded = true),
        containerColor = MaterialTheme.colorScheme.surfaceContainerLow,
    ) {
        LazyColumn(
            Modifier.fillMaxWidth(),
            contentPadding = PaddingValues(start = 16.dp, end = 16.dp, bottom = 32.dp),
            verticalArrangement = Arrangement.spacedBy(2.dp),
        ) {
            item(key = "title") {
                Text(
                    "Conversations",
                    style = MaterialTheme.typography.titleLarge.copy(fontSize = 22.sp, fontWeight = FontWeight.Medium),
                    color = c.ink,
                    modifier = Modifier.padding(start = 8.dp, bottom = 16.dp)
                )
            }
            val thread = state.thread ?: Conversation(id = THREAD, isThread = true, title = "Dana", source = "thread")
            item(key = "thread") {
                ConversationRow(
                    thread, title = "Dana", fallback = "Shared with every device", selected = currentId == THREAD,
                    shapeIndex = 0, count = 1, ago = ::ago, onClick = { onOpen(THREAD) }
                )
            }
            val others = state.others
            val waiting = ConversationWords.waiting(others)
            item(key = "others_header") {
                SectionHeader(
                    "Other conversations",
                    meta = if (waiting > 0) "$waiting need you" else null,
                    metaColor = c.warm,
                    modifier = Modifier.padding(top = 24.dp, start = 4.dp)
                )
            }
            when {
                others.isEmpty() && (state.loading || !state.loaded) && !state.failed -> item(key = "loading") {
                    Quiet("Loading…")
                }
                others.isEmpty() && state.failed -> item(key = "failed") {
                    Column {
                        Quiet("Couldn't load your conversations.")
                        TextButton(onClick = { controller.refresh() }, modifier = Modifier.heightIn(min = 48.dp)) { Text("Try again") }
                    }
                }
                others.isEmpty() -> item(key = "empty") {
                    Quiet("Chats you start on the web, in Telegram, from a call or on another device show here.")
                }
                else -> itemsIndexed(others, key = { _, it -> it.id }) { i, conv ->
                    ConversationRow(
                        conv, selected = conv.id == currentId, shapeIndex = i, count = others.size, ago = ::ago,
                        onClick = { onOpen(conv.id) }
                    )
                }
            }
            if (state.hasMore) item(key = "more") {
                Box(Modifier.fillMaxWidth().padding(top = 8.dp), contentAlignment = Alignment.Center) {
                    TextButton(onClick = { controller.loadMore() }, enabled = !state.loading, modifier = Modifier.heightIn(min = 48.dp)) {
                        Text(if (state.loading) "Loading…" else "Show more")
                    }
                }
            }
        }
    }
}

private const val THREAD = "main"

@Composable
private fun Quiet(text: String) = Text(
    text,
    style = MaterialTheme.typography.bodyMedium,
    color = circuitColors.inkSoft,
    modifier = Modifier.padding(horizontal = 8.dp, vertical = 12.dp)
)

/** The source's glyph: a phone for the shared one and the app, Telegram's send, the web's globe… */
private fun iconOf(c: Conversation): ImageVector = when (c.source) {
    "thread" -> Icons.Outlined.Devices
    "telegram" -> Icons.AutoMirrored.Outlined.Send
    "web" -> Icons.Outlined.Language
    "raycast" -> Icons.Outlined.Keyboard
    "watches" -> Icons.Outlined.Visibility
    "context" -> Icons.Outlined.AttachFile
    else -> Icons.Outlined.ChatBubbleOutline
}

/**
 * One joined row: the icon in a 40dp tonal circle, the title and one line
 * ("Telegram · Send a WhatsApp to Gal?" in warm when it needs you), the time
 * at the end. Selected (the open one) = the accent tint.
 */
@Composable
private fun ConversationRow(
    conv: Conversation,
    selected: Boolean,
    shapeIndex: Int,
    count: Int,
    ago: (Long) -> String,
    onClick: () -> Unit,
    title: String = ConversationWords.title(conv),
    fallback: String = "",
) {
    val c = circuitColors
    val line = ConversationWords.line(conv)
    val source = ConversationWords.source(conv)
    val supporting = when {
        conv.isThread && !line.warm -> line.text.ifBlank { fallback }
        conv.isThread -> line.text
        line.text.isBlank() -> source
        else -> "$source · ${line.text}"
    }
    val bg = if (selected) MaterialTheme.colorScheme.primaryContainer else MaterialTheme.colorScheme.surfaceContainer
    Row(
        Modifier
            .fillMaxWidth()
            .clip(groupItemShape(shapeIndex, count))
            .background(bg)
            .semantics { this.selected = selected }
            .clickable(role = Role.Button, onClick = onClick)
            .heightIn(min = 72.dp)
            .padding(start = 16.dp, end = 16.dp, top = 8.dp, bottom = 8.dp),
        verticalAlignment = Alignment.CenterVertically
    ) {
        Box(
            Modifier.size(40.dp).clip(CircleShape).background(MaterialTheme.colorScheme.secondaryContainer),
            contentAlignment = Alignment.Center
        ) {
            Icon(iconOf(conv), contentDescription = source, tint = c.accent, modifier = Modifier.size(20.dp))
        }
        Spacer(Modifier.width(16.dp))
        ContentTitle(
            title,
            Modifier.weight(1f),
            supporting = supporting.takeIf { it.isNotBlank() },
            titleColor = c.ink,
            supportingColor = if (line.warm) c.warm else c.inkSoft,
            supportingLines = 2,
        )
        conv.updatedAt?.let {
            Spacer(Modifier.width(12.dp))
            Text(ago(it), style = MaterialTheme.typography.bodySmall.tabular(), color = c.mute, maxLines = 1)
        }
    }
}
