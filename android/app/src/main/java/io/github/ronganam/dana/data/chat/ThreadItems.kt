package io.github.ronganam.dana.data.chat

import io.github.ronganam.dana.data.models.ApprovalWords
import io.github.ronganam.dana.data.models.ChatMessage
import io.github.ronganam.dana.data.models.ToolCallEntry
import io.github.ronganam.dana.data.network.ApiJson
import io.github.ronganam.dana.ui.components.isolateRtlRuns
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive

/**
 * What the conversation draws, from [ThreadModel.rows]: the tool calls of one
 * turn joined into one card with their step line ([Tools]), a call that waits
 * for the user's OK as its own card ([Approval]), everything else as it is
 * ([Plain]). Shared by the thread, the power-button sheet and kiosk / TV.
 */
sealed class ThreadItem {
    abstract val key: String

    data class Plain(val row: ThreadModel.Row) : ThreadItem() {
        override val key: String get() = row.key
    }

    /**
     * Consecutive tool calls (keyed by the first, so the card stays put as
     * steps arrive) and Dana's reply right after them, which the card holds
     * under its step line.
     */
    data class Tools(
        override val key: String,
        val messages: List<ChatMessage>,
        val forgotten: Boolean,
        val reply: ChatMessage? = null
    ) : ThreadItem() {
        val steps: List<ToolStep> get() = messages.mapNotNull { m -> m.toolCall?.let { ToolStep.of(m.id, it) } }
    }

    data class Approval(override val key: String, val message: ChatMessage, val forgotten: Boolean) : ThreadItem() {
        val entry: ToolCallEntry get() = message.toolCall!!
    }

    companion object {
        fun of(rows: List<ThreadModel.Row>): List<ThreadItem> {
            val out = mutableListOf<ThreadItem>()
            var run: MutableList<ChatMessage>? = null
            var runKey = ""
            var runForgotten = false
            fun flush(reply: ChatMessage? = null) {
                run?.let { out += Tools(runKey, it.toList(), runForgotten, reply) }
                run = null
            }
            for (row in rows) {
                val msg = (row as? ThreadModel.Row.Message)?.msg
                val tc = msg?.toolCall
                if (tc != null && isInternalStep(tc.toolName)) continue
                when {
                    // Dana's answer after the steps goes into their card.
                    tc == null && run != null && msg != null && !msg.isUser && !msg.isThinking -> flush(reply = msg)
                    tc == null -> { flush(); out += Plain(row) }
                    tc.requiresApproval -> { flush(); out += Approval(row.key, row.msg, row.forgotten) }
                    else -> {
                        val m = row
                        val cur = run
                        if (cur == null) {
                            run = mutableListOf(m.msg)
                            runKey = row.key
                            runForgotten = m.forgotten
                        } else {
                            cur += m.msg
                            runForgotten = runForgotten && m.forgotten
                        }
                    }
                }
            }
            flush()
            return out
        }
    }
}

/** One tool call as a step: what Dana does / did / couldn't do, in words, and where it is. */
data class ToolStep(val id: String, val label: String, val state: State, val entry: ToolCallEntry) {
    /** [Skipped]: it waited for an OK that never came (you wrote something else). */
    enum class State { Done, Running, Failed, Skipped }

    /** Why a failed step failed, in a line people can read; null when the answer says nothing readable. */
    val reason: String? get() = if (state == State.Failed) entry.error.trim().ifEmpty { null } ?: failureWords(entry.response) else null

    companion object {
        fun of(id: String, tc: ToolCallEntry): ToolStep {
            val state = when {
                tc.isRunning || tc.isPreparing || (tc.succeeded == null && tc.response.isBlank()) -> State.Running
                tc.response.startsWith(NOT_DONE) -> State.Skipped
                tc.succeeded == false || tc.response.startsWith("Error executing tool") -> State.Failed
                else -> State.Done
            }
            // Never a past-tense success verb on something that didn't happen: "Didn't delete the reminder".
            val label = if (state == State.Skipped) toolStepWords(tc.toolName, State.Failed).replaceFirst("Couldn't ", "Didn't ")
                else stepWords(tc, state)
            return ToolStep(id, label, state, tc)
        }
    }
}

/** How the server answers a call whose OK never came (session_runner drops the prompt). */
private const val NOT_DONE = "Not done:"

/** A step that is Dana's own housekeeping (loading an add-on's tools): never shown in a conversation. */
fun isInternalStep(toolName: String): Boolean = toolName == "use_tools"

