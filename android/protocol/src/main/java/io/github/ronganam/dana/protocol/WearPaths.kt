package io.github.ronganam.dana.protocol

/**
 * Every Wearable Data Layer path the phone (:app) and the watch (:wear) use.
 * Both apps share one applicationId and signing key, so messages and data
 * items on these paths reach the other side (docs/wear.md, "Phone bridge").
 */
object WearPaths {
    // --- Data items ---

    /** Phone → watch: server, thread and cached tile data ([WearConfig]). */
    const val CONFIG = "/dana_config"
    /**
     * Phone → watch: the last [SNAPSHOT] as a data item ([DanaSnapshot]'s bytes). A message is lost while the
     * watch is out of reach; this one the Data Layer delivers when it is back.
     */
    const val SNAPSHOT_ITEM = "/dana_snapshot"
    /** Watch → phone: the watch app's version ([WearVersion]). */
    const val VERSION = "/dana/version"

    // --- Watch → phone requests; the phone answers on [response] of the same path ---

    /** The conversation list (always just the shared thread). */
    const val GET_SESSIONS = "/get_sessions"
    /** Older watch builds' name for [GET_SESSIONS]. */
    const val GET_RECENT_SESSIONS = "/get_recent_sessions"
    /** Every conversation, newest first, the shared one first (no payload; answered with [WearConversationList]). */
    const val GET_CONVERSATIONS = "/get_conversations"
    /** A conversation's recent messages and what it waits for ([WearConversationRef]; an older watch: the bare id → the thread). */
    const val GET_SESSION_DETAIL = "/get_session_detail"
    const val CREATE_SESSION = "/create_session"
    /** A typed or dictated message (JSON: message, session_id). */
    const val SEND_MESSAGE = "/send_message"
    /** Approve / deny the pending action. */
    const val APPROVE_ACTION = "/approve_action"
    /** Open reminders. */
    const val GET_TASKS = "/get_tasks"
    /** [TaskStatusRequest]; answered with [TaskActionReply]. */
    const val UPDATE_TASK_STATUS = "/update_task_status"
    /** [SnoozeRequest]; answered with [TaskActionReply]. */
    const val SNOOZE_TASK = "/snooze_task"
    /** Accept / dismiss a suggestion from the watch (JSON: id, action). */
    const val SUGGESTION_ACTION = "/suggestion_action"
    /** Tick / untick / add on the shopping list (JSON: action, id | text, list_id, ref). */
    const val SHOPPING_ACTION = "/shopping_action"
    /** Answer a live activity or an approval from the watch ([WatchAnswer]; answered with [WatchAnswerReply]). */
    const val WAITING_ACTION = "/waiting_action"
    /** Ask the phone for what is live and waiting now (no payload): it answers with a fresh [SNAPSHOT]. */
    const val GET_WAITING = "/get_waiting"
    /** A pairing code of kind `watch` for the watch to redeem itself ([WearPairRequest]; answered with [WearPairOffer]). */
    const val PAIR_WATCH = "/pair_watch"

    // --- Watch → phone push-to-talk audio, in arrival order ---

    const val VOICE_START = "/voice_start"
    const val VOICE_CHUNK = "/voice_chunk"
    const val VOICE_STOP = "/voice_stop"
    const val VOICE_CANCEL = "/voice_cancel"

    // --- Phone → watch replies ---

    private const val RESPONSE_PREFIX = "/response"

    /** Phone → watch: the server has a reminder action made on the watch ([ReminderTaken]). */
    const val REMINDER_TAKEN = "/wear/dana_reminder_taken"
    /** What the phone app advertises: the watch hears when it is back in reach. */
    const val PHONE_CAPABILITY = "dana_phone"

    /** Where the phone answers a request sent on [request]. */
    fun response(request: String): String = RESPONSE_PREFIX + request

    /** Replies (and live updates) to a voice turn. */
    const val RESPONSE_VOICE_STREAM = "$RESPONSE_PREFIX/voice_stream"
    /** A request failed on the phone (JSON: error). */
    const val RESPONSE_ERROR = "$RESPONSE_PREFIX/error"

    // --- Phone → watch pushes ---

    /** A card for the watch (JSON: kind, title, subtitle, lines, ref). */
    const val CARD = "/wear/dana_card"
    /** Drop the watch's card of a kind (JSON: kind). */
    const val CARD_CLEAR = "/wear/dana_card_clear"
    /** A request made on the watch waits for the owner's OK ([WatchApproval]): the watch buzzes and shows it. */
    const val APPROVAL_ASKED = "/wear/dana_approval"
    /** The phone's widget snapshot, trimmed for the tiles and complications. */
    const val SNAPSHOT = "/wear/dana_snapshot"
    /** A reminder rings: ring on the watch too ([ReminderAlarm]). */
    const val REMINDER_ALARM = "/wear/reminder_alarm"
    /** The reminder was handled on the phone: stop ringing ([ReminderHandled]). */
    const val REMINDER_HANDLED_ON_PHONE = "/wear/reminder_dismiss"
    /** A live activity's alert that must not be missed: buzz and show it ([WatchAlert]). */
    const val ALERT = "/wear/dana_alert"
    /** That alert was answered on the phone, or is over ([WatchAlert], only its id). */
    const val ALERT_DONE = "/wear/dana_alert_done"

    /** The way in is close: show the big button that opens it, or what became of it ([WatchGate]). */
    const val GATE = "/wear/dana_gate"
    /** The button's moment is over ([WatchGate], only its id). */
    const val GATE_DONE = "/wear/dana_gate_done"

    /** Something to answer with one press, or by talking about it ([WatchMoment]). */
    const val MOMENT = "/wear/dana_moment"
    /** It was answered elsewhere, or is over ([WatchMoment], only its id). */
    const val MOMENT_DONE = "/wear/dana_moment_done"

    // --- Watch → phone notices ---

    /** The gate button was pressed ([WatchGate], only its id): the phone opens it and says so on [GATE]. */
    const val GATE_OPEN = "/gate_open"

    /** The reminder was handled on the watch: stop ringing ([ReminderHandled]). */
    const val REMINDER_HANDLED_ON_WATCH = "/reminder_dismiss"
    /** "Got it" on the watch: the phone's alert stops too ([WatchAlert], only its id). */
    const val ALERT_HANDLED_ON_WATCH = "/live_alert_done"
}
