package io.github.ronganam.dana.data.network

import io.github.ronganam.dana.data.models.BriefAbout
import io.github.ronganam.dana.data.models.BriefEvent
import io.github.ronganam.dana.data.models.BriefReminder
import io.github.ronganam.dana.data.models.BriefWeather
import io.github.ronganam.dana.data.models.Briefing
import io.github.ronganam.dana.data.models.MorningBriefing
import io.github.ronganam.dana.data.models.Person
import io.github.ronganam.dana.data.models.PersonCard
import io.github.ronganam.dana.data.models.PersonDetail
import io.github.ronganam.dana.data.models.PersonEvent
import io.github.ronganam.dana.data.models.PersonProposal
import io.github.ronganam.dana.data.models.PersonTask
import io.github.ronganam.dana.data.network.ApiClient.Companion.enc
import io.github.ronganam.dana.data.network.ApiClient.Companion.jsonBody
import kotlinx.serialization.Serializable
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.put

/** Changes to a person (`PUT /api/people/{id}`): null = leave as is. */
@Serializable
data class PersonChanges(
    val name: String? = null,
    val relation: String? = null,
    val notes: String? = null,
    val birthday: String? = null,
    val pinned: Boolean? = null,
    val hidden: Boolean? = null,
    val phones: List<String>? = null,
    val aliases: List<String>? = null
)

@Serializable
private data class PeopleWire(val people: LenientList<Person> = emptyList())

@Serializable
private data class ProposalWire(
    val id: String = "",
    val personId: String = "",
    val personName: OptString = null,
    val field: String = "",
    val value: OptString = null,
    val acceptedValue: OptString = null,
    val reason: OptString = null,
    val sources: TextList = emptyList(),
    val status: String = "pending",
    val createdAt: OptString = null,
    val resolvedAt: OptString = null
) {
    fun toModel(): PersonProposal? = id.takeIf { it.isNotBlank() && field.isNotBlank() }?.let {
        PersonProposal(id, personId, personName.orEmpty(), field, value.orEmpty(), acceptedValue, reason.orEmpty(), sources, status, createdAt, resolvedAt)
    }
}

@Serializable
private data class ProposalAnswer(val proposal: ProposalWire? = null, val undoId: OptString = null)

@Serializable
private data class ProposalList(val proposals: LenientList<ProposalWire> = emptyList())

@Serializable
private data class PersonDetailWire(
    val timeline: LenientList<PersonEvent> = emptyList(),
    val tasks: LenientList<PersonTask> = emptyList(),
    val suggestions: LenientList<PersonTask> = emptyList(),
    val briefStale: Boolean = false,
    val proposals: LenientList<ProposalWire> = emptyList()
)

/** A proposal after a change, and the undo id when the server registered one. */
data class ProposalResult(val proposal: PersonProposal?, val undoId: String?)

@Serializable
private data class LookupWire(val found: Boolean = false, val card: PersonCard? = null)

@Serializable
private data class BriefingEventWire(val time: String = "", val title: String = "")

@Serializable
private data class BriefingTaskWire(val overdue: Boolean = false)

@Serializable
private data class BriefingTasksWire(val due: LenientList<BriefingTaskWire> = emptyList())

@Serializable
private data class BriefingInboxWire(val needsYou: Int = 0)

@Serializable
private data class BriefingDataWire(
    val events: LenientList<BriefingEventWire> = emptyList(),
    val tasks: BriefingTasksWire? = null,
    val inbox: BriefingInboxWire? = null
)

/** A briefing from `GET /api/briefing/today` (`briefing`), the `briefing` push, or the widgets' copy. */
@Serializable
private data class BriefingWire(
    val date: String = "",
    val headline: String = "",
    val points: TextList = emptyList(),
    val nextEvent: OptString = null,
    val due: Int? = null,
    val needsYou: Int? = null,
    val deliveredAt: OptString = null,
    val data: BriefingDataWire? = null
) {
    fun toModel() = Briefing(
        date = date,
        headline = headline,
        points = points,
        nextEvent = nextEvent ?: data?.events?.firstOrNull()?.let { "${it.time} ${it.title}".trim() },
        due = due ?: data?.tasks?.due.orEmpty().count { !it.overdue },
        needsYou = needsYou ?: data?.inbox?.needsYou ?: 0,
        deliveredAt = deliveredAt
    )
}