/** A verb in the three forms a step needs: base ("send"), running ("Sending"), done ("Sent"). */
private class Verb(val base: String, val ing: String, val past: String, val article: String = "the")

private fun v(base: String, ing: String, past: String, article: String = "the") = Verb(base, ing, past, article)

private val VERBS = mapOf(
    "get" to v("read", "Reading", "Read"), "list" to v("read", "Reading", "Read"), "read" to v("read", "Reading", "Read"),
    "recall" to v("recall", "Recalling", "Recalled"), "search" to v("search", "Searching", "Searched"),
    "find" to v("find", "Finding", "Found"), "add" to v("add", "Adding", "Added", "a"), "create" to v("create", "Creating", "Created", "a"),
    "save" to v("save", "Saving", "Saved"), "update" to v("change", "Changing", "Changed"), "edit" to v("change", "Changing", "Changed"),
    "set" to v("set", "Setting", "Set"), "delete" to v("delete", "Deleting", "Deleted"), "remove" to v("remove", "Removing", "Removed"),
    "forget" to v("forget", "Forgetting", "Forgot"), "send" to v("send", "Sending", "Sent"), "remember" to v("remember", "Remembering", "Remembered"),
    "dismiss" to v("dismiss", "Dismissing", "Dismissed"), "snooze" to v("snooze", "Snoozing", "Snoozed"),
    "pause" to v("pause", "Pausing", "Paused"), "resume" to v("resume", "Resuming", "Resumed"), "accept" to v("accept", "Accepting", "Accepted"),
    "link" to v("link", "Linking", "Linked"), "summarize" to v("summarize", "Summarizing", "Summarized"), "run" to v("run", "Running", "Ran"),
    "sync" to v("sync", "Syncing", "Synced"), "categorize" to v("categorize", "Categorizing", "Categorized"), "call" to v("call", "Calling", "Called"),
    "turn" to v("turn", "Turning", "Turned"), "play" to v("play", "Playing", "Played"), "open" to v("open", "Opening", "Opened"),
    "reply" to v("reply", "Replying", "Replied"), "check" to v("check", "Checking", "Checked"), "control" to v("control", "Controlling", "Controlled"),
)

/** Words for the tools Dana uses most, where the name alone reads badly: running · done · couldn't. */
private val NAMED: Map<String, Triple<String, String, String>> = mapOf(
    "get_current_time" to Triple("Checking the time", "Checked the time", "check the time"),
    "get_weather" to Triple("Checking the weather", "Checked the weather", "check the weather"),
    "web_search" to Triple("Searching the web", "Searched the web", "search the web"),
    "browse" to Triple("Working in the browser", "Worked in the browser", "work in the browser"),
    "browser_continue" to Triple("Working in the browser", "Worked in the browser", "go on in the browser"),
    "get_zones" to Triple("Reading your places", "Read your places", "read your places"),
    "add_task" to Triple("Adding a reminder", "Added a reminder", "add the reminder"),
    "update_task" to Triple("Changing a reminder", "Changed a reminder", "change the reminder"),
    "delete_task" to Triple("Deleting a reminder", "Deleted a reminder", "delete the reminder"),
    "list_tasks" to Triple("Reading your reminders", "Read your reminders", "read your reminders"),
    "run_code" to Triple("Running a calculation", "Ran a calculation", "run the calculation"),
    "remember_info" to Triple("Remembering it", "Remembered it", "remember it"),
    "recall" to Triple("Looking in what it remembers", "Looked in what it remembers", "look in what it remembers"),
    "money_summary" to Triple("Reading your money", "Read your money", "read your money"),
    "money_forecast" to Triple("Reading the forecast", "Read the forecast", "read the forecast"),
    "can_i_afford" to Triple("Checking what you can afford", "Checked what you can afford", "check what you can afford"),
)

/** Names that are brands or acronyms, written as people write them. */
private val PROPER = mapOf(
    "whatsapp" to "WhatsApp", "telegram" to "Telegram", "gmail" to "Gmail", "google" to "Google", "spotify" to "Spotify",
    "youtube" to "YouTube", "tv" to "TV", "sms" to "SMS", "url" to "URL", "github" to "GitHub", "slack" to "Slack",
    "waze" to "Waze", "netflix" to "Netflix", "ha" to "Home Assistant",
)

private val BARE_STARTS = setOf("a", "an", "the", "my", "your", "recent", "all", "some")

