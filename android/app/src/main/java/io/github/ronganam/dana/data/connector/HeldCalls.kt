package io.github.ronganam.dana.data.connector

import io.github.ronganam.dana.data.chat.ApprovalReading
import io.github.ronganam.dana.data.chat.ApprovalView
import io.github.ronganam.dana.data.chat.approvalView
import io.github.ronganam.dana.data.models.ApprovalWords
import io.github.ronganam.dana.data.network.ApiClient
import io.github.ronganam.dana.data.network.ApiClient.Companion.enc
import io.github.ronganam.dana.data.network.ApiException
import io.github.ronganam.dana.data.network.ApiJson
import io.github.ronganam.dana.data.network.OptString
import kotlinx.serialization.Serializable
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.put
import java.time.OffsetDateTime

/*
 * A connected app's held call (server docs/connector.md, "Held calls"; docs/now.md, "Held
 * calls"): another assistant asked to send, delete or act outside Dana, and Dana holds the call
 * until the user says yes or no. It is the approval card of Dana's own chat from a second
 * source, answered with `POST /api/connector/held/<id>`. Now carries them under `held`; the
 * follow-up push carries one with `held_id` (session `held-<id>`).
 */

/** One held call waiting for the user, as Now's `held` item gives it. */
data class HeldCall(
    /** The held call's own id (`ref.id`). */
    val id: String,
    /** "Claude · just now". */
    val source: String,
    val card: ApprovalWords,
    /** The connected app's name ("Claude"). */
    val app: String,
    /** The route that answers it (the item's `answer`). */
    val answer: String,
    /** When it expires unanswered (ISO with offset; null when the server sent none). */
    val expiresAt: String?,
) {
    /** The card as every approval surface draws it: the question naming the app and the target, the words, the buttons. */
    val view: ApprovalView get() = approvalView("", "", card, "")

    /** Epoch ms of [expiresAt]; null when there is none or it doesn't read. */
    val expiresAtMs: Long? get() = HeldCalls.epochMs(expiresAt)

    /** Past its expiry: not offered any more (the server would answer 409). */
    fun expired(nowMs: Long): Boolean = expiresAtMs?.let { it <= nowMs } == true
}

/** How a held call ended: `approved`, `failed`, `denied` or `expired`, with the start of the tool's [result]. */
data class HeldOutcome(
    val status: String,
    val result: String = "",
    /** It had been answered elsewhere (or expired) before this answer arrived (409). */
    val already: Boolean = false,
)

/**
 * The server would not take an approve and the call still waits (409): every connected app is
 * paused ([PAUSED]), or the approve came without the card's proof it was read ([READ_FIRST]: an
 * app build from before that rule). [detail] is the server's sentence, shown on the card.
 */
data class HeldRefusal(val error: String, val detail: String) {
    val paused: Boolean get() = error == PAUSED

    companion object {
        const val PAUSED = "paused"
        const val READ_FIRST = "read_first"
        private val KNOWN = setOf(PAUSED, READ_FIRST)

        /** The sentence while every app is paused and the server's own is not at hand (Now carries only the calls). */
        const val PAUSED_WORDS = "Every connected app is paused, so this can't be approved now. Turn them back on under Settings → Connected apps; until then it waits."

        /** A 409's body as a refusal; null when it is not one ("decided" is an outcome). */
        fun of(error: String?, detail: String?): HeldRefusal? = error?.takeIf { it in KNOWN }?.let {
            HeldRefusal(it, detail?.trim()?.takeIf { d -> d.isNotEmpty() } ?: if (it == PAUSED) PAUSED_WORDS else "Open the card and read it all to approve it.")
        }
    }
}

/** What an answer came to: how the call ended, or that it still waits and why. */
sealed interface HeldAnswer {
    data class Ended(val outcome: HeldOutcome) : HeldAnswer
    data class Refused(val refusal: HeldRefusal) : HeldAnswer
}

