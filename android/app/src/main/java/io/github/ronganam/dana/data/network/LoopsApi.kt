package io.github.ronganam.dana.data.network

import io.github.ronganam.dana.data.models.Loop
import io.github.ronganam.dana.data.models.LoopActResult
import io.github.ronganam.dana.data.models.LoopCounts
import io.github.ronganam.dana.data.models.LoopPage
import io.github.ronganam.dana.data.network.ApiClient.Companion.enc
import kotlinx.serialization.Serializable
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.put

@Serializable
internal data class LoopWire(
    val id: String = "",
    val direction: String = "",
    val state: String = "open",
    val source: String = "",
    val sourceId: OptString = null,
    val who: OptString = null,
    val personId: OptString = null,
    val app: OptString = null,
    val title: OptString = null,
    val detail: OptString = null,
    val deadline: OptString = null,
    val count: Int = 1,
    val proposal: OptString = null,
    val closedBy: OptString = null,
    val openedAt: OptString = null,
    val closedAt: OptString = null,
    val snoozedUntil: OptString = null,
    val draft: NowBlockWire? = null,
    val phone: OptString = null
) {
    fun toModel(): Loop? = id.takeIf { it.isNotBlank() }?.let {
        Loop(
            id = id, direction = direction, state = state, source = source, sourceId = sourceId, who = who.orEmpty(),
            personId = personId, app = app.orEmpty(), title = title ?: who.orEmpty(), detail = detail.orEmpty(),
            deadline = deadline, count = count.coerceAtLeast(1), proposal = proposal, closedBy = closedBy,
            openedAt = openedAt, closedAt = closedAt, snoozedUntil = snoozedUntil, draft = draft?.toDraft(), phone = phone
        )
    }
}

@Serializable
private data class LoopCountsWire(
    val waitingOnMe: Int = 0,
    val waitingOnThem: Int = 0,
    val proposals: Int = 0,
    val snoozed: Int = 0,
    val done: Int = 0,
    val dismissed: Int = 0
) {
    fun toModel() = LoopCounts(waitingOnMe, waitingOnThem, proposals, snoozed, done, dismissed)
}

@Serializable
private data class LoopListWire(val loops: LenientList<LoopWire> = emptyList(), val counts: LoopCountsWire = LoopCountsWire())

@Serializable
private data class LoopActWire(val loop: LoopWire? = null, val message: OptString = null, val undoId: OptString = null)

/** Open loops (server docs/notifications.md → "Open loops"; needs the `phone` addon). */
class LoopsApi(private val http: ApiClient) {

    /** [state]: open | snoozed | done | dismissed | all; [direction] waiting_on_me | waiting_on_them (open only). */
    suspend fun list(state: String, direction: String? = null, limit: Int = 200): LoopPage {
        val qs = "?state=${enc(state)}&limit=$limit" + (direction?.let { "&direction=${enc(it)}" } ?: "")
        return parse(http.text(http.request("/api/loops$qs"), "Couldn't load your loops", "{}"))
    }

    /** The open loops waiting on the user, as sent (the car keeps the text for a start without reception); read with [parse]. */
    suspend fun waitingText(): String = http.text(http.request("/api/loops?state=open&direction=waiting_on_me&limit=50"), "Couldn't load who waits for you", "{}")

    /** [action]: done | dismiss | snooze | restore | reopen | keep ([minutes] for snooze; tomorrow 08:00 without). */
    suspend fun act(id: String, action: String, minutes: Int? = null): LoopActResult {
        val body = buildJsonObject { put("action", action); minutes?.let { put("minutes", it) } }
        return parseAct(http.post("/api/loops/${enc(id)}/act", body, "That didn't work").toString())
    }

    companion object {
        /** A `GET /api/loops` answer. */
        fun parse(text: String): LoopPage {
            val w = ApiJson.decodeFromString(LoopListWire.serializer(), text.ifBlank { "{}" })
            return LoopPage(w.loops.mapNotNull { it.toModel() }, w.counts.toModel())
        }

        /** A `POST /api/loops/{id}/act` answer. */
        fun parseAct(text: String): LoopActResult {
            val w = ApiJson.decodeFromString(LoopActWire.serializer(), text.ifBlank { "{}" })
            return LoopActResult(w.loop?.toModel(), w.message ?: "Done", w.undoId)
        }
    }
}
