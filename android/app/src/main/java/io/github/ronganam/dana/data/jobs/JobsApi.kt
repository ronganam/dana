package io.github.ronganam.dana.data.jobs

import io.github.ronganam.dana.data.network.ApiClient
import io.github.ronganam.dana.data.network.ApiClient.Companion.enc
import io.github.ronganam.dana.data.network.ApiException
import io.github.ronganam.dana.data.network.ApiJson
import io.github.ronganam.dana.data.network.LenientList
import io.github.ronganam.dana.data.network.JsonText
import io.github.ronganam.dana.data.network.OptString
import io.github.ronganam.dana.data.network.TextList
import io.github.ronganam.dana.data.network.text
import kotlinx.serialization.Serializable
import kotlinx.serialization.json.JsonElement
import kotlinx.serialization.json.JsonNull
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.buildJsonArray
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.put

/**
 * A request the server turned down with a reason (409): `too_many` (30
 * active jobs), `gone` (the prompt was answered elsewhere), `busy` (a run is
 * going on), `active` (delete an active job).
 */
class JobRefused(val code: Int, val reason: String) : Exception(reason)

/**
 * The jobs add-on's routes (server `addons/jobs/`, docs/jobs.md "Routes").
 * Each call throws [ApiException] (403 `not_connected`, 404 gone),
 * [JobRefused] for a 409, or [java.io.IOException] when unreachable.
 */
class JobsApi(private val http: ApiClient) {

    /** `GET /api/jobs`. */
    suspend fun list(): JobsList = parseList(call("GET", "/api/jobs", "Couldn't load your jobs"))

    /** `GET /api/jobs/{id}`. */
    suspend fun get(id: String): Job = job(call("GET", "/api/jobs/${enc(id)}", "Couldn't load the job"))

    /** `POST /api/jobs {request, due?}`: a job from the user's own words. */
    suspend fun create(request: String, due: String?): Job = job(call("POST", "/api/jobs", "Couldn't start the job", buildJsonObject {
        put("request", request)
        put("due", due?.let(::JsonPrimitive) ?: JsonNull)
    }))

    /** `PATCH /api/jobs/{id}`: only what is given changes; [clearDue] sends `due: null`. */
    suspend fun edit(id: String, title: String? = null, goal: String? = null, due: String? = null, clearDue: Boolean = false): Job =
        job(call("PATCH", "/api/jobs/${enc(id)}", "Couldn't change the job", buildJsonObject {
            title?.let { put("title", it) }
            goal?.let { put("goal", it) }
            if (due != null) put("due", due) else if (clearDue) put("due", JsonNull)
        }))

    /** `POST /api/jobs/{id}/tell {text}`: a `you` line and a wake; the run that started (null when queued). */
    suspend fun tell(id: String, text: String): JobRun =
        run(call("POST", "/api/jobs/${enc(id)}/tell", "Couldn't tell Dana", buildJsonObject { put("text", text) }))

    /** `POST /api/jobs/{id}/answer`: approve / deny the open approval, or select among its options. */
    suspend fun answer(id: String, action: String, callId: String, selected: List<String>? = null): JobRun =
        run(call("POST", "/api/jobs/${enc(id)}/answer", "Couldn't answer", buildJsonObject {
            put("action", action)
            put("call_id", callId)
            if (selected != null) put("selected", buildJsonArray { selected.forEach { add(JsonPrimitive(it)) } })
        }))

    /** `POST /api/jobs/{id}/act {action}`: `done`, `stop`, `reopen`, `check_now`. */
    suspend fun act(id: String, action: String): JobActed {
        val r = call("POST", "/api/jobs/${enc(id)}/act", "That didn't work", buildJsonObject { put("action", action) })
        return JobActed(job(r), (r["undo_id"] as? JsonPrimitive)?.takeIf { it !is JsonNull }?.content?.ifBlank { null })
    }

    /** `POST /api/jobs/offers {resume}`: the pause of Dana's offers ends. */
    suspend fun resumeOffers(): JobOffers = offers(buildJsonObject { put("resume", true) })

    /** `POST /api/jobs/offers {again}`: she may offer a declined task again. */
    suspend fun offerAgain(offerId: String): JobOffers = offers(buildJsonObject { put("again", offerId) })

