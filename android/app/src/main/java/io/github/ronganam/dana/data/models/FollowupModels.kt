package io.github.ronganam.dana.data.models

/**
 * The follow-up push `dana_reply` (server `core/followup.py`, docs/live.md "Follow-up push";
 * fixture `server/tests/fixtures/reply_push_web.json`): Dana's answer, an approval or a pick she
 * waits for, the step limit or an error, sent when no client followed the run to its end.
 * Parsed in data/network/FollowupApi.kt.
 */
data class DanaReply(
    /** `answer` | `approval` | `selection` | `steps` | `error`. */
    val kind: String,
    val runId: String,
    val sessionId: String,
    val sessionTitle: String,
    /** The thread message it is (`msg_assistant_<seq>`, an approval's `msg_tool_<seq>_<call id>`). */
    val messageId: String,
    /** "Dana", or the approval's question. */
    val title: String,
    /** At most 400 characters, Markdown marks dropped. */
    val text: String,
    /** The user's message it answers. */
    val asked: String,
    val callId: String,
    val card: ApprovalWords?,
    val options: List<String>,
    /** What the notification may offer: `reply`, `approve`, `deny`, `select`. */
    val actions: List<String>,
    /** Answers the `/api/followup/` routes for 12 h without credentials. */
    val actionToken: String,
    val tokenExpiresAt: String,
    val open: String,
    val createdAt: String,
    /**
     * A connected app's held call (docs/live.md, "Follow-up push"; session `held-<id>`): the
     * approval asks for it ([callId] is the same id), the `answer` push after it says how it ended
     * ([status] `approved` | `failed` | `denied` | `expired`). Empty for Dana's own runs.
     */
    val heldId: String = "",
    val status: String = "",
) {
    /** An approval waits: it may be answered here (Approve and Deny, or Deny only: [approveOffered]). */
    val isApproval: Boolean get() = kind == "approval" && ("approve" in actions || "deny" in actions)
    /**
     * The push offers Approve: never for a connected app's request (a held call, a prompt asked for an
     * app: the server sends `deny` only, and its card says who asks), which is approved on its card.
     * Whether the notification may show it also depends on the card fitting (the phone's `ConversationModel.fitsNotification`).
     */
    val approveOffered: Boolean get() = kind == "approval" && "approve" in actions && !isHeld && card?.byApp != true
    val isHeld: Boolean get() = heldId.isNotEmpty()
}

/** `POST /api/followup/reply` / `answer`: the run it started (the outcome comes as the next push). */
data class FollowupStarted(val sessionId: String, val runId: String)
