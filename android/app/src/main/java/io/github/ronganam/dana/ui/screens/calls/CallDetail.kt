package io.github.ronganam.dana.ui.screens.calls

import androidx.compose.foundation.background
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.Delete
import androidx.compose.material3.*
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.automirrored.outlined.Chat
import androidx.compose.material.icons.outlined.ContentCopy
import androidx.compose.ui.platform.LocalContext
import android.widget.Toast
import io.github.ronganam.dana.R
import io.github.ronganam.dana.ui.components.rememberCopyText
import androidx.compose.ui.draw.clip
import io.github.ronganam.dana.ui.viewmodels.CallsController
import io.github.ronganam.dana.data.models.CallSuggestion
import io.github.ronganam.dana.data.models.PhoneCall
import io.github.ronganam.dana.ui.components.LabelChips
import io.github.ronganam.dana.ui.components.MenuEntry
import io.github.ronganam.dana.ui.components.OverflowMenu
import io.github.ronganam.dana.ui.components.circuit.SectionHeader
import androidx.compose.material.icons.outlined.Lock

/**
 * The call page: its title and when, Ask Dana (a chat about this call) and Copy for AI (the call as Markdown; ⋯ for
 * Debrief, labels, regenerate, delete), Suggestions (one primary action and ⋯ each), the player, the summary's first
 * lines (the rest and the key facts open) and the conversation as a chat ([CallBubble]).
 * [showPlayer]/[showKeyPoints] are false when the actions pane carries them.
 */