object HeldCalls {
    /** A push's session for held call [id] (server docs/live.md, "Follow-up push"). */
    const val SESSION_PREFIX = "held-"

    /** Whether [sessionId] is a held call's ("held-<id>"): it has no conversation; its place is Now. */
    fun isSession(sessionId: String?): Boolean = sessionId?.startsWith(SESSION_PREFIX) == true && sessionId.length > SESSION_PREFIX.length

    /** The route that answers held call [id]. */
    fun answerPath(id: String): String = "/api/connector/held/${enc(id)}"

    /** The calls still waiting at [nowMs] (expired ones are not offered), oldest first as the server sent them. */
    fun waiting(calls: List<HeldCall>, nowMs: Long): List<HeldCall> = calls.filter { !it.expired(nowMs) }

    /** The earliest expiry still ahead of [nowMs], to take the card away then. */
    fun nextExpiry(calls: List<HeldCall>, nowMs: Long): Long? = calls.mapNotNull { it.expiresAtMs }.filter { it > nowMs }.minOrNull()

    fun epochMs(iso: String?): Long? = iso?.takeIf { it.isNotBlank() }?.let { runCatching { OffsetDateTime.parse(it).toInstant().toEpochMilli() }.getOrNull() }

    /**
     * How it ended, in one sentence, as the server says it in the push and on Telegram
     * (`core/approval_text.outcome`): "Claude asked to delete the reminder ‘Milk’: done."
     */
    fun outcome(card: ApprovalWords, status: String): String {
        val action = (card.action.ifBlank { card.title }).trim().replaceFirstChar { it.lowercaseChar() }
        val asked = "${card.asker.trim().ifBlank { "An app" }} asked to $action"
        return when (status) {
            "approved" -> "$asked: done."
            "failed" -> "$asked, and it didn't work."
            "denied" -> "$asked: you said no, so I didn't."
            "expired" -> "$asked. Nobody answered in time, so I didn't."
            else -> "$asked."
        }
    }

    /**
     * The line under [outcome] on the card that replaces the question: the start of what the
     * tool said when it ran ("Sent to Gal."), or, answered elsewhere first, that it was.
     */
    fun outcomeNote(o: HeldOutcome): String? = when {
        o.status.isBlank() -> null
        o.already && o.status == "expired" -> "It expired before you answered."
        o.already -> "It was already answered."
        // Why it failed in words, as a chat step says it ("No task matches 't3'."), never a raw "Error: …".
        o.status == "failed" -> io.github.ronganam.dana.data.chat.failureWords(o.result)
        o.status == "approved" -> o.result.lineSequence().firstOrNull()?.trim()?.takeIf { it.isNotEmpty() }?.take(160)
        else -> null
    }
}

@Serializable
internal data class HeldAppWire(val id: OptString = null, val name: OptString = null)

@Serializable
internal data class HeldRefWire(val type: OptString = null, val id: OptString = null)

/** An item of Now's `held`. */
@Serializable
internal data class HeldItemWire(
    val id: OptString = null,
    val source: OptString = null,
    val title: OptString = null,
    val card: ApprovalWords? = null,
    val ref: HeldRefWire? = null,
    val app: HeldAppWire? = null,
    val answer: OptString = null,
    val expiresAt: OptString = null,
) {
    fun toModel(): HeldCall? {
        val heldId = ref?.takeIf { it.type == "held" }?.id ?: id?.removePrefix("held:")?.takeIf { it.isNotBlank() } ?: return null
        val words = (card ?: ApprovalWords()).let { c -> if (c.title.isBlank()) c.copy(title = title.orEmpty()) else c }
        if (words.title.isBlank() && words.question.isBlank()) return null
        val appName = app?.name ?: words.asker
        return HeldCall(
            id = heldId,
            source = source.orEmpty(),
            card = if (words.asker.isBlank() && appName.isNotBlank()) words.copy(asker = appName) else words,
            app = appName,
            answer = answer?.takeIf { it.startsWith("/") } ?: HeldCalls.answerPath(heldId),
            expiresAt = expiresAt,
        )
    }
}

