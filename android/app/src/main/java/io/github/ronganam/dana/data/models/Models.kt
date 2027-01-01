package io.github.ronganam.dana.data.models

import io.github.ronganam.dana.data.answerui.AnswerSurface
import io.github.ronganam.dana.data.network.LenientList
import io.github.ronganam.dana.data.network.OptString
import io.github.ronganam.dana.data.network.text
import kotlinx.serialization.SerialName
import kotlinx.serialization.Serializable
import kotlinx.serialization.json.JsonObject
import java.util.UUID

/** A task / reminder (`GET /api/tasks`). */
@Serializable
data class Task(
    val id: String = "",
    val title: String = "",
    val description: OptString = null,
    val priority: String = "medium",
    val dueDate: OptString = null,
    val status: String = "needs_action",
    val triggers: Triggers = Triggers(),
    val createdAt: OptString = null,
    val updatedAt: OptString = null,
    val groupId: OptString = null,
    val groupName: OptString = null,
    val groupEmoji: OptString = null,
    val groupColor: OptString = null,
    /** How many times it was snoozed (Now's snooze, `POST /api/tasks/{id}/snooze`). */
    val snoozeCount: Int = 0,
    /**
     * The group the server files an open reminder under (server
     * docs/tasks-and-triggers.md, "Moment groups"): late | on_waking | today |
     * places | later | none; null when finished, from an older server, or
     * changed on the phone since it was fetched.
     */
    val moment: OptString = null,
    /** Where the task came from / what it relates to (calls, chats…). */
    val links: LenientList<TaskLink> = emptyList(),
    /**
     * The connected app that wrote some of its text (server `added_by_app`; null for the user's
     * own): the editor says "Added by ‹app›" ([AppAuthorship]).
     */
    val addedByApp: OptString = null
)

/** A task ↔ item relation (`task_links`); call links carry the call's title/contact. */
@Serializable
data class TaskLink(
    val refType: String = "",
    val refId: String = "",
    val role: String = "",
    val title: OptString = null,
    val contact: OptString = null,
    val callTimestamp: OptString = null
)

@Serializable
data class TaskGroup(
    val id: String = "",
    val name: String = "",
    val emoji: String = "",
    val color: String = "",
    val description: OptString = null,
    val sortOrder: Int = 0,
    val taskCount: Int? = null
)

@Serializable
data class Memory(
    val key: String = "",
    val value: String = "",
    val category: String = "general",
    val updatedAt: OptString = null
)

/**
 * Represents a single tool call made by the assistant.
 * Embedded inside a ChatMessage when the server invokes a tool.
 */
data class ToolCallEntry(
    val toolName: String,
    val toolSummary: String,
    val parameters: String,        // Pretty-printed JSON string
    val response: String = "",     // Filled in after the tool completes
    val timestamp: Long = System.currentTimeMillis(),
    val requiresApproval: Boolean = false,
    val toolCallId: String = "",
    val toolArgs: String = "",     // Raw args for approval
    val isCollapsed: Boolean = false,
    val isRunning: Boolean = false,   // True while the tool is executing
    val isPreparing: Boolean = false, // Model decided to call it; arguments not final yet
    val succeeded: Boolean? = null,   // null = not finished, true/false = outcome
    val durationMs: Long? = null,
    /** Why it failed, in a sentence from the server (`error` with `ok: false`); empty otherwise. */
    val error: String = "",
    /**
     * Why it waits for approval: "device_screen" when it asks only because the
     * turn carries the shared phone screen (server `approval_required.reason`),
     * "" for the usual send / delete tools.
     */
    val approvalReason: String = "",
    /** A waiting call in words (server `approval_required.card`); null from an older server. */
    val approvalCard: ApprovalWords? = null
)

/**
 * What a tool call waiting for the user's OK will do, in words (server
 * `core/approval_text.py` `describe`, the same as Telegram's card and Now's):
 * "Delete the reminder “Milk”" / "Delete this reminder?", the content it
 * would send ([body]) and other details as label → value ([facts]).
 */
