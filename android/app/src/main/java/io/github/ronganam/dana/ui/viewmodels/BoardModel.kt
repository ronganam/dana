package io.github.ronganam.dana.ui.viewmodels

import io.github.ronganam.dana.data.models.PhoneNotification

/** The board's columns: Dana's sort (server `bucket`), in this order. */
enum class BoardColumn(val bucket: String, val title: String, val empty: String) {
    NEEDS_YOU("needs_you", "Needs you", "Nothing needs you."),
    CAN_WAIT("normal", "Can wait", "Nothing waiting."),
    NOISE("dismiss", "Noise", "No noise.");

    companion object {
        /** An unknown or missing bucket counts as Can wait (as on the server). */
        fun of(bucket: String?): BoardColumn = entries.firstOrNull { it.bucket == bucket } ?: CAN_WAIT
    }
}

/**
 * What the board changed before the server confirmed it: notifications
 * cleared or snoozed ([hidden]) and moved to another column ([moved], id →
 * bucket). [BoardModel.reconcile] drops each entry once a fetch shows it.
 */
data class BoardState(val hidden: Set<String> = emptySet(), val moved: Map<String, String> = emptyMap())

/** Three columns side by side, or one at a time under the column tabs. */
enum class BoardArrangement { COLUMNS, PAGER }

/** The Notifications board's pure logic: columns, optimistic changes, selection (tested). */
object BoardModel {

    /** A column needs at least this much width to stand beside the others. */
    const val MIN_COLUMN_DP = 240f
    const val GAP_DP = 12f

    fun arrangement(widthDp: Float): BoardArrangement =
        if (widthDp >= 3 * MIN_COLUMN_DP + 2 * GAP_DP) BoardArrangement.COLUMNS else BoardArrangement.PAGER

    /**
     * Every column (empty ones too), newest first; hidden and snoozed
     * notifications left out. A moved one carries its new bucket and the
     * priority the server gives it (Needs you raises a lower one to important,
     * the others lower important / urgent to normal).
     */
    fun columns(items: List<PhoneNotification>, state: BoardState): Map<BoardColumn, List<PhoneNotification>> {
        val shown = items.filter { it.id !in state.hidden && it.snoozedUntil == null }
            .map { n -> state.moved[n.id]?.let { b -> moved(n, b) } ?: n }
            .sortedByDescending { it.postedAt.orEmpty() }
        val grouped = shown.groupBy { BoardColumn.of(it.bucket) }
        return BoardColumn.entries.associateWith { grouped[it].orEmpty() }
    }

    /** [n] as the server leaves it after a move to [bucket]. */
    fun moved(n: PhoneNotification, bucket: String): PhoneNotification {
        val urgentish = n.priority == "urgent" || n.priority == "important"
        val priority = when {
            bucket == "needs_you" && !urgentish -> "important"
            bucket != "needs_you" && urgentish -> "normal"
            else -> n.priority
        }
        return n.copy(bucket = bucket, priority = priority)
    }

    fun hide(state: BoardState, ids: Collection<String>) = state.copy(hidden = state.hidden + ids)

    fun show(state: BoardState, ids: Collection<String>) = state.copy(hidden = state.hidden - ids.toSet())

    fun move(state: BoardState, ids: Collection<String>, bucket: String) = state.copy(moved = state.moved + ids.associateWith { bucket })

    fun unmove(state: BoardState, ids: Collection<String>) = state.copy(moved = state.moved - ids.toSet())

    /**
     * After a fetch: a hidden notification the server no longer lists is gone
     * for good; a move the server now shows (or whose notification is gone) is done.
     */
    fun reconcile(state: BoardState, fresh: List<PhoneNotification>): BoardState {
        val byId = fresh.associateBy { it.id }
        return BoardState(
            hidden = state.hidden.filterTo(mutableSetOf()) { it in byId },
            moved = state.moved.filter { (id, bucket) -> byId[id]?.let { it.bucket != bucket } ?: false }
        )
    }

    // --- Selection ---------------------------------------------------------------------------

    fun toggle(selection: Set<String>, id: String): Set<String> = if (id in selection) selection - id else selection + id

    /** A column's "Select all": selects them all, or, when they all are, unselects them. */
    fun selectAll(selection: Set<String>, ids: List<String>): Set<String> =
        if (ids.isNotEmpty() && selection.containsAll(ids)) selection - ids.toSet() else selection + ids

    /** Only what is still on the board stays selected. */
    fun prune(selection: Set<String>, columns: Map<BoardColumn, List<PhoneNotification>>): Set<String> {
        if (selection.isEmpty()) return selection
        val visible = columns.values.flatten().mapTo(mutableSetOf()) { it.id }
        return selection.filterTo(mutableSetOf()) { it in visible }
    }

    /** The selected notifications, in board order. */
    fun selected(selection: Set<String>, columns: Map<BoardColumn, List<PhoneNotification>>): List<PhoneNotification> =
        columns.values.flatten().filter { it.id in selection }

    // --- A card --------------------------------------------------------------------------------

    /** Who it is from: "sender · conversation" (the conversation only when it adds something), else the app. */
    fun who(n: PhoneNotification): String {
        val sender = n.sender?.trim()?.takeIf { it.isNotEmpty() }
        val conv = n.conversation?.trim()?.takeIf { it.isNotEmpty() && it != sender && it != n.title?.trim() }
        return listOfNotNull(sender, conv).joinToString(" · ").ifEmpty { n.appName }
    }

    /** The card's title: the notification's title, else the sender, else the app. */
    fun title(n: PhoneNotification): String =
        n.title?.trim()?.takeIf { it.isNotEmpty() } ?: n.sender?.trim()?.takeIf { it.isNotEmpty() } ?: n.appName

    /** Urgent and important get a dot. */
    fun flagged(n: PhoneNotification): Boolean = n.priority == "urgent" || n.priority == "important"

    /** The columns a card can be moved to (not its own). */
    fun moveTargets(current: BoardColumn): List<BoardColumn> = BoardColumn.entries.filter { it != current }

    /** "Cleared 3" / "Moved 2 to Noise". */
    fun countText(verb: String, n: Int, suffix: String = ""): String =
        (if (n == 1) "$verb 1" else "$verb $n") + suffix
}