@Composable
internal fun CallDetailPane(
    call: PhoneCall,
    /** Null while it loads. */
    transcript: CallsController.CallTranscript?,
    player: CallAudioPlayer,
    showPlayer: Boolean,
    showKeyPoints: Boolean,
    onReanalyze: () -> Unit,
    onDelete: () -> Unit,
    onRetryTranscript: () -> Unit,
    modifier: Modifier = Modifier,
    suggestions: List<CallSuggestion> = emptyList(),
    busySuggestions: Set<String> = emptySet(),
    onAccept: (CallSuggestion) -> Unit = {},
    onDismiss: (CallSuggestion) -> Unit = {},
    onAskSuggestion: (CallSuggestion) -> Unit = {},
    onEditLabels: () -> Unit = {},
    onOpenDebrief: () -> Unit = {},
    onAsk: () -> Unit = {},
    onNameVoices: () -> Unit = {}
) {
    val chat = remember(transcript) { chatOf(transcript?.said().orEmpty()) }
    val named = remember(chat) { chat.any { it.side != ChatSide.NOTE } }
    var summaryOpen by rememberSaveable(call.id) { mutableStateOf(false) }
    var summaryCut by remember(call.id, call.summary) { mutableStateOf(false) }
    val copy = rememberCopyText()
    val context = LocalContext.current
    val keyPoints = remember(call.summary) { call.summary?.let(::extractKeyPoints).orEmpty() }
    val summary = remember(call.summary) { call.summary?.let(::parseMarkdownToAnnotatedString) }

    LazyColumn(
        modifier = modifier.fillMaxSize(),
        contentPadding = PaddingValues(start = 20.dp, end = 20.dp, top = 8.dp, bottom = 96.dp)
    ) {
        item(key = "head") {
            Column(Modifier.fillMaxWidth()) {
                Row(verticalAlignment = Alignment.Top) {
                    Column(Modifier.weight(1f).padding(top = 4.dp)) {
                        // The call's title keeps the page's left edge (docs/design.md §4).
                        Text(
                            text = call.displayTitle(),
                            color = MaterialTheme.colorScheme.onSurface,
                            style = MaterialTheme.typography.headlineSmall.copy(
                                textDirection = androidx.compose.ui.text.style.TextDirection.Content,
                                textAlign = androidx.compose.ui.text.style.TextAlign.Left
                            )
                        )
                        Text(
                            buildString {
                                append(call.fullDateLabel())
                                if (call.durationSeconds > 0) append(" · ").append(formatDuration(call.durationSeconds))
                                call.direction?.let { append(" · ").append(it) }
                            },
                            style = MaterialTheme.typography.bodyMedium,
                            color = MaterialTheme.colorScheme.onSurfaceVariant,
                            modifier = Modifier.padding(top = 4.dp)
                        )
                    }
                    OverflowMenu(listOf(
                        MenuEntry("Debrief", onOpenDebrief),
                        MenuEntry("Edit labels", onEditLabels),
                        MenuEntry("Regenerate summary", onReanalyze),
                        MenuEntry("Delete call", onDelete)
                    ), label = "More for this call")
                }
                if (call.labels.isNotEmpty()) LabelChips(call.labels, Modifier.padding(top = 10.dp))
                Row(Modifier.padding(top = 12.dp), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    FilledTonalButton(onClick = onAsk) {
                        Icon(Icons.AutoMirrored.Outlined.Chat, contentDescription = null, modifier = Modifier.size(18.dp))
                        Spacer(Modifier.width(8.dp))
                        Text("Ask Dana")
                    }
                    transcript?.copyText?.let { text ->
                        OutlinedButton(onClick = {
                            copy(text)
                            Toast.makeText(context, R.string.toast_copied_to_clipboard, Toast.LENGTH_SHORT).show()
                        }) {
                            Icon(Icons.Outlined.ContentCopy, contentDescription = null, modifier = Modifier.size(18.dp))
                            Spacer(Modifier.width(8.dp))
                            Text("Copy for AI")
                        }
                    }
                }
            }
        }

        call.securityAlert?.let { alert ->
            item(key = "alert") {
                Row(
                    Modifier.fillMaxWidth().padding(top = 16.dp).clip(RoundedCornerShape(16.dp))
                        .background(MaterialTheme.colorScheme.errorContainer).padding(16.dp)
                ) {
                    Icon(Icons.Outlined.Lock, contentDescription = "Security", tint = MaterialTheme.colorScheme.onErrorContainer, modifier = Modifier.size(20.dp))
                    Spacer(Modifier.width(10.dp))
                    RtlSupportingText(alert, color = MaterialTheme.colorScheme.onSurface)
                }
            }
        }

        if (call.status == "processing" || call.status == "failed") {
            item(key = "status") {
                PendingNote(
                    if (call.status == "processing") "Analysing — summary, labels and suggestions arrive in a minute."
                    else call.error ?: "This recording couldn't be analysed."
                )
            }
        }

        val pending = suggestions.filter { it.status == "pending" }
        if (pending.isNotEmpty()) {
            item(key = "suggestions") {
                CallSection("Suggestions", pending.size.toString())
                JoinedRows(pending) { s ->
                    CallSuggestionRow(
                        s = s,
                        busy = s.id in busySuggestions,
                        onAccept = { onAccept(s) },
                        onAsk = { onAskSuggestion(s) },
                        onDismiss = { onDismiss(s) },
                        onEdit = onOpenDebrief
                    )
                }
            }
        }

        if (showPlayer) {
            item(key = "player") {
                CallPlayer(call, player, Modifier.padding(top = 16.dp))
            }
        }

        item(key = "summary") {
            CallSection("Summary")
            if (summary != null) {
                RtlSupportingText(
                    text = summary,
                    color = MaterialTheme.colorScheme.onSurface,
                    style = MaterialTheme.typography.bodyLarge.copy(lineHeight = 25.sp),
                    maxLines = if (summaryOpen) Int.MAX_VALUE else 3,
                    onCut = { if (!summaryOpen) summaryCut = it }
                )
                if (summaryCut || (showKeyPoints && call.keyFacts.isNotEmpty())) TextButton(
                    onClick = { summaryOpen = !summaryOpen }, modifier = Modifier.offset(x = (-12).dp)
                ) { Text(if (summaryOpen) "Show less" else "Show all") }
            } else {
                PendingNote("Analysis pending — the summary appears once processing finishes.")
            }
        }

        if (summaryOpen && showKeyPoints && call.keyFacts.isNotEmpty()) {
            item(key = "facts") {
                CallSection("Key facts")
                JoinedRows(call.keyFacts.map { it.text }) { LineRow(it) }
            }
        } else if (showKeyPoints && call.keyFacts.isEmpty() && keyPoints.isNotEmpty()) {
            item(key = "points") {
                CallSection("Follow-ups")
                FollowUpList(keyPoints)
            }
        }

        item(key = "transcript_head") {
            CallSection(if (named) "Conversation" else "Transcript")
            when {
                transcript == null -> PendingNote("Loading the transcript…")
                transcript.failed -> {
                    PendingNote("Couldn't load the transcript.")
                    TextButton(onClick = onRetryTranscript) { Text("Try again") }
                }
                transcript.text == null -> PendingNote("No transcript yet.")
                transcript.canNameSpeakers && call.status == "ready" -> NameVoicesOffer(onNameVoices)
            }
        }
        items(chat.size, key = { "turn_$it" }) { i ->
            if (named) CallBubble(chat[i], turnTaken = i > 0 && chat[i - 1].side != chat[i].side) else CallWords(chat[i].text)
        }
    }
}