@Serializable
data class ApprovalWords(
    val title: String = "",
    val question: String = "",
    val bodyLabel: String = "",
    val body: String = "",
    val facts: LenientList<List<String>> = emptyList(),
    /** The buttons' words ("Send" / "Don't send"); empty from older servers. */
    val yes: String = "",
    val no: String = "",
    /**
     * A connected app's held call (server docs/connector.md, "Held calls"): the app that asks
     * ("Claude"; empty for Dana's own calls) and the card's own action ("Delete the reminder ‘Milk’").
     */
    val asker: String = "",
    val action: String = ""
) {
    /**
     * A connected app asks ([asker]): it is approved only on this card in the app, read whole, never
     * from a notification, a live activity, the watch or the car (server docs/connector.md,
     * "Approve only on the card"). Deny is offered everywhere.
     */
    val byApp: Boolean get() = asker.isNotBlank()

    /** [facts] as label → value, malformed and empty ones left out. */
    val details: List<Pair<String, String>> get() = facts.mapNotNull { f -> if (f.size >= 2 && f[1].isNotBlank()) f[0] to f[1] else null }
}

data class ChatMessage(
    val id: String = UUID.randomUUID().toString(),
    val sender: String,
    val message: String,
    val isUser: Boolean,
    val toolCall: ToolCallEntry? = null,
    val isThinking: Boolean = false,
    val images: List<String> = emptyList(),
    /** The model's streamed thought summary for this step (live only, not persisted). */
    val reasoning: String = "",
    /** True while reply text is still arriving for this bubble. */
    val isStreaming: Boolean = false,
    /** Status line under the typing indicator ("Fast · Thinking…"). */
    val thinkingLabel: String = "",
    /** When it was said (epoch ms; the shared thread's `ts`), null when unknown. */
    val timestamp: Long? = null,
    /** Which device it came from in the shared thread (`phone`, `watch`, `tablet`, `tv`, `mac`, `web`), "" when unknown. */
    val device: String = "",
    /** The reply came from a learned phrase (no model call). */
    val shortcut: Boolean = false,
    /**
     * A user message sent with the screen of the app under the power-button
     * sheet: that app's name ("" = no screen; "Screen" when unnamed). The
     * screenshot itself is in [images].
     */
    val screen: String = "",
    /** The thread's `seq` of a stored message (null for live bubbles and ordinary sessions). */
    val seq: Int? = null,
    /** How a user message was said: `spoken` or `typed` ("" when unknown). */
    val input: String = "",
    /** Where it was sent from (`app`, `overlay`, `call_card`, `widget`, `watch`, …; "" when unknown). */
    val surface: String = "",
    /**
     * A spoken message the server judged not meant for Dana: nothing ran.
     * Shown muted with "Run it anyway" (`POST /api/assistant/run_anyway` with [seq]).
     */
    val ignored: Boolean = false,
    /** Dana's line saying a run failed (live only): the thread offers "Try again" under it. */
    val failed: Boolean = false,
    /** Dana's answer with UI under the reply (server `docs/answer-ui.md`), null for text only. */
    val ui: AnswerSurface? = null
)

/** One entry of the server's chat model catalog (`GET /api/assistant/models`). */
data class ModelOption(
    val id: String,
    val label: String,
    val description: String,
    val showsReasoning: Boolean
)

data class SelectionOption(
    val label: String,
    val value: String
)

data class SelectionRequest(
    val prompt: String,
    val options: List<SelectionOption>,
    val multiple: Boolean = false,
    /**
     * The connected app it was asked for (server `asker`; "" for Dana's own): picked only on its
     * card, which shows it whole ([io.github.ronganam.dana.data.chat.ApprovalReading.Picked]),
     * never from the watch or the car (server docs/connector.md, "Picks and more steps").
     */
    val asker: String = "",
    /** The call that asks, named by its answer ("" from an older server). */
    val toolCallId: String = ""
) {
    val byApp: Boolean get() = asker.isNotBlank()
}

/**
 * The agent ran out of iteration budget mid-task. The user decides whether to
 * grant more steps or stop and refine the request.
 */
data class PendingExtension(
    val summary: String,
    /** This step limit's id, named by its answer ("" from an older server). */
    val toolCallId: String = ""
)

/** A calendar event from `GET /api/calendar/events` (start/end as the server sent them). */
data class CalendarEvent(
    val id: String,
    val title: String,
    val start: String?,
    val end: String?,
    val allDay: Boolean,
    val location: String? = null
)

