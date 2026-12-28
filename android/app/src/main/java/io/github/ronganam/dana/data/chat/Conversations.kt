package io.github.ronganam.dana.data.chat

/**
 * One conversation of `GET /api/conversations` (server `core/conversations.py`,
 * `docs/agent-actions.md` → "Every conversation, from every client"): the shared
 * thread ([isThread]) or a session started anywhere (the web, Telegram, Raycast,
 * a chat opened from a call, a watch rule's agent run). Opening one is
 * `ChatController.loadSession(id)`; it then continues exactly like the thread.
 */
data class Conversation(
    val id: String,
    val isThread: Boolean = false,
    val title: String = "",
    /** Its latest words (no tool results), already cut by the server. */
    val snippet: String = "",
    /** `you` | `dana` | "" : who said [snippet]. */
    val lastFrom: String = "",
    /** idle | running | waiting_approval | awaiting_selection | iterations_exceeded | error */
    val status: String = "idle",
    val needsYou: Boolean = false,
    /** approval | selection | steps | "" (nothing waits). */
    val waitingKind: String = "",
    /** The approval's title in its card's words, or a choice's prompt. */
    val waitingTitle: String = "",
    /** Epoch millis of the last change; null when never. */
    val updatedAt: Long? = null,
    /** thread | telegram | web | raycast | watches | context | app */
    val source: String = "app",
    /** What a `context` chat was opened from: call | suggestion | task | notification | person | idea. */
    val contextKind: String? = null,
)

/** A page of conversations; [hasMore]: there are older ones after it. */
data class ConversationPage(val items: List<Conversation>, val hasMore: Boolean)

/**
 * The words of a conversation row, the same on the phone and the watch's list
 * (and the web's `conversationRow`): the title, one line and "source · when".
 */
object ConversationWords {

    /** Where it came from, in words ("Telegram", "From a call", "Watching": a watch rule's run). */
    fun source(c: Conversation): String = when (c.source) {
        "thread" -> "Shared"
        "telegram" -> "Telegram"
        "web" -> "Web"
        "raycast" -> "Raycast"
        "watches" -> "Watching"
        "jobs" -> "Job"
        "context" -> when (c.contextKind) {
            "job" -> "Job"
            "call" -> "From a call"
            "suggestion" -> "From a suggestion"
            "task" -> "From a reminder"
            "notification" -> "From a notification"
            "person" -> "From a person"
            "idea" -> "From something Dana suggested"
            else -> "From an item"
        }
        else -> "App"
    }

    fun title(c: Conversation): String = c.title.ifBlank { c.snippet.ifBlank { "A chat" } }

    /** The row's one line and whether it is warm (it needs you). */
    data class Line(val text: String, val warm: Boolean)

    /**
     * What it waits for when it needs you (warm: the approval in its card's
     * words, the choice it asks, the step limit), else that Dana is working,
     * that it stopped with an error, or its latest words ("You: …" for yours).
     */
    fun line(c: Conversation): Line = when {
        c.needsYou && c.waitingKind == "approval" -> Line(c.waitingTitle.ifBlank { "Waiting for your approval" }, true)
        c.needsYou && c.waitingKind == "selection" ->
            Line(if (c.waitingTitle.isNotBlank()) "Asks: ${c.waitingTitle}" else "Waiting for your choice", true)
        c.needsYou -> Line("Stopped at its step limit", true)
        c.status == "running" -> Line("Working…", false)
        c.status == "error" -> Line("Stopped with an error", false)
        c.snippet.isNotBlank() -> Line((if (c.lastFrom == "you") "You: " else "") + c.snippet, false)
        else -> Line("", false)
    }

    /** "Telegram · 2 h ago" ([ago] words a time). */
    fun meta(c: Conversation, ago: (Long) -> String): String =
        listOfNotNull(source(c), c.updatedAt?.let(ago)).joinToString(" · ")

    /** How many need the user (for the section's meta and the watch's count). */
    fun waiting(items: List<Conversation>): Int = items.count { it.needsYou }
}
