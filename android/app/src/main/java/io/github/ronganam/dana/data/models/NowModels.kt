package io.github.ronganam.dana.data.models

/*
 * Now, the Notifications screen and search (server docs/now.md). Parsed in
 * data/network/NowApi.kt. Every field the server may leave out is nullable
 * or has a default; unknown fields are ignored.
 */

/** `GET /api/now`. */
data class NowPayload(
    /** The server's local time (ISO with offset). */
    val now: String?,
    val lede: String?,
    val items: List<NowItem>,
    val quiet: List<QuietEntry>,
    val quietTotal: Int,
    val notifications: NowNotificationCounts,
    val daySlots: List<DaySlotInfo>,
    val calendarOk: Boolean,
    /** Dana's own setup checks (`setup`, newer servers): one "Dana needs setup" row at the end of Now. */
    val setup: List<NowItem> = emptyList(),
    /** What is on today without a time (`day.today`: all-day events, reminders due today): "Today" at the top of Next. */
    val dayToday: List<DaySlotItem> = emptyList(),
    /** The owner's pinned home controls (`home`, only with the `homeassistant` addon; null without it). */
    val home: HomeControls? = null,
    /**
     * A connected app's calls waiting for the user's OK (`held`, docs/now.md "Held calls"):
     * approval cards first among what needs the user, answered through their own route.
     */
    val held: List<io.github.ronganam.dana.data.connector.HeldCall> = emptyList(),
    /** The day as one line (`line`, docs/day.md); null from an older server: read it with `DayModel.line`. */
    val line: TodayLine? = null,
    /** The add-ons' short lines for the watch face (`glances`, docs/day.md "Glances"), soonest first. */
    val glances: List<NowGlance> = emptyList()
)

/** One of [NowPayload.glances]; [at] is an ISO time: it is shown until then. */
@kotlinx.serialization.Serializable
data class NowGlance(val source: String = "", val title: String = "", val text: String = "", val note: String = "", val icon: String = "", val at: String = "")

/** [people]: conversations waiting for an answer (the Messages badge); null from an older server. */
@kotlinx.serialization.Serializable
data class NowNotificationCounts(val total: Int = 0, val noise: Int = 0, val needsYou: Int = 0, val people: Int? = null)

/**
 * One row of the Now queue. [kind]: approval | notification | suggestion |
 * reminder | check (unknown kinds still render: source, title, why,
 * buttons). [id] goes back to `/api/now/act` as is.
 */
data class NowItem(
    val id: String,
    val kind: String,
    val source: String,
    val title: String,
    val why: String,
    val primary: NowAction?,
    val secondary: List<NowAction>,
    val schedulable: Boolean,
    val ref: NowRef?,
    val notification: NowNotification?,
    val blocks: List<NowBlock>,
    /**
     * An approval a connected app asks for (its card's `asker`, "Claude"; "" for Dana's own): it is
     * approved only on its card in the app, never from the car or the watch (server
     * docs/connector.md, "Approve only on the card").
     */
    val asker: String = "",
    /** The card of who waits: what is open, drawn by person (empty from a server before 10.26). */
    val loops: List<Loop> = emptyList()
)

/** `client = true`: the phone does it itself (`open`, `reply`) and never posts it. */
data class NowAction(
    val action: String,
    val label: String,
    /** The action's own args, sent back as they came. */
    val args: kotlinx.serialization.json.JsonObject = kotlinx.serialization.json.JsonObject(emptyMap()),
    val client: Boolean = false
)

/** What the item is about: `thread`, `call`, `notification`, `task`, `check`. */
data class NowRef(val type: String, val id: String)

/** A notification item's shade handle: reply / open / press buttons through the listener. */
data class NowNotification(
    val id: String,
    val key: String?,
    val packageName: String,
    val app: String?,
    val canReply: Boolean,
    val onPhone: Boolean,
    val actions: List<NowNotificationButton>,
    /** Whether Dana can suggest a reply: `auto` | `ask` | "", and the one there is. */
    val suggest: String = "",
    val draft: NowBlock.Draft? = null
)

data class NowNotificationButton(val title: String, val reply: Boolean)

/** Evidence rendered generically, in order. Unknown types parse to [Unknown] and draw nothing. */
sealed class NowBlock {
    abstract val label: String?