/**
 * One of the user's zones (`GET /api/zones`): what the reminder editors show
 * ([name], [entityId]) and where it is, for the phone's geofences
 * (`data/signals/GeofenceDiff`).
 */
@Serializable
data class ZoneItem(
    val name: String = "",
    val entityId: String = "",
    val id: String = "",
    val latitude: Double? = null,
    val longitude: Double? = null,
    val radiusM: Double? = null,
    val isHome: Boolean = false
)

/** A call recording (`GET /api/calls`, and the call part of `GET /api/calls/{id}`). */
@Serializable
data class PhoneCall(
    val id: String = "",
    val filename: String = "",
    val caller: String = "Unknown",
    val receiver: String = "Me",
    val callTimestamp: String = "",
    val transcript: OptString = null,
    val summary: OptString = null,
    val title: OptString = null,
    val durationSeconds: Int = 0,
    /** processing | ready | failed */
    val status: String = "ready",
    @SerialName("label_details") val labels: LenientList<CallLabel> = emptyList(),
    /** low | normal | high — low (logistics, IVR) is hidden by default. */
    val importance: String = "normal",
    val direction: OptString = null,
    val phoneNumber: OptString = null,
    val audioAvailable: Boolean = true,
    val audioDeletedAt: OptString = null,
    val participants: LenientList<CallParticipant> = emptyList(),
    val keyFacts: LenientList<CallFact> = emptyList(),
    val securityAlert: OptString = null,
    val pendingSuggestions: Int = 0,
    val error: OptString = null,
    /** An open call only (`GET /api/calls/{id}`): what was said, turn by turn. */
    val turns: LenientList<CallTurn> = emptyList(),
    /** An open call only: the whole call as Markdown, to paste into another assistant. */
    val copyText: OptString = null,
    /** An open call only: its voices are not told apart yet, and analysing it again would. */
    val canNameSpeakers: Boolean = false
) {
    val audioDeleted: Boolean get() = audioDeletedAt != null
}

/** One turn of a call: [who] is `me`, `contact`, `other` (a voice of its own [name]), or empty for words nobody is named for. */
@Serializable
data class CallTurn(val who: String = "", val name: String = "", val text: String = "")

@Serializable
data class CallLabel(val id: String = "", val emoji: String = "", val name: String = "")

@Serializable
data class CallParticipant(val name: String = "", val role: String = "")

@Serializable
data class CallFact(val kind: String = "", val text: String = "")

/** The call a suggestion came from (as embedded in `GET /api/suggestions`). */
data class SuggestionSource(
    val callId: String,
    val title: String?,
    val contact: String?,
    val callTimestamp: String?,
    val labels: List<CallLabel>,
    /** The call's summary. */
    val text: String? = null
)

/**
 * A task / calendar event / security alert extracted from a call, waiting for
 * the user (`call_suggestions`). [payload] is the raw JSON the server stores;
 * the typed getters read it.
 */
data class CallSuggestion(
    val id: String,
    /** The call it came from. */
    val callId: String,
    /** task | event | alert */
    val kind: String,
    /** pending | accepted | dismissed */
    val status: String,
    val payload: JsonObject,
    val source: SuggestionSource?,
    val resultRef: String? = null
) {
    val title: String get() = payload.text("title")?.takeIf { it.isNotBlank() } ?: "Suggestion"
    val description: String? get() = payload.text("description")?.takeIf { it.isNotBlank() }
    val dueDate: String? get() = payload.text("due_date")?.takeIf { it.isNotBlank() }
    val priority: String get() = payload.text("priority")?.takeIf { it.isNotBlank() } ?: "medium"
    val group: String? get() = payload.text("group")?.takeIf { it.isNotBlank() }
    val triggers: Triggers get() = Triggers.of(payload["triggers"])
    val start: String? get() = payload.text("start")?.takeIf { it.isNotBlank() }
    val end: String? get() = payload.text("end")?.takeIf { it.isNotBlank() }
    val location: String? get() = payload.text("location")?.takeIf { it.isNotBlank() }
    val evidence: String? get() = payload.text("evidence")?.takeIf { it.isNotBlank() }
    val alertText: String? get() = payload.text("text")?.takeIf { it.isNotBlank() }
    /** Where Dana's proposed moment came from when it picked one: `due` (the due day) or `habit` (how the owner usually sets reminders). */
    val moment: String? get() = payload.text("moment")?.takeIf { it == "due" || it == "habit" }
    /** Another addon's kind (`entry_update`): the words of its one Apply button. */
    val actionLabel: String? get() = payload.text("action_label")?.takeIf { it.isNotBlank() }
    /** `task_update` (server addons/phone/known.py): the title of the open reminder this adds a detail to. */
    val taskTitle: String? get() = payload.text("task_title")?.takeIf { it.isNotBlank() }
    /** A kind Dana's own apps don't edit (not task / event / alert): Apply as proposed, or dismiss. */
    val isAddonKind: Boolean get() = kind !in setOf("task", "event", "alert")
}

