package io.github.ronganam.dana.data.models

/**
 * One row of What Dana did (server docs/agent-actions.md → "What Dana did"):
 * an action Dana took on its own ([kind] `action`) or an approval (`approval`).
 * [outcome]: done | failed | asked | approved | denied | no_answer. [undo] only
 * while `POST /api/undo/{id}` can still use it.
 */
data class ActionLogEntry(
    val id: String,
    /** ISO time in the server's zone. */
    val at: String,
    val kind: String,
    val title: String,
    val why: ActionWhy,
    val outcome: String,
    val tool: String?,
    val detail: String?,
    val result: String?,
    /** Where an approval was answered: web | phone | telegram | live | … */
    val surface: String?,
    val answeredAt: String?,
    val undo: ActionUndo?
)

/** Why Dana did it: [kind] chat | watch | job | event | live | shortcut | agent | background. */
data class ActionWhy(val kind: String, val ref: String?, val label: String?)

data class ActionUndo(val id: String, val label: String)

/** A page of the log: newest first; [next] the cursor of the older page (null at the end). */
data class ActionLogPage(
    val entries: List<ActionLogEntry>,
    val next: String?,
    val retentionDays: Int,
    val canChangeRetention: Boolean
)
