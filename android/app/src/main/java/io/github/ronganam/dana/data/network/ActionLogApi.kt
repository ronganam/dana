package io.github.ronganam.dana.data.network

import io.github.ronganam.dana.data.models.ActionLogEntry
import io.github.ronganam.dana.data.models.ActionLogPage
import io.github.ronganam.dana.data.models.ActionUndo
import io.github.ronganam.dana.data.models.ActionWhy
import io.github.ronganam.dana.data.network.ApiClient.Companion.enc
import kotlinx.serialization.Serializable
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.put

@Serializable
private data class WhyWire(val kind: OptString = null, val ref: OptString = null, val label: OptString = null)

@Serializable
private data class UndoWire(val id: OptString = null, val label: OptString = null)

@Serializable
private data class EntryWire(
    val id: String = "",
    val at: String = "",
    val kind: String = "action",
    val title: OptString = null,
    val why: WhyWire? = null,
    val outcome: String = "",
    val tool: OptString = null,
    val detail: OptString = null,
    val result: OptString = null,
    val surface: OptString = null,
    val answeredAt: OptString = null,
    val undo: UndoWire? = null
) {
    fun toModel(): ActionLogEntry? = id.takeIf { it.isNotBlank() }?.let {
        ActionLogEntry(
            id = id, at = at, kind = kind, title = title ?: tool ?: "An action",
            why = ActionWhy(why?.kind ?: "background", why?.ref, why?.label), outcome = outcome,
            tool = tool, detail = detail, result = result, surface = surface, answeredAt = answeredAt,
            undo = undo?.id?.let { ActionUndo(it, undo.label.orEmpty()) }
        )
    }
}

@Serializable
private data class PageWire(
    val entries: LenientList<EntryWire> = emptyList(),
    val next: OptString = null,
    val retentionDays: Int = 180,
    val canChangeRetention: Boolean = false
)

@Serializable
private data class RetentionWire(val retentionDays: Int = 0)

/** What Dana did: the lasting log of its own actions and of every approval (server docs/agent-actions.md). */
class ActionLogApi(private val http: ApiClient) {

    /** One page, newest first. [kind] action | approval; [outcome] e.g. failed; [before] the previous page's `next`. */
    suspend fun log(kind: String? = null, why: String? = null, outcome: String? = null, q: String? = null, before: String? = null, limit: Int = 50): ActionLogPage {
        val qs = buildString {
            append("?limit=").append(limit)
            kind?.let { append("&kind=").append(enc(it)) }
            why?.let { append("&why=").append(enc(it)) }
            outcome?.let { append("&outcome=").append(enc(it)) }
            q?.takeIf { it.isNotBlank() }?.let { append("&q=").append(enc(it.trim())) }
            before?.let { append("&before=").append(enc(it)) }
        }
        return parse(http.text(http.request("/api/actions/log$qs"), "Couldn't load what Dana did", "{}"))
    }

    /** How long rows are kept (a user who may manage the server); returns the days now set. */
    suspend fun setRetention(days: Int): Int {
        val r = http.result(http.request("/api/actions/log/settings") { put(ApiClient.jsonBody(buildJsonObject { put("retention_days", days) })) })
        if (!r.ok) throw ApiException(r.code, r.error.ifBlank { "Couldn't change it (HTTP ${r.code})" })
        return ApiJson.decodeFromString(RetentionWire.serializer(), r.body.ifBlank { "{}" }).retentionDays
    }

    companion object {
        /** A `GET /api/actions/log` answer. */
        fun parse(text: String): ActionLogPage {
            val w = ApiJson.decodeFromString(PageWire.serializer(), text.ifBlank { "{}" })
            return ActionLogPage(w.entries.mapNotNull { it.toModel() }, w.next, w.retentionDays, w.canChangeRetention)
        }
    }
}