/** The held call an answer returns (`{held}`, or a 409's `{error: "decided", held}`). */
@Serializable
private data class HeldStateWire(val status: String = "", val result: String = "")

@Serializable
private data class HeldAnswerWire(val held: HeldStateWire? = null, val error: OptString = null, val detail: OptString = null)

/** `GET /api/connector/held`: only whether the calls can be approved now is read here (Now carries the calls). */
@Serializable
private data class HeldListWire(val paused: Boolean = false)

/** Answering a held call (`POST /api/connector/held/<id>`; server docs/connector.md, "Routes"). */
class HeldApi(private val http: ApiClient) {

    /**
     * Approve the held call at [path] (its `answer`), with the card's proof it was read whole
     * ([read]: sent as `"read": true`). Only the approval card makes one, so nothing else can
     * approve: the car, the watch bridge and a notification have [deny] only.
     */
    suspend fun approve(path: String, read: ApprovalReading.Read): HeldAnswer =
        post(path, buildJsonObject { put("action", "approve"); read.into(this) }, approve = true)

    /** Deny the held call at [path]; it always works, also while every app is paused. */
    suspend fun deny(path: String): HeldOutcome =
        when (val a = post(path, buildJsonObject { put("action", "deny") }, approve = false)) {
            is HeldAnswer.Ended -> a.outcome
            // A deny is never refused; should a server do so, it is not denied.
            is HeldAnswer.Refused -> throw ApiException(409, a.refusal.detail)
        }

    /** Whether every connected app is paused (`GET /api/connector/held` `paused`); null when it can't be read. */
    suspend fun paused(): Boolean? {
        val r = http.result(http.request("/api/connector/held"))
        if (!r.ok) return null
        return parsePaused(r.json())
    }

    /**
     * A 409 is an answer too: answered elsewhere or expired ([HeldOutcome.already]), or refused and
     * still waiting ([HeldAnswer.Refused]: `paused`, `read_first`). Anything else that isn't 2xx
     * throws [ApiException], no connection [java.io.IOException].
     */
    private suspend fun post(path: String, body: JsonObject, approve: Boolean): HeldAnswer {
        val r = http.result(http.request(path) { post(ApiClient.jsonBody(body)) })
        if (r.code == 409) {
            val json = r.json()
            refusal(json)?.let { return HeldAnswer.Refused(it) }
            return HeldAnswer.Ended(parseAnswer(json, already = true) ?: HeldOutcome("", already = true))
        }
        if (!r.ok) throw ApiException(r.code, r.error.ifBlank { if (r.code == 404) "That isn't waiting any more" else "That didn't work (HTTP ${r.code})" })
        return HeldAnswer.Ended(parseAnswer(r.json(), already = false) ?: HeldOutcome(if (approve) "approved" else "denied"))
    }

    companion object {
        /** An answer's body (`{held}`): how the call ended; null without one. */
        fun parseAnswer(json: JsonObject, already: Boolean): HeldOutcome? =
            runCatching { ApiJson.decodeFromJsonElement(HeldAnswerWire.serializer(), json) }.getOrNull()?.held
                ?.takeIf { it.status.isNotBlank() }?.let { HeldOutcome(it.status, it.result, already) }

        /** A 409's refusal (`{error: "paused" | "read_first", detail}`): the call still waits; null for anything else. */
        fun refusal(json: JsonObject): HeldRefusal? =
            runCatching { ApiJson.decodeFromJsonElement(HeldAnswerWire.serializer(), json) }.getOrNull()?.let { HeldRefusal.of(it.error, it.detail) }

        /** `GET /api/connector/held`'s `paused`. */
        fun parsePaused(json: JsonObject): Boolean =
            runCatching { ApiJson.decodeFromJsonElement(HeldListWire.serializer(), json).paused }.getOrDefault(false)
    }
}
