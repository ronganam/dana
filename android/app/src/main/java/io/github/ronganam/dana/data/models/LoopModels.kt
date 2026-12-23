package io.github.ronganam.dana.data.models

/**
 * An open loop (server docs/notifications.md → "Open loops"): something that
 * waits on the user ([direction] `waiting_on_me`) or that they wait for
 * (`waiting_on_them`). [state]: open | snoozed | done | dismissed.
 * [proposal]: the server thinks it may be done ("Noa wrote after this").
 */
data class Loop(
    val id: String,
    val direction: String,
    val state: String,
    /** notification | chat | missed_call | call */
    val source: String,
    val sourceId: String?,
    val who: String,
    val personId: String?,
    val app: String,
    val title: String,
    val detail: String,
    /** ISO date or time, null without one. */
    val deadline: String?,
    /** How many times it came up (a second missed call). */
    val count: Int,
    val proposal: String?,
    /** you | reply | call | expired | null */
    val closedBy: String?,
    val openedAt: String?,
    val closedAt: String?,
    val snoozedUntil: String?,
    /** The answer Dana prepared to it, while it can still be sent. */
    val draft: NowBlock.Draft? = null,
    /** The number to call back on, when the server knows one. */
    val phone: String? = null
) {
    val isOpen: Boolean get() = state == "open" || state == "snoozed"
    /** What its answer is sent as (`POST /api/now/act`, server docs/now.md). */
    val cardId: String get() = "loop:$id"
    val onMe: Boolean get() = direction == "waiting_on_me"
}

/** The views' counts (`counts` of `GET /api/loops`). */
data class LoopCounts(
    val waitingOnMe: Int = 0,
    val waitingOnThem: Int = 0,
    val proposals: Int = 0,
    val snoozed: Int = 0,
    val done: Int = 0,
    val dismissed: Int = 0
)

data class LoopPage(val loops: List<Loop>, val counts: LoopCounts)

/** `POST /api/loops/{id}/act` → the loop as it is now, the server's words and an undo id. */
data class LoopActResult(val loop: Loop?, val message: String, val undoId: String?)