    private suspend fun offers(body: JsonObject): JobOffers =
        parseOffers(call("POST", "/api/jobs/offers", "Couldn't change the offers", body)["offers"])

    /** `DELETE /api/jobs/{id}` (a closed job). */
    suspend fun delete(id: String) {
        call("DELETE", "/api/jobs/${enc(id)}", "Couldn't delete the job")
    }

    /** `DELETE /api/jobs/{id}/waits/{waitId}`. */
    suspend fun cancelWait(id: String, waitId: String) {
        call("DELETE", "/api/jobs/${enc(id)}/waits/${enc(waitId)}", "Couldn't stop waiting")
    }

    private suspend fun call(method: String, path: String, failure: String, body: JsonElement? = null): JsonObject {
        val r = http.call(method, path, body)
        if (r.ok) return r.json()
        if (r.code == 409) throw JobRefused(r.code, r.json().text("code").orEmpty().ifBlank { r.error })  // {"error": words, "code": reason}
        throw ApiException(r.code, r.error.ifBlank { "$failure (HTTP ${r.code})" })
    }

    private fun job(json: JsonObject): Job = parseJob(json["job"]) ?: throw ApiException(500, "The server sent no job")

    private fun run(json: JsonObject): JobRun = JobRun(
        job(json),
        (json["run_id"] as? JsonPrimitive)?.takeIf { it !is JsonNull }?.content?.ifBlank { null },
        (json["session_id"] as? JsonPrimitive)?.takeIf { it !is JsonNull }?.content?.ifBlank { null },
    )

    companion object {
        /** `GET /api/jobs`'s answer. */
        fun parseList(json: JsonElement?): JobsList =
            (json as? JsonObject)?.let { runCatching { ApiJson.decodeFromJsonElement(ListWire.serializer(), it).toModel() }.getOrNull() } ?: JobsList.EMPTY

        /** The `offers` of the list and of `POST /api/jobs/offers`; off when there are none. */
        fun parseOffers(json: JsonElement?): JobOffers =
            (json as? JsonObject)?.let { runCatching { ApiJson.decodeFromJsonElement(OffersWire.serializer(), it).toModel() }.getOrNull() } ?: JobOffers()

        /** One `JobCard`; null when it has no id. */
        fun parseCard(json: JsonElement?): JobCard? =
            (json as? JsonObject)?.let { runCatching { ApiJson.decodeFromJsonElement(CardWire.serializer(), it).toModel() }.getOrNull() }

        /** One `Job` (a card plus its detail); null when it has no id. */
        fun parseJob(json: JsonElement?): Job? =
            (json as? JsonObject)?.let { runCatching { ApiJson.decodeFromJsonElement(JobWire.serializer(), it).toModel() }.getOrNull() }

        /** A job's open prompt (`pending`); null when none. */
        fun parsePending(json: JsonElement?): JobPending? =
            (json as? JsonObject)?.let { runCatching { ApiJson.decodeFromJsonElement(PendingWire.serializer(), it).toModel() }.getOrNull() }
    }
}

// --- Wire shapes (docs/jobs.md, "JobCard", "Job") ----------------------------------------

@Serializable
private data class ChipWire(val label: String = "", val tone: String = "")

@Serializable
private data class NextWire(val text: String = "", val `when`: OptString = null, val whenLabel: String = "")

@Serializable
private data class CardWire(
    val id: OptString = null,
    val title: String = "",
    val state: String = "",
    val status: String = "active",
    val chip: ChipWire = ChipWire(),
    val waitingOn: String = "",
    val ask: String = "",
    val running: Boolean = false,
    val next: NextWire? = null,
    val due: OptString = null,
    val dueLabel: String = "",
    val outcome: String = "",
    val closedAt: OptString = null,
    val closedLabel: String = "",
    val updatedAt: String = "",
    val open: String = "",
) {
    fun toModel(): JobCard? = id?.let {
        JobCard(
            it, title, state, status, JobChip(chip.label, chip.tone), waitingOn, ask, running,
            next?.takeIf { n -> n.text.isNotBlank() }?.let { n -> JobNext(n.text, n.`when`, n.whenLabel) },
            due, dueLabel, outcome, closedAt, closedLabel, updatedAt, open.ifBlank { "/jobs/$it" }
        )
    }
}

