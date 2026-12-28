package io.github.ronganam.dana.data.network

import io.github.ronganam.dana.data.models.ActResult
import io.github.ronganam.dana.data.models.Idea
import io.github.ronganam.dana.data.models.IdeaCall
import io.github.ronganam.dana.data.models.IdeaLater
import io.github.ronganam.dana.data.models.IdeaReason
import io.github.ronganam.dana.data.models.IdeaStep
import io.github.ronganam.dana.data.models.IdeasAnswer
import io.github.ronganam.dana.data.models.LineIdeas
import kotlinx.serialization.SerialName
import kotlinx.serialization.Serializable
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.put

@Serializable
internal data class IdeaCallWire(val title: String = "", val bodyLabel: String = "", val body: String = "", val facts: LenientList<List<String>> = emptyList()) {
    fun toModel() = IdeaCall(title, bodyLabel, body, facts.filter { it.size == 2 }.map { it[0] to it[1] })
}

@Serializable
internal data class IdeaStepWire(
    val label: String = "", val button: OptString = null, val sends: Boolean = false, val text: OptString = null, val calls: LenientList<IdeaCallWire> = emptyList()
) {
    fun toModel() = IdeaStep(label, button ?: "Do it", sends, text?.takeIf { it.isNotBlank() }, calls.map { it.toModel() })
}

@Serializable
internal data class IdeaWire(
    val id: OptString = null,
    val kind: String = "other",
    val title: String = "",
    val why: String = "",
    val sources: TextList = emptyList(),
    val state: String = Idea.OPEN,
    @SerialName("new") val isNew: Boolean = false,
    val byText: OptString = null,
    val page: OptString = null,
    val steps: LenientList<IdeaStepWire> = emptyList(),
    val result: OptString = null,
    val laterText: OptString = null,
    val reason: OptString = null
) {
    fun toModel(): Idea? = id?.takeIf { title.isNotBlank() }?.let {
        Idea(it, kind, title, why, sources, state, isNew, byText.orEmpty(), page.orEmpty(), steps.map { s -> s.toModel() }, result.orEmpty(), laterText.orEmpty(), reason.orEmpty())
    }
}

@Serializable
internal data class IdeaLaterWire(val label: String = "", val until: String = "")

@Serializable
internal data class IdeaReasonWire(val reason: String = "", val label: String = "")

/** `line.ideas`, and the whole of `GET /api/ideas`. */
@Serializable
internal data class IdeasWire(
    val items: LenientList<IdeaWire> = emptyList(),
    val later: LenientList<IdeaLaterWire> = emptyList(),
    val reasons: LenientList<IdeaReasonWire> = emptyList(),
    val putOff: LenientList<IdeaWire> = emptyList(),
    val before: LenientList<IdeaWire> = emptyList(),
    val running: Boolean = false,
    val last: OptString = null
) {
    fun toModel(): LineIdeas {
        val shown = items.mapNotNull { it.toModel() }
        return LineIdeas(
            shown.size, shown.count { it.isNew }, shown,
            later.filter { it.label.isNotBlank() && it.until.isNotBlank() }.map { IdeaLater(it.label, it.until) },
            reasons.filter { it.reason.isNotBlank() && it.label.isNotBlank() }.map { IdeaReason(it.reason, it.label) }
        )
    }

    fun toAnswer() = IdeasAnswer(toModel(), putOff.mapNotNull { it.toModel() }, before.mapNotNull { it.toModel() }, running, last)
}

/** What Dana suggests (server docs/looks.md). */
class IdeasApi(private val http: ApiClient) {

    suspend fun all(): IdeasAnswer = parse(http.text(http.request("/api/ideas"), "Couldn't read what Dana suggests", "{}"))

    /** The user looked at them. */
    suspend fun seen(ids: Collection<String>) {
        http.post("/api/ideas/seen", buildJsonObject { put("ids", JsonArray(ids.map(::JsonPrimitive))) }, "Couldn't mark them as seen")
    }

    /** Go over everything now; it takes a few minutes ([IdeasAnswer.running]). */
    suspend fun lookNow() {
        http.post("/api/looks", JsonObject(emptyMap()), "Couldn't start")
    }

    /** `do {step, text?}`, `later {until}`, `no {reason?}` or `open`. Throws [ApiException] with the server's words. */
    suspend fun act(id: String, action: String, args: JsonObject = JsonObject(emptyMap())): ActResult =
        NotificationsApi.actResult(http.post("/api/now/act", buildJsonObject {
            put("id", Idea.PREFIX + id)
            put("action", action)
            put("args", args)
        }, "That didn't work"))

    companion object {
        fun parse(text: String): IdeasAnswer = ApiJson.decodeFromString(IdeasWire.serializer(), text.ifBlank { "{}" }).toAnswer()

        /** What a step is asked to do: [text] only when the user may change it; [surface]: where it was tapped. */
        fun doArgs(step: Int, text: String?, surface: String): JsonObject = buildJsonObject {
            put("step", step)
            text?.let { put("text", it) }
            put("surface", surface)
        }
    }
}