    data class Lines(override val label: String?, val lines: List<Line>) : NowBlock() {
        data class Line(val text: String, val who: String?, val hit: Boolean)
    }

    data class Chat(override val label: String?, val messages: List<Message>) : NowBlock() {
        data class Message(val text: String, val mine: Boolean, val who: String?)
    }

    data class Facts(override val label: String?, val items: List<String>) : NowBlock()
    data class Text(override val label: String?, val text: String) : NowBlock()

    data class Week(override val label: String?, val cells: List<Cell>) : NowBlock() {
        /** [ok] null = today, not known yet. */
        data class Cell(val label: String, val value: String, val ok: Boolean?)
    }

    /** Picking one changes the primary: its value goes as `args[key]`, its `action_label` on the button. */
    data class Choices(override val label: String?, val key: String, val options: List<Option>) : NowBlock() {
        data class Option(
            val label: String,
            /** The value (an object, a string, a number…), sent back as it came. */
            val value: kotlinx.serialization.json.JsonElement,
            val selected: Boolean,
            val actionLabel: String?,
            val message: String?
        )
    }

    /** The checked values go as a list in `args[key]` with the primary. */
    data class Checks(override val label: String?, val key: String, val options: List<Option>) : NowBlock() {
        /** An open loop with an answer Dana prepared: [detail] is their message, [draft] the answer, both drawn under it. */
        data class Option(
            val label: String, val value: kotlinx.serialization.json.JsonElement, val checked: Boolean,
            val detail: String? = null, val draft: Draft? = null
        )
    }

    /**
     * An answer Dana prepared to a message that waits on the user: [options] are
     * one text or two to choose from ("Yes" / "No"), the user edits it and sends
     * it to [to] in [app] (`send_draft`), or asks for another (`redraft`).
     * [missing]: what the text needs that Dana doesn't know ("the address").
     * [note]: what the user has on the day asked about, for their eyes only.
     */
    data class Draft(
        override val label: String?,
        val loopId: String,
        val to: String,
        val app: String,
        val options: List<Option>,
        val missing: List<String>,
        val madeAt: String?,
        val note: String = "",
        /** A reply to a notification no loop stands for ([loopId] is then blank): its own reply button sends it. */
        val notificationId: String = ""
    ) : NowBlock() {
        data class Option(val label: String, val text: String)

        /** What the user's edits are kept by. */
        val key: String get() = loopId.ifBlank { "notif:$notificationId" }
    }

    data class Unknown(val type: String, override val label: String?) : NowBlock()
}

/** A pending suggestion that never pops up ("N quieter suggestions"). */
data class QuietEntry(
    val id: String,
    val kind: String,
    val title: String,
    val source: String,
    val primary: NowAction?,
    val secondary: List<NowAction>,
    val ref: NowRef?
)

/**
 * `GET /api/now/hidden`: the cards the owner took off Now (snoozed,
 * scheduled, dismissed, ignored) and the kinds they see fewer of, newest
 * first; each can be brought back.
 */
data class NowHidden(val items: List<HiddenCard>, val fewer: List<FewerKind>) {
    val isEmpty: Boolean get() = items.isEmpty() && fewer.isEmpty()
}

/**
 * A hidden card as it was when it went: [reason] `snooze` | `schedule` |
 * `dismiss` | `ignore`; [until] when it comes back by itself (local ISO;
 * null = hidden for good).
 */
data class HiddenCard(
    val id: String,
    val kind: String,
    val title: String,
    val source: String,
    val reason: String,
    val until: String?,
    val hiddenAt: String?
)

/** "Fewer like this" on a kind: Now shows one card of it at a time until turned off. */
data class FewerKind(val kind: String, val label: String, val since: String?)

/** One cell of the server's day strip (`day.slots`): an hour ("19"), "home" or "wake". */
data class DaySlotInfo(val key: String, val label: String, val items: List<DaySlotItem>)

/** One thing on the day: [allDay] for an all-day event in `day.today`. */
data class DaySlotItem(val title: String, val kind: String, val time: String?, val taskId: String?, val eventId: String?, val allDay: Boolean = false)

