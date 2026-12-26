package io.github.ronganam.dana.ui.screens.now

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ExperimentalLayoutApi
import androidx.compose.foundation.layout.FlowRow
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.offset
import androidx.compose.foundation.layout.padding
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.semantics.LiveRegionMode
import androidx.compose.ui.semantics.liveRegion
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.unit.dp
import io.github.ronganam.dana.data.models.NowBlock
import io.github.ronganam.dana.data.notifications.PhoneNotificationActions
import io.github.ronganam.dana.ui.components.isolate
import io.github.ronganam.dana.ui.theme.circuitColors

/** The reply Dana suggests to a notification: being written, there, or why none came out. */
data class SuggestedReply(val draft: NowBlock.Draft? = null, val writing: Boolean = false, val failed: String? = null)

/**
 * The notification a reply goes to. [cardId]: its card on the Day (`notif:<id>`). [suggest]: `auto` (one is
 * written as it opens), `ask` (on a tap) or "" (none); [served]: the one the server already has.
 */
data class ReplyTarget(val id: String, val key: String?, val suggest: String, val served: NowBlock.Draft?, val app: String = "") {
    val cardId: String get() = "notif:$id"
}

class ReplyHandlers(
    val drafts: DraftHandlers = DraftHandlers(),
    /** Read while composing. */
    val suggested: (id: String) -> SuggestedReply? = { null },
    val want: (id: String, byTap: Boolean) -> Unit = { _, _ -> },
    /** Send this text with the notification's own reply button. */
    val send: (String) -> Unit = {},
    /** Put this text on the clipboard and open the app: the notification is gone from the shade, so nothing here can carry it. */
    val copy: (String) -> Unit = {}
)

object ReplyModel {
    /** An answer that Dana sends in its chat, or one the notification's own [button] can carry. */
    fun canSend(draft: NowBlock.Draft?, button: String?): Boolean = button != null || !draft?.loopId.isNullOrBlank()

    /** Whether the suggestion is what the field holds: never in place of the user's own words, nor under their fingers. */
    fun showsDraft(draft: NowBlock.Draft?, own: String, focused: Boolean, chosen: Boolean): Boolean =
        draft != null && (chosen || (own.isBlank() && !focused))
}

/** Whether [target] can be answered from here: with its own button, or in its chat by Dana. */
fun canReply(target: ReplyTarget): Boolean =
    PhoneNotificationActions.replyButton(target.key) != null || target.served?.loopId?.isNotBlank() == true

/** Whether answering is the thing to do with [target] here (its Send is then the filled button), or opening its app is. */
fun answersHere(target: ReplyTarget, state: SuggestedReply?): Boolean =
    canReply(target) || target.suggest == "auto" && (state == null || state.writing) || (state?.draft ?: target.served) != null

/**
 * Answering a notification where its message is read: the reply Dana
 * suggests, whole and ready to change ([DraftBlock]), or a field to write in
 * while it is being written, when none came out, or once the user began their
 * own ("Use Dana's reply" is then a tap away). Nothing goes out but by Send;
 * gone from the shade, the reply is copied and its app opened.
 */
@OptIn(ExperimentalLayoutApi::class)
@Composable
fun ReplyArea(target: ReplyTarget, handlers: ReplyHandlers, modifier: Modifier = Modifier) {
    val c = circuitColors
    // Read live: what the shade can do now.
    val button = remember(target) { PhoneNotificationActions.replyButton(target.key) }
    val state = handlers.suggested(target.id)
    val draft = state?.draft ?: target.served
    var own by rememberSaveable(target.id) { mutableStateOf("") }
    var chosen by rememberSaveable(target.id) { mutableStateOf(false) }
    var focused by remember(target.id) { mutableStateOf(false) }
    LaunchedEffect(target.id, target.suggest) { if (target.suggest == "auto" && draft == null) handlers.want(target.id, false) }
    if (draft != null && ReplyModel.showsDraft(draft, own, focused, chosen)) {
        // One the notification's own button carries is sent here; one with a chat by Dana; any other is copied for its app.
        val h = if (draft.loopId.isNotBlank()) handlers.drafts else remember(handlers, draft, button) {
            val out = if (ReplyModel.canSend(draft, button)) handlers.send else handlers.copy
            handlers.drafts.sending(if (ReplyModel.canSend(draft, button)) null else "Copy and open ${isolate(target.app.ifBlank { "the app" })}") { _, d ->
                DraftModel.text(d, handlers.drafts.edit(d.key)).trim().takeIf { it.isNotEmpty() }?.let(out)
            }
        }
        DraftBlock(target.cardId, draft, h, open = true, onOpen = {}, modifier = modifier)
        return
    }
    val waiting = state?.writing == true
    if (button == null && !waiting && target.suggest.isBlank()) return
    Column(modifier.fillMaxWidth().padding(top = 16.dp, bottom = 8.dp)) {
        if (button != null) {
            val quick = remember(target) { PhoneNotificationActions.quickReplies(target.key) }
            if (quick.isNotEmpty() && own.isBlank()) FlowRow(horizontalArrangement = Arrangement.spacedBy(4.dp)) { quick.forEach { q -> TextAction(q, c.accent) { own = q } } }
            ReplyField(own, spoken = "Your reply", placeholder = "Write a reply", enabled = true, onFocus = { focused = it }) { own = it }
        }
        state?.failed?.let {
            Text(it, style = MaterialTheme.typography.bodyMedium, color = MaterialTheme.colorScheme.error,
                modifier = Modifier.fillMaxWidth().padding(top = 8.dp).semantics { liveRegion = LiveRegionMode.Polite })
        }
        FlowRow(
            // Alone, the words line up with the message above, not with a button's edge.
            Modifier.fillMaxWidth().padding(top = if (button != null) 12.dp else 0.dp).offset(x = if (button != null) 0.dp else (-12).dp), horizontalArrangement = Arrangement.spacedBy(4.dp), itemVerticalAlignment = Alignment.CenterVertically
        ) {
            if (button != null) FilledAction("Send", enabled = own.isNotBlank()) { handlers.send(own.trim()); own = "" }
            when {
                waiting -> Text(
                    "Dana is writing a reply…", style = MaterialTheme.typography.bodyMedium, color = c.inkSoft,
                    modifier = Modifier.padding(horizontal = 12.dp).semantics { liveRegion = LiveRegionMode.Polite }
                )
                draft != null -> TextAction("Use Dana's reply", c.accent) { chosen = true }
                target.suggest.isNotBlank() -> TextAction("Suggest a reply", c.accent) { handlers.want(target.id, true) }
            }
        }
    }
}