@Serializable
private data class CheckWire(val at: String = "", val atLabel: String = "", val why: String = "")

@Serializable
private data class WaitWire(
    val id: OptString = null,
    val condition: String = "",
    val until: OptString = null,
    val untilLabel: String = "",
    val status: String = "waiting",
    val open: String = "",
) {
    fun toModel(): JobWait? = id?.let { JobWait(it, condition, until, untilLabel, status, open) }
}

@Serializable
private data class ApprovalCardWire(
    val title: String = "",
    val question: String = "",
    val bodyLabel: String = "",
    val body: String = "",
    val facts: LenientList<TextList> = emptyList(),
    val lines: TextList = emptyList(),
    val yes: String = "",
    val no: String = "",
) {
    fun toModel() = JobApprovalCard(
        title, question, bodyLabel, body,
        facts.mapNotNull { f -> if (f.size >= 2) f[0] to f[1] else null },
        lines, yes, no
    )
}

@Serializable
private data class PendingWire(
    val kind: String = "",
    val callId: String = "",
    val question: String = "",
    val card: ApprovalCardWire? = null,
    val options: TextList = emptyList(),
    val multiple: Boolean = false,
) {
    fun toModel(): JobPending? = if (kind.isBlank() || callId.isBlank()) null
    else JobPending(kind, callId, question, card?.toModel(), options, multiple)
}

@Serializable
private data class StepWire(
    val id: String = "",
    val at: String = "",
    val atLabel: String = "",
    val kind: String = "note",
    val text: String = "",
    val detail: String = "",
    val outcome: String = "",
    val undoId: OptString = null,
) {
    fun toModel() = JobStep(id, at, atLabel, kind, text, detail, outcome, undoId)
}

@Serializable
private data class JobWire(
    val id: OptString = null,
    val title: String = "",
    val state: String = "",
    val status: String = "active",
    val chip: ChipWire = ChipWire(),
    val waitingOn: String = "",
    val ask: String = "",
    val running: Boolean = false,
    val next: NextWire? = null,
    val due: OptString = null,
    val dueLabel: String = "",
    val outcome: String = "",
    val closedAt: OptString = null,
    val closedLabel: String = "",
    val updatedAt: String = "",
    val open: String = "",
    val goal: String = "",
    val sessionId: String = "",
    val createdAt: String = "",
    val check: CheckWire? = null,
    val waits: LenientList<WaitWire> = emptyList(),
    val pending: PendingWire? = null,
    val timeline: LenientList<StepWire> = emptyList(),
) {
    fun toModel(): Job? {
        val card = CardWire(id, title, state, status, chip, waitingOn, ask, running, next, due, dueLabel, outcome, closedAt, closedLabel, updatedAt, open)
            .toModel() ?: return null
        return Job(
            card, goal, sessionId.ifBlank { "job-${card.id}" }, createdAt,
            check?.takeIf { it.at.isNotBlank() || it.atLabel.isNotBlank() }?.let { JobCheck(it.at, it.atLabel, it.why) },
            waits.mapNotNull { it.toModel() },
            pending?.toModel(),
            timeline.map { it.toModel() }
        )
    }
}

@Serializable
private data class CountsWire(val active: Int = 0, val needsYou: Int = 0)

@Serializable
private data class DeclinedWire(val id: JsonText = null, val title: String = "")

@Serializable
private data class OffersWire(val on: Boolean = false, val pausedUntil: OptString = null, val declined: LenientList<DeclinedWire> = emptyList()) {
    fun toModel() = JobOffers(on, pausedUntil, declined.mapNotNull { d -> d.id?.takeIf { d.title.isNotBlank() }?.let { DeclinedOffer(it, d.title) } })
}

@Serializable
private data class ListWire(
    val jobs: LenientList<CardWire> = emptyList(),
    val closed: LenientList<CardWire> = emptyList(),
    val counts: CountsWire? = null,
    val offers: OffersWire? = null,
) {
    fun toModel(): JobsList {
        val active = jobs.mapNotNull { it.toModel() }
        val c = counts ?: CountsWire(active.size, active.count { it.chip.kind == JobTone.NEEDS })
        return JobsList(active, closed.mapNotNull { it.toModel() }, JobCounts(c.active, c.needsYou), offers?.toModel() ?: JobOffers())
    }
}
