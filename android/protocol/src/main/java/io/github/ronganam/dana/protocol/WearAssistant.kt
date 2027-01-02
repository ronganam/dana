package io.github.ronganam.dana.protocol

import kotlinx.serialization.SerialName
import kotlinx.serialization.Serializable
import kotlinx.serialization.builtins.ListSerializer

/**
 * The watch's conversation through the phone: what the watch asks
 * ([WearSendMessage], [WearRunAction]) and the frames the phone answers on the
 * response paths ([WearReply]). The phone follows the run on the server and
 * folds it into these small frames (data-layer messages cap at 4 KB).
 */

/**
 * [WearPaths.SEND_MESSAGE]: a message as text; [input] `typed` or `spoken` (dictated on the watch).
 * [conversation]: the conversation picked from the watch's list ([WearConversation.id]); absent = the shared
 * thread (so the thread's wire stays as it was). Older watches send only [sessionId] (which the phone ignores: always the thread for them).
 */
@Serializable
data class WearSendMessage(
    @SerialName("session_id") val sessionId: String = "",
    val message: String,
    val input: String = "typed",
    val conversation: String? = null,
) {
    fun encode(): String = WearJson.encodeToString(serializer(), this)

    companion object {
        fun decode(text: String): WearSendMessage? = serializer().decodeOrNull(text)
    }
}

/**
 * [WearPaths.APPROVE_ACTION]: approve / deny / select ([selection]) / extend_iterations / decline_iterations,
 * in [conversation] (absent = the shared thread, as for [WearSendMessage]).
 */
@Serializable
data class WearRunAction(
    @SerialName("session_id") val sessionId: String = "",
    val action: String = "",
    @SerialName("tool_call_id") val toolCallId: String? = null,
    val selection: List<Int>? = null,
    val conversation: String? = null,
) {
    fun encode(): String = WearJson.encodeToString(serializer(), this)

    companion object {
        fun decode(text: String): WearRunAction? = serializer().decodeOrNull(text)
    }
}

/**
 * Which conversation a request is about: the payload of [WearPaths.GET_SESSION_DETAIL] and
 * [WearPaths.VOICE_START] / [WearPaths.VOICE_STOP] from a watch that has the list. Older watches send the
 * bare session id ("main"), which doesn't read as this, so the phone answers with the thread.
 * [talk]: a voice turn that starts a chat about something; the phone says which conversation it became
 * ([WearReply.talk] with its session id).
 */
@Serializable
data class WearConversationRef(val conversation: String = "", val talk: WatchTalk? = null) {
    fun encode(): String = WearJson.encodeToString(serializer(), this)

    companion object {
        /** The conversation [text] names, or null (an older watch's bare id, or nothing). */
        fun decode(text: String): WearConversationRef? =
            if (text.trimStart().startsWith("{")) serializer().decodeOrNull(text) else null
    }
}

/**
 * One row of the watch's conversation list ([WearPaths.GET_CONVERSATIONS], server `GET /api/conversations`),
 * worded on the phone: [title], one [line] (what it waits for when [needsYou], else its latest words), where
 * it came from ([source]: "Telegram", "Web", "From a call"…), when it last changed ([updatedAt], epoch ms,
 * 0 = never). [thread]: the shared conversation.
 */
@Serializable
data class WearConversation(
    val id: String = "",
    val title: String = "",
    val line: String = "",
    val source: String = "",
    @SerialName("needs_you") val needsYou: Boolean = false,
    val thread: Boolean = false,
    @SerialName("updated_at") val updatedAt: Long = 0L,
)

/** The [WearPaths.GET_CONVERSATIONS] answer: the newest conversations (the shared one first), or an [error]. */
@Serializable
data class WearConversationList(
    val items: List<WearConversation> = emptyList(),
    val error: String? = null,
) {
    fun encode(): String = WearJson.encodeToString(serializer(), this)

    /** The encoded size in bytes (the data layer's limit is on bytes). */
    fun byteSize(): Int = encode().toByteArray(Charsets.UTF_8).size

    companion object {
        fun decode(text: String): WearConversationList? = serializer().decodeOrNull(text)
    }
}

