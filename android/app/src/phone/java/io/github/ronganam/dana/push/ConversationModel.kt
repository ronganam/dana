package io.github.ronganam.dana.push

import androidx.core.app.NotificationCompat
import io.github.ronganam.dana.data.chat.approvalView
import io.github.ronganam.dana.data.connector.HeldCalls
import io.github.ronganam.dana.data.models.DanaReply
import io.github.ronganam.dana.data.network.FollowupAnswerBody
import io.github.ronganam.dana.data.network.FollowupReplyBody
import kotlinx.serialization.Serializable

/** One line of the "Dana" conversation notification. */
@Serializable
data class ConvMessage(val text: String, val fromUser: Boolean, val at: Long, val id: String = "")

/**
 * The "Dana" conversation notification of one session ([sessionId], `main` for the shared thread):
 * its recent lines and what the last push lets the user answer ([token], [callId] of an open
 * approval). Kept on disk between pushes ([ConversationStore]); a new push, a reply or an answer
 * changes it through [ConversationModel], and [DanaConversation] posts it.
 */
@Serializable
data class Conversation(
    val sessionId: String,
    val messages: List<ConvMessage> = emptyList(),
    val token: String = "",
    val kind: String = "answer",
    val callId: String = "",
    /** Approve / Deny are offered (an approval waits and nobody answered it here yet). */
    val approvalOpen: Boolean = false,
    /** The approval's button words from the server's card ("Send" / "Don't send"); "" when it sent none. */
    val yes: String = "",
    val no: String = "",
    /** The last push's `open` (a Dana path): `/chat/<id>` opens the conversation, another path its screen (`/jobs/12`). */
    val open: String = "",
    /**
     * A connected app's held call (session `held-<id>`): only Approve / Deny answer it (the server
     * takes no reply), and there is no conversation to open: it waits on Now.
     */
    val held: Boolean = false,
)

/** What a notification action does. */
enum class ConvActionKind { REPLY, MARK_READ, APPROVE, DENY }

/**
 * One notification action as Android Auto and the watch need it: [semantic] (`REPLY` /
 * `MARK_AS_READ` let Auto read the message aloud and answer by voice), [remoteInputKey] for the
 * typed or spoken text, [visible] false for an invisible action (Mark as read), [requiresAuth]
 * for an action the phone runs only once unlocked (Approve: never without the user).
 */
data class ConvAction(
    val kind: ConvActionKind,
    val semantic: Int,
    val remoteInputKey: String?,
    val showsUserInterface: Boolean,
    val visible: Boolean,
    val requiresAuth: Boolean,
)

/** The conversation's pure rules (unit-tested; no Android types beyond NotificationCompat's constants). */
object ConversationModel {
    const val MAX_MESSAGES = 10
    const val REPLY_KEY = "dana_reply_text"

    /**
     * What Dana says in the conversation for [r]: an approval in the words of every surface when
     * the server sent its card (the question naming the target, then the exact words and facts:
     * "Send a WhatsApp to Gal? on my way"), else its title and text ("Go ahead? Send — Text: …");
     * a pick's options listed.
     */
    fun danaText(r: DanaReply): String {
        val card = r.card
        if (r.kind == "approval" && card != null && (card.title.isNotBlank() || card.question.isNotBlank())) {
            val view = approvalView("", "", card, "")
            val words = listOfNotNull(view.body?.trim()?.takeIf { it.isNotEmpty() }) +
                view.details.map { (k, v) -> if (k.isBlank()) v.trim() else "${k.trim()}: ${v.trim()}" }
            return (listOf(view.title) + words).joinToString(" ")
        }
        val body = r.text.trim()
        val head = r.title.trim().takeIf { it.isNotEmpty() && it != "Dana" }
        val joined = when {
            head == null -> body
            body.isEmpty() -> head
            head.last() in ".?!:" -> "$head $body"
            else -> "$head: $body"
        }
        if (r.kind != "selection" || r.options.isEmpty()) return joined
        return joined + r.options.mapIndexed { i, o -> "\n${i + 1}. $o" }.joinToString("")
    }

    /** [conv] after the push [r]; null when [r] is already shown (a redelivered event). */
    fun onReply(conv: Conversation?, r: DanaReply, now: Long): Conversation? {
        val base = conv ?: Conversation(r.sessionId)
        if (r.messageId.isNotEmpty() && base.messages.any { it.id == r.messageId && !it.fromUser }) return null
        var lines = base.messages
        val asked = r.asked.trim()
        val lastUser = lines.lastOrNull { it.fromUser }?.text?.trim()
        if (asked.isNotEmpty() && lastUser != asked) lines = lines + ConvMessage(asked, true, now - 1)
        lines = lines + ConvMessage(danaText(r), false, now, r.messageId)
        return base.copy(
            messages = lines.takeLast(MAX_MESSAGES), token = r.actionToken, kind = r.kind,
            callId = r.callId, approvalOpen = r.isApproval && r.callId.isNotEmpty(),
            yes = r.card?.yes?.trim().orEmpty(), no = r.card?.no?.trim().orEmpty(),
            open = r.open.trim(), held = r.isHeld || HeldCalls.isSession(r.sessionId),
        )
    }