@Serializable
private data class BriefingAnswer(val briefing: BriefingWire? = null)

// --- The Morning page's full read of a briefing (its `data`) ---

@Serializable
private data class MorningWeatherWire(
    val condition: String = "", val temperature: Double? = null, val unit: String = "",
    val high: Double? = null, val low: Double? = null, val rainChance: Double? = null
)

@Serializable
private data class MorningEventWire(val title: String = "", val time: String = "", val end: String = "", val location: String = "")

@Serializable
private data class MorningReminderWire(val id: String = "", val title: String = "", val time: String = "")

@Serializable
private data class MorningTasksWire(val remindersToday: LenientList<MorningReminderWire> = emptyList())

@Serializable
private data class MorningDataWire(
    val calendarOk: Boolean = true,
    val weather: MorningWeatherWire? = null,
    val events: LenientList<MorningEventWire> = emptyList(),
    val tasks: MorningTasksWire? = null,
    val ideas: LenientList<IdeaWire> = emptyList()
)

@Serializable
private data class MorningWire(
    val date: String = "",
    val headline: String = "",
    val points: TextList = emptyList(),
    val about: LenientList<BriefAbout> = emptyList(),
    val ideas: LenientList<IdeaWire> = emptyList(),
    val data: MorningDataWire? = null
) {
    fun toModel(): MorningBriefing {
        val d = data ?: MorningDataWire()
        val w = d.weather?.takeIf { it.condition.isNotBlank() || it.temperature != null }
        return MorningBriefing(
            date = date, headline = headline, points = points,
            about = points.indices.map { about.getOrNull(it) ?: BriefAbout() },
            ideas = ideas.ifEmpty { d.ideas }.mapNotNull { it.toModel() },
            weather = w?.let { BriefWeather(it.condition, it.temperature, it.unit, it.high, it.low, it.rainChance?.toInt()) },
            calendarOk = d.calendarOk,
            events = d.events.filter { it.title.isNotBlank() }.map { BriefEvent(it.title, it.time, it.end, it.location) },
            reminders = d.tasks?.remindersToday.orEmpty().filter { it.title.isNotBlank() }.map { BriefReminder(it.id, it.title, it.time) }
        )
    }
}

@Serializable
private data class MorningAnswer(val briefing: MorningWire? = null)

/** People, the caller card and the wake briefing (server docs/people.md). */
class PeopleApi(private val http: ApiClient) {

    suspend fun people(sort: String = "recent", query: String = ""): List<Person> =
        http.decode(PeopleWire.serializer(), http.text(http.request("/api/people?sort=${enc(sort)}&q=${enc(query)}"), "Failed to load people", "{}")).people

    suspend fun person(id: String): PersonDetail {
        val text = http.text(http.request("/api/people/${enc(id)}"), "Failed to load person", "{}")
        val w = http.decode(PersonDetailWire.serializer(), text)
        return PersonDetail(
            http.decode(Person.serializer(), text), w.timeline, w.tasks, w.suggestions.map { it.copy(dueDate = null) }, w.briefStale,
            w.proposals.mapNotNull { it.toModel() }
        )
    }

    /** Save a proposal as is, or the user's [value]; 400 (thrown) for an invalid birthday / email. */
    suspend fun acceptProposal(id: String, value: String? = null): ProposalResult =
        proposalResult(http.post("/api/people/proposals/${enc(id)}/accept", buildJsonObject { value?.let { put("value", it) } }, "Couldn't save it"))