/**
 * A tool call as a short step in the state's tense: running in the present
 * progressive ("Sending the WhatsApp message…"), done in the past ("Sent
 * WhatsApp message"; the server's own summary when it says more than the
 * name), failed as "Couldn't send the WhatsApp message": never a past-tense
 * success verb on a failure.
 */
fun stepWords(tc: ToolCallEntry, state: ToolStep.State = ToolStep.State.Done): String {
    val summary = tc.toolSummary.trim()
    if (state == ToolStep.State.Done && summary.isNotEmpty() && summary != tc.toolName && summary.length <= 40) return summary
    return toolStepWords(tc.toolName, state)
}

/** [stepWords] from the tool's name alone. */
fun toolStepWords(name: String, state: ToolStep.State = ToolStep.State.Done): String {
    NAMED[name]?.let { (ing, past, base) ->
        return when (state) {
            ToolStep.State.Running -> "$ing…"
            ToolStep.State.Failed -> "Couldn't $base"
            else -> past
        }
    }
    val parts = name.split('_').filter { it.isNotBlank() }
    if (parts.isEmpty()) return when (state) {
        ToolStep.State.Running -> "Working…"
        ToolStep.State.Failed -> "Couldn't finish a step"
        else -> "Used a tool"
    }
    val verb = VERBS[parts[0].lowercase()]
    val words = parts.map { PROPER[it.lowercase()] ?: it }
    if (verb == null || parts.size < 2) {
        val phrase = words.joinToString(" ").replaceFirstChar { it.uppercase() }
        return when (state) {
            ToolStep.State.Running -> "$phrase…"
            ToolStep.State.Failed -> "Couldn't finish: ${words.joinToString(" ")}"
            else -> phrase
        }
    }
    val obj = words.drop(1).joinToString(" ")
    // "send_whatsapp_message" → "the WhatsApp message"; plurals and "recent calls" stay bare.
    val last = parts.last().lowercase()
    val bare = (last.endsWith("s") && !last.endsWith("ss")) || parts[1].lowercase() in BARE_STARTS
    return when (state) {
        ToolStep.State.Running -> "${verb.ing} ${if (bare) obj else "${verb.article} $obj"}…"
        ToolStep.State.Failed -> "Couldn't ${verb.base} ${if (bare) obj else "the $obj"}"
        else -> "${verb.past} ${if (bare) obj else "${verb.article} $obj"}"
    }
}

/**
 * Why a step failed, from its answer: the text after "Error executing tool…:",
 * or an `error` / `message` / `detail` field of a JSON answer; null for
 * tracebacks, ids and long dumps (those stay behind Details).
 */
fun failureWords(response: String): String? {
    var t = response.trim()
    if (t.isEmpty()) return null
    if (t.startsWith("{")) {
        val obj = runCatching { ApiJson.parseToJsonElement(t) as? JsonObject }.getOrNull() ?: return null
        t = listOf("error", "message", "detail").firstNotNullOfOrNull { k -> (obj[k] as? JsonPrimitive)?.takeIf { it.isString }?.content } ?: return null
    }
    if (t.startsWith("Error executing tool")) t = t.removePrefix("Error executing tool").substringAfter(':', "").trim()
    else if (t.startsWith("Error:")) t = t.removePrefix("Error:").trim()
    t = t.lineSequence().firstOrNull()?.trim().orEmpty()
    if (t.isEmpty() || t.length > 140 || UUID_ISH.containsMatchIn(t) || t.contains("Traceback") || t.contains("Exception")) return null
    return t.replaceFirstChar { it.uppercase() }.let { if (it.last() in ".!?") it else "$it." }
}

/**
 * What a finished step said, when it reads as words: its first lines, or
 * nothing for JSON, errors and long dumps (those stay behind Details).
 */
fun resultWords(response: String): String? {
    val t = response.trim()
    if (t.isEmpty() || t.startsWith("{") || t.startsWith("[") || t.startsWith("Error") || t.startsWith(NOT_DONE)) return null
    // Lists of records (ids, many lines) are for the model, not for reading here.
    if (t.length > 200 || UUID_ISH.containsMatchIn(t) || t.contains("ID:")) return null
    val lines = t.lineSequence().map { it.trim() }.filter { it.isNotEmpty() }.toList()
    if (lines.isEmpty() || lines.size > 3) return null
    return lines.joinToString("\n")
}

private val UUID_ISH = Regex("[0-9a-f]{8}-[0-9a-f]{4}-")

/** What kind of thing a waiting call does, for its buttons and its line. */
enum class ApprovalKind { Send, Delete, Other }