    /**
     * Whether [r] alerts. A held call's outcome only says how it ended once the user answered
     * (here or anywhere else), so it updates the notification quietly; one that expired
     * unanswered is news and alerts.
     */
    fun alerts(r: DanaReply): Boolean = !(r.isHeld && r.kind != "approval" && r.status != "expired")

    /**
     * Where tapping the notification goes when it is not the conversation: the
     * push's `open` when it is a Dana path that names no session (`/jobs/12`:
     * the job; server docs/jobs.md, "Core pieces" 4); null for `/chat/<id>`,
     * an empty one or anything else (the conversation opens, as before).
     */
    fun openPath(conv: Conversation): String? {
        val open = conv.open.trim()
        // "/" is Now (a held call's push: there is no conversation to open).
        if (open == "/" || (conv.held && open.isEmpty())) return "/"
        if (!open.startsWith("/") || open.length < 2) return null
        if (io.github.ronganam.dana.push.LiveActivities.sessionOf(open) != null) return null
        return open
    }

    /** The words of [conv]'s approval buttons: the server's ("Send" / "Don't send"), else [fallback]'s. */
    fun buttonWords(conv: Conversation?, approve: Boolean, fallback: String): String =
        (if (approve) conv?.yes else conv?.no)?.takeIf { it.isNotBlank() } ?: fallback

    /** A line from Dana made on the phone (the car brief, a failed send); no token: the device's credentials answer. */
    fun onLocal(conv: Conversation?, sessionId: String, text: String, now: Long, keepAnswer: Boolean = false): Conversation {
        val base = conv ?: Conversation(sessionId)
        val next = base.copy(messages = (base.messages + ConvMessage(text, false, now)).takeLast(MAX_MESSAGES))
        return if (keepAnswer) next else next.copy(kind = "answer", approvalOpen = false, callId = "")
    }

    /** The user replied [text]: shown at once as their line; an open approval is then declined by the server. */
    fun onUserReply(conv: Conversation, text: String, now: Long): Conversation =
        conv.copy(messages = (conv.messages + ConvMessage(text.trim(), true, now)).takeLast(MAX_MESSAGES), approvalOpen = false, callId = "")

    /** Approve / Deny was sent: the user's line says which, and the buttons go. */
    fun onAnswered(conv: Conversation, label: String, now: Long): Conversation =
        conv.copy(messages = (conv.messages + ConvMessage(label, true, now)).takeLast(MAX_MESSAGES), approvalOpen = false)

    /**
     * The actions to offer: Reply (voice / typed, Auto's REPLY; never on a held call, which takes
     * no reply), Mark as read (invisible), Approve / Deny while an approval is open.
     */
    fun actions(conv: Conversation): List<ConvAction> = buildList {
        if (!conv.held) add(ConvAction(ConvActionKind.REPLY, NotificationCompat.Action.SEMANTIC_ACTION_REPLY, REPLY_KEY,
            showsUserInterface = false, visible = true, requiresAuth = false))
        if (conv.approvalOpen) {
            // No semantic action: nothing (Auto, an assistant, smart replies) may approve on its own.
            add(ConvAction(ConvActionKind.APPROVE, NotificationCompat.Action.SEMANTIC_ACTION_NONE, null,
                showsUserInterface = false, visible = true, requiresAuth = true))
            add(ConvAction(ConvActionKind.DENY, NotificationCompat.Action.SEMANTIC_ACTION_NONE, null,
                showsUserInterface = false, visible = true, requiresAuth = false))
        }
        add(ConvAction(ConvActionKind.MARK_READ, NotificationCompat.Action.SEMANTIC_ACTION_MARK_AS_READ, null,
            showsUserInterface = false, visible = false, requiresAuth = false))
    }

    /** `POST /api/followup/reply` for [text]: spoken from the car (Auto replies by voice), else typed. */
    fun replyBody(conv: Conversation, text: String, inCar: Boolean) = FollowupReplyBody(
        token = conv.token, sessionId = conv.sessionId, text = text.trim(),
        input = if (inCar) "spoken" else "typed", surface = if (inCar) "car" else "app",
    )

    /** `POST /api/followup/answer` for Approve ([approve]) or Deny. */
    fun answerBody(conv: Conversation, approve: Boolean) = FollowupAnswerBody(
        token = conv.token, sessionId = conv.sessionId, callId = conv.callId, action = if (approve) "approve" else "deny",
    )
}