/** What the server made of `send_draft` / `redraft` (a refusal for another reason is an `ApiException`). */
sealed interface DraftAnswer {
    /** Sent: the usual answer of an act. */
    data class Sent(val result: ActResult) : DraftAnswer
    /** Another text was written. */
    data class Written(val block: NowBlock.Draft) : DraftAnswer
    /** 409 `answered`: the user already answered, elsewhere. Nothing was sent. */
    data class Answered(val sentence: String) : DraftAnswer
    /** 409 `moved_on`: they wrote more since; [block] is a new text for it. Nothing was sent. */
    data class MovedOn(val sentence: String, val block: NowBlock.Draft?) : DraftAnswer
}

/** `POST /api/now/act` (and the clearing endpoints): what to show and how to undo it. */
data class ActResult(
    val message: String,
    val undoId: String?,
    /** Dismissed notifications: shade keys to cancel. */
    val cancelKeys: List<String> = emptyList(),
    /** Snoozed notifications: shade key → epoch ms to snooze until. */
    val snoozeKeys: Map<String, Long> = emptyMap(),
    val taskId: String? = null
)

// --- Notifications screen (`GET /api/notifications/overview`) -----------------------

data class NotificationsOverview(
    val counts: OverviewCounts,
    val apps: List<OverviewApp>,
    val quietApps: List<OverviewApp>,
    val ruleSuggestions: List<RuleSuggestion>,
    val summariesRefreshing: Boolean,
    /** Conversations kept quiet (a 1:1 sender or a group by its name). */
    val quietConversations: List<QuietConversation> = emptyList(),
    /** Busy conversations Dana offers to keep quiet ([RuleSuggestion.sender] set). */
    val conversationSuggestions: List<RuleSuggestion> = emptyList(),
    /** Kinds of alert Dana stopped (or the user turned back on). */
    val alertChoices: List<AlertChoice> = emptyList()
)

@kotlinx.serialization.Serializable
data class OverviewCounts(val total: Int = 0, val noise: Int = 0, val needsYou: Int = 0, val snoozed: Int = 0, val people: Int? = null)

/**
 * [rule] in the screen's words: `alert` (Always tell me), `normal` (Let Dana
 * decide), `quiet` (Keep quiet). [ruleAction] is the stored rule (alert |
 * important | mute | null).
 */
data class OverviewApp(
    val packageName: String,
    val app: String,
    val rule: String,
    val ruleAction: String?,
    val count: Int,
    val needsYou: Int,
    val noise: Int,
    val summary: List<String>,
    /** `ai` or `latest` (the newest notification as one line). */
    val summarySource: String?,
    val latestAt: String?
)

/**
 * Dana offers to keep an app ([sender] "") or one conversation of it quiet.
 * [cleared]: how many the user cleared (an app) or got (a conversation) in 30 days.
 */
data class RuleSuggestion(
    val packageName: String,
    val app: String,
    val action: String,
    val cleared: Int,
    val opened: Int,
    val reason: String,
    val sender: String = "",
    val isGroup: Boolean = false
)

// --- Search (`GET /api/search`) ---------------------------------------------------------

/** [kind]: reminder | call | person | note (projects as `project:<id>`) | notification | shopping. */
/** One search hit. [packageName] (notifications) and [projectId] (notes) say where it opens. */
data class SearchResult(
    val kind: String,
    val id: String,
    val title: String,
    val subtitle: String,
    val packageName: String? = null,
    val projectId: String? = null
)

// --- Notification choices (`GET /api/notifications/choices`, the overview's lists) ------

/** A conversation kept quiet: [sender] is a 1:1 sender or a group's name ("" = the whole app, in [NotificationChoices.quiet]). */
data class QuietConversation(val packageName: String, val app: String, val sender: String, val since: String?)

/**
 * A kind of alert (app + the triage's [category]): [state] `stopped` (Dana
 * stopped after [ignored] unopened alerts) or `alerting` (the user turned it
 * back on). [message] is the server's sentence.
 */
data class AlertChoice(
    val packageName: String,
    val app: String,
    val category: String,
    val state: String,
    val ignored: Int,
    val changedAt: String?,
    val message: String
)

/** The user's notification choices in one list: what is kept quiet, the alert kinds and Dana's offers. */
data class NotificationChoices(
    val quiet: List<QuietConversation> = emptyList(),
    val alerts: List<AlertChoice> = emptyList(),
    val offers: List<RuleSuggestion> = emptyList()
)