    /** Not right: it stays listed as dismissed (with an undo). */
    suspend fun dismissProposal(id: String): ProposalResult =
        proposalResult(http.post("/api/people/proposals/${enc(id)}/dismiss", JsonObject(emptyMap()), "Couldn't dismiss it"))

    /** A dismissed proposal is pending again. */
    suspend fun restoreProposal(id: String): ProposalResult =
        proposalResult(http.post("/api/people/proposals/${enc(id)}/restore", JsonObject(emptyMap()), "Couldn't restore it"))

    private fun proposalResult(o: JsonObject): ProposalResult {
        val w = ApiJson.decodeFromJsonElement(ProposalAnswer.serializer(), o)
        return ProposalResult(w.proposal?.toModel(), w.undoId)
    }

    suspend fun update(id: String, changes: PersonChanges): Boolean =
        http.send(http.request("/api/people/${enc(id)}") { put(jsonBody(PersonChanges.serializer(), changes)) })

    suspend fun refreshBrief(id: String): Boolean =
        http.send(http.request("/api/people/${enc(id)}/brief") { post(jsonBody(JsonObject(emptyMap()))) })

    /** The incoming-call card for [phone], or null when the caller isn't known (no model call on the server). */
    suspend fun lookupCaller(phone: String): PersonCard? {
        val w = http.decode(LookupWire.serializer(), http.text(http.request("/api/people/lookup?phone=${enc(phone)}"), "Lookup failed", "{}"))
        return w.card?.takeIf { w.found }
    }

    /** Today's wake briefing; [generate] makes it now when there's none yet. */
    suspend fun briefingToday(generate: Boolean = false): Briefing? =
        http.decode(BriefingAnswer.serializer(),
            http.text(http.request("/api/briefing/today${if (generate) "?generate=1" else ""}"), "Failed to load the briefing", "{}")).briefing?.toModel()

    /**
     * Today's briefing read in full for the Morning page;
     * [generate] makes it now when there's none yet; [live] reads its sections again
     * (the words stay as written, what was dealt with since is marked). Null: none (yet), or no briefing for this user.
     */
    suspend fun briefingDay(generate: Boolean = false, live: Boolean = false): MorningBriefing? =
        briefingDayOf(http.text(
            http.request("/api/briefing/today${if (generate) "?generate=1" else if (live) "?live=1" else ""}"),
            "Failed to load the briefing", "{}"
        ))

    companion object {
        /** The proposals of a person's payload (`GET /api/people/{id}`) or of `GET /api/people/proposals`. */
        fun proposals(text: String): List<PersonProposal> {
            val root = ApiJson.parseToJsonElement(text.ifBlank { "{}" }) as? JsonObject ?: return emptyList()
            return ApiJson.decodeFromJsonElement(ProposalList.serializer(), root).proposals.mapNotNull { it.toModel() }
        }

        /** A briefing as the server or the widgets' copy holds it. */
        fun briefing(element: JsonObject): Briefing = ApiJson.decodeFromJsonElement(BriefingWire.serializer(), element).toModel()

        /** A briefing kept as text by [briefingText]. */
        fun briefing(text: String): Briefing? = runCatching { ApiJson.decodeFromString(BriefingWire.serializer(), text).toModel() }.getOrNull()

        /** `GET /api/briefing/today`'s answer read in full (null: no briefing). */
        fun briefingDayOf(text: String): MorningBriefing? =
            ApiJson.decodeFromString(MorningAnswer.serializer(), text.ifBlank { "{}" }).briefing?.toModel()

        fun briefingText(b: Briefing): String = ApiJson.encodeToString(Briefing.serializer(), b)

        /** A caller / meeting card as the server or the caller-card cache holds it. */
        fun card(element: JsonObject): PersonCard = ApiJson.decodeFromJsonElement(PersonCard.serializer(), element)

        fun cardJson(card: PersonCard): JsonObject = ApiJson.encodeToJsonElement(PersonCard.serializer(), card) as JsonObject
    }
}