/** Full call detail (`GET /api/calls/{id}`): the call plus its suggestions and linked tasks. */
data class CallDetail(
    val call: PhoneCall,
    val suggestions: List<CallSuggestion>,
    val tasks: List<LinkedTask>
)

@Serializable
data class LinkedTask(val id: String = "", val title: String = "", val status: String = "", val dueDate: OptString = null)

/**
 * What a chat was opened from (a call suggestion, a call or a task). The
 * server feeds it to the agent; the chat shows it as an attachment card with
 * one-tap prompts.
 */
data class ChatContext(
    val kind: String,
    val refId: String,
    val callId: String?,
    val emoji: String,
    val title: String,
    val subtitle: String,
    val quickPrompts: List<String>,
    val status: String? = null
)

/** A phone notification captured by [io.github.ronganam.dana.data.notifications.DanaNotificationListener] and triaged by the server. */
data class PhoneNotification(
    val id: String,
    /** The StatusBarNotification key (to cancel it in the shade). */
    val key: String?,
    val packageName: String,
    val appName: String,
    val title: String?,
    val text: String?,
    val sender: String?,
    val conversation: String?,
    val isGroup: Boolean,
    val postedAt: String?,
    /** active | dismissed | archived */
    val status: String,
    val removedReason: String?,
    /** pending | done | failed | skipped */
    val triageStatus: String,
    val category: String?,
    val categoryEmoji: String,
    /** urgent | important | normal | low | noise */
    val priority: String,
    /** needs_you | normal | dismiss */
    val bucket: String,
    val escalated: Boolean,
    /** Local ISO time it's snoozed until (null = not snoozed). */
    val snoozedUntil: String? = null,
    /** A WhatsApp voice note's transcript (shown under the row), null otherwise. */
    val transcript: String? = null
)

/** What the notification's page shows around it (`GET /api/notifications/{id}`): [why] it needs the user, the conversation's last messages, a reply. */
data class NotificationAround(
    val why: String?,
    val chat: List<NowBlock.Chat.Message>,
    /** `auto` | `ask` | "": whether Dana can suggest a reply. */
    val suggest: String,
    val draft: NowBlock.Draft?
)

@Serializable
data class NotificationCounts(
    val needsYou: Int = 0,
    val normal: Int = 0,
    val dismiss: Int = 0,
    val active: Int = 0,
    val snoozed: Int = 0,
    val pendingSuggestions: Int = 0,
    val untriaged: Int = 0
)

/** One AI summary (`GET /api/notifications/summaries`): an app's notifications or the whole Inbox. */
data class InboxSummary(
    val summary: String?,
    val count: Int,
    /** Short bullet points in the user's first language; older servers send only [summary]. */
    val points: List<String> = summary?.split('\n')?.filter { it.isNotBlank() }.orEmpty(),
    /** The notifications changed since it was written; a rewrite is on its way. */
    val stale: Boolean
)

data class InboxSummaries(
    /** The Inbox at a glance (null under 2 notifications). */
    val overall: InboxSummary? = null,
    /** By package; only apps with 2+ notifications. */
    val apps: Map<String, InboxSummary> = emptyMap(),
    val refreshing: Boolean = false
)

/** Per-app numbers for the rules screen (`GET /api/notifications/apps`). */
data class NotificationApp(
    val packageName: String,
    val appName: String,
    val total: Int,
    val opened: Int,
    val swiped: Int,
    val suggestedDismiss: Int,
    /** mute | important | null */
    val rule: String?
)