/** One conversation in the [WearPaths.GET_SESSIONS] answer (the thread is the only one; [WearConversationList] has them all). */
@Serializable
data class WearSession(@SerialName("session_id") val sessionId: String = "", val title: String = "") {
    companion object {
        fun encodeList(sessions: List<WearSession>): String = WearJson.encodeToString(ListSerializer(serializer()), sessions)
    }
}

/**
 * A tool the run used: its name, and the step line the phone words for it ([label]: "Checking the calendar…",
 * "Checked the calendar", "Couldn't send the WhatsApp message"; empty from an older phone). [failed]: the step
 * failed, [error] says why in one sentence (server `core/tool_failure.py`).
 */
@Serializable
data class WearToolCall(
    @SerialName("tool_name") val toolName: String? = null,
    val label: String = "",
    val failed: Boolean = false,
    val error: String = "",
)

/**
 * The tool call waiting for the user's approval, with the server's approval card in words (server
 * `docs/agent-actions.md` → "The approval card"; all empty from an older phone): [title] names the target,
 * [body] is the exact text it would send (under [bodyLabel]), [yes] the outcome verb, [no] the words that keep
 * things as they are. [cut]: [body] was too long for the watch, so it offers only [no] (answer it on the phone).
 * [asker]: the connected app it was asked for ("" for Dana's own, or from an older phone), approved only on its
 * card on the phone (the server refuses an approve of it from the watch: `card_only`), so the watch shows who
 * asks, its no and Open on phone, never its yes (as a [WearSelection] with an asker).
 */
@Serializable
data class WearApprovalPrompt(
    @SerialName("tool_name") val toolName: String? = null,
    @SerialName("tool_call_id") val toolCallId: String = "",
    val title: String = "",
    @SerialName("body_label") val bodyLabel: String = "",
    val body: String = "",
    val yes: String = "",
    val no: String = "",
    val cut: Boolean = false,
    val asker: String = "",
)

@Serializable
data class WearOption(val label: String = "", val value: String = "")

/**
 * A choice the run waits for. [asker]: the connected app it was asked for ("" for Dana's own),
 * which is picked only on its card on the phone (the server refuses a pick of it from the watch:
 * `card_only`), so the watch shows it with Cancel and Open on phone, never its options as buttons.
 */
@Serializable
data class WearSelection(
    val prompt: String? = null,
    val multiple: Boolean = false,
    val options: List<WearOption> = emptyList(),
    val asker: String = "",
    /** The call that asks, named by its answer ([WearRunAction.toolCallId]; empty from an older phone). */
    @SerialName("tool_call_id") val toolCallId: String = "",
)

/** The run reached its step limit; [summary] says what it did so far. */
@Serializable
data class WearExtension(
    val summary: String = "",
    /** This step limit's id, named by its answer (empty from an older phone). */
    @SerialName("tool_call_id") val toolCallId: String = "",
)

/** A thread message as the watch shows it: the text (clamped), who said it, the tool's name. */
@Serializable
data class WearThreadMessage(
    val id: String? = null,
    val isUser: Boolean = false,
    val message: String = "",
    val toolCall: WearToolCall? = null,
)

/**
 * One frame on a response path: a folded reply ([status] set), the words so far
 * while the user talks ([heard]), a live
 * transcript ([transcription] alone), the reply so far ([partialResponse]),
 * the thread ([messages]), the conversation a voice turn started ([talk], what it is about, with [sessionId]) or an [error].
 */
@Serializable
data class WearReply(
    val status: String? = null,
    val response: String? = null,
    val transcription: String? = null,
    val heard: String? = null,
    @SerialName("partial_response") val partialResponse: String? = null,
    @SerialName("tool_calls") val toolCalls: List<WearToolCall>? = null,
    @SerialName("pending_approval") val pendingApproval: WearApprovalPrompt? = null,
    @SerialName("selection_request") val selection: WearSelection? = null,
    @SerialName("extend_summary") val extension: WearExtension? = null,
    @SerialName("session_id") val sessionId: String? = null,
    val messages: List<WearThreadMessage>? = null,
    val talk: WatchTalk? = null,
    val error: String? = null,
) {
    fun encode(): String = WearJson.encodeToString(serializer(), this)

    /** The encoded size in bytes (the data layer's limit is on bytes). */
    fun byteSize(): Int = encode().toByteArray(Charsets.UTF_8).size

    companion object {
        fun decode(text: String): WearReply? = serializer().decodeOrNull(text)
    }
}