/** Third pane (≥ ~900dp): playback, follow-ups and call facts. */
@Composable
internal fun CallActionsPane(call: PhoneCall, player: CallAudioPlayer, modifier: Modifier = Modifier) {
    val keyPoints = remember(call.summary) { call.summary?.let(::extractKeyPoints).orEmpty() }
    Column(
        modifier = modifier
            .fillMaxSize()
            .verticalScroll(rememberScrollState())
            .padding(horizontal = 18.dp, vertical = 16.dp)
    ) {
        SectionHeader("Recording")
        CallPlayer(call, player)
        if (call.keyFacts.isNotEmpty()) {
            CallSection("Key facts")
            JoinedRows(call.keyFacts.map { it.text }) { LineRow(it) }
        } else {
            CallSection("Follow-ups")
            if (keyPoints.isNotEmpty()) FollowUpList(keyPoints)
            else PendingNote("No action items in this summary.")
        }
        if (call.participants.isNotEmpty()) {
            CallSection("People")
            JoinedRows(call.participants) { p -> FactRow(p.role.ifBlank { "Participant" }, p.name) }
        }
        CallSection("Details")
        JoinedRows(listOfNotNull(
            "With" to call.contactName,
            "Caller" to call.caller,
            "Receiver" to call.receiver,
            "Date" to call.fullDateLabel(),
            if (call.durationSeconds > 0) "Length" to formatDuration(call.durationSeconds) else null,
            "File" to call.filename
        )) { (l, v) -> FactRow(l, v) }
    }
}

@Composable
private fun PendingNote(text: String) {
    Text(
        text = text,
        style = MaterialTheme.typography.bodyMedium,
        color = MaterialTheme.colorScheme.onSurfaceVariant,
        modifier = Modifier.padding(vertical = 4.dp)
    )
}

/** The summary's action items as joined rows, each in its own direction. */
@Composable
internal fun FollowUpList(points: List<String>) {
    JoinedRows(points) { LineRow(it) }
}

@Composable
internal fun DeleteCallConfirmDialog(onConfirm: () -> Unit, onDismiss: () -> Unit) {
    AlertDialog(
        onDismissRequest = onDismiss,
        title = { Text("Delete recording?") },
        text = { Text("This call, its summary and transcript will be permanently deleted.") },
        confirmButton = { TextButton(onClick = onConfirm) { Text("Delete", color = MaterialTheme.colorScheme.error) } },
        dismissButton = { TextButton(onClick = onDismiss) { Text("Cancel") } }
    )
}

@Composable
internal fun ReanalyzeDialog(call: PhoneCall, onDismiss: () -> Unit, onReanalyze: (String?) -> Unit) {
    var instructions by rememberSaveable { mutableStateOf("") }
    AlertDialog(
        onDismissRequest = onDismiss,
        title = { Text("Regenerate summary") },
        text = {
            Column {
                Text(
                    text = "Call with ${call.contactName}",
                    style = MaterialTheme.typography.bodyMedium,
                    color = MaterialTheme.colorScheme.onSurfaceVariant
                )
                Spacer(Modifier.height(12.dp))
                OutlinedTextField(
                    value = instructions,
                    onValueChange = { instructions = it },
                    label = { Text("Custom instructions (optional)") },
                    placeholder = { Text("e.g. focus on action items for tomorrow") },
                    modifier = Modifier.fillMaxWidth(),
                    minLines = 2,
                    maxLines = 4
                )
            }
        },
        confirmButton = { TextButton(onClick = { onReanalyze(instructions.trim().ifEmpty { null }) }) { Text("Regenerate") } },
        dismissButton = { TextButton(onClick = onDismiss) { Text("Cancel") } }
    )
}