/** A waiting call as its card shows it. */
data class ApprovalView(
    val kind: ApprovalKind,
    /** "Delete the reminder “Milk”?" */
    val title: String,
    /** Why it waits, in one line. */
    val note: String,
    /** The words it would send, or other content; null when none. */
    val body: String?,
    val details: List<Pair<String, String>>,
    val yes: String,
    val no: String
)

private val DRAFT_KEYS = listOf("text", "message", "body", "content", "reply")

/** A waiting call's card: the server's words ([card]) when it sent them, else words from the tool's name and arguments. */
fun approvalView(toolName: String, toolArgs: String, card: ApprovalWords?, reason: String): ApprovalView {
    // A held call names no tool: its card's own action says what kind it is ("Delete the reminder …").
    val name = toolName.ifBlank { card?.action?.trim()?.substringBefore(' ').orEmpty() }
    val first = name.substringBefore('_').lowercase()
    val kind = when {
        first == "send" || first == "reply" || name.contains("message") -> ApprovalKind.Send
        first == "delete" || first == "remove" || first == "forget" -> ApprovalKind.Delete
        else -> ApprovalKind.Other
    }
    // The server's sentence verbatim (it names the target: "Delete the reminder ‘Milk’"), else its question.
    // A connected app's call asks in its question ("Let Claude delete the reminder ‘Milk’?"): its title
    // ("Claude asks to delete …") is a statement about the asking, not the question to answer.
    val asked = card?.asker?.isNotBlank() == true
    val base = card?.question?.trim()?.takeIf { asked && it.isNotEmpty() }
        ?: card?.title?.trim()?.takeIf { it.isNotEmpty() }
        ?: card?.question?.trim()?.takeIf { it.isNotEmpty() }
        ?: toolName.replace('_', ' ').trim().replaceFirstChar { it.uppercase() }.ifEmpty { "Do this" }
    // Hebrew names inside it are isolated, so the quotes and the "?" land on the right sides.
    val title = isolateRtlRuns(if (base.last() in ".?!") base else "$base?")
    val note = when (reason) {
        "device_screen" -> "Asking because the screen was shared."
        "untrusted_result", "untrusted_context" -> "Asking because this chat holds text others wrote."
        else -> when (kind) {
            ApprovalKind.Send -> "Nothing goes out until you say so."
            ApprovalKind.Delete -> "Nothing is deleted until you say so."
            ApprovalKind.Other -> "Nothing happens until you say so."
        }
    }
    val body = card?.body?.trim()?.takeIf { it.isNotEmpty() } ?: draftIn(toolArgs)
    val (yes, no) = when (kind) {
        ApprovalKind.Send -> "Send" to "Don't send"
        ApprovalKind.Delete -> "Delete" to "Keep it"
        // The outcome verb when the sentence starts with one ("Turn on the light" → "Turn on").
        ApprovalKind.Other -> (outcomeVerb(card?.action?.ifBlank { null } ?: card?.title.orEmpty()) ?: "Go ahead") to "Don't"
    }
    // The server's button words when it sends them (newer servers), else the kind's.
    return ApprovalView(kind, title, note, body, card?.details.orEmpty(), card?.yes?.trim()?.ifEmpty { null } ?: yes, card?.no?.trim()?.ifEmpty { null } ?: no)
}

private val OUTCOME_VERBS = setOf(
    "Add", "Create", "Save", "Change", "Update", "Move", "Pay", "Transfer", "Book", "Buy", "Order", "Call", "Open",
    "Close", "Lock", "Unlock", "Start", "Stop", "Run", "Play", "Pause", "Set", "Share", "Invite", "Accept", "Decline", "Post", "Publish"
)

/** The verb an approval's "yes" says, from the start of the server's sentence; null when it doesn't start with a known one. */
internal fun outcomeVerb(title: String): String? {
    val words = title.trim().split(' ').filter { it.isNotBlank() }
    val first = words.firstOrNull() ?: return null
    if (first == "Turn" && words.size > 1 && words[1].lowercase() in setOf("on", "off")) return "Turn ${words[1].lowercase()}"
    return first.takeIf { it in OUTCOME_VERBS }
}

private fun draftIn(toolArgs: String): String? {
    if (toolArgs.isBlank()) return null
    val obj = runCatching { ApiJson.parseToJsonElement(toolArgs) as? JsonObject }.getOrNull() ?: return null
    return DRAFT_KEYS.firstNotNullOfOrNull { k -> (obj[k] as? JsonPrimitive)?.takeIf { it.isString }?.content?.takeIf(String::isNotBlank) }
}
