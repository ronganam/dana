package io.github.ronganam.dana.data.network

import io.github.ronganam.dana.data.models.BriefAbout
import io.github.ronganam.dana.data.models.BriefBill
import io.github.ronganam.dana.data.models.BriefBirthday
import io.github.ronganam.dana.data.models.BriefEvent
import io.github.ronganam.dana.data.models.BriefJob
import io.github.ronganam.dana.data.models.BriefLoop
import io.github.ronganam.dana.data.models.BriefReachOut
import io.github.ronganam.dana.data.models.BriefReminder
import io.github.ronganam.dana.data.models.BriefTask
import io.github.ronganam.dana.data.models.BriefUnusual
import io.github.ronganam.dana.data.models.BriefWeather
import io.github.ronganam.dana.data.models.Briefing
import io.github.ronganam.dana.data.models.MorningBriefing
import io.github.ronganam.dana.data.models.Person
import io.github.ronganam.dana.data.models.PersonCard
import io.github.ronganam.dana.data.models.PersonDetail
import io.github.ronganam.dana.data.models.PersonEvent
import io.github.ronganam.dana.data.models.PersonProposal
import io.github.ronganam.dana.data.models.PersonTask
import io.github.ronganam.dana.data.models.ReviewItem
import io.github.ronganam.dana.data.models.ReviewResult
import io.github.ronganam.dana.data.models.WeeklyReview
import io.github.ronganam.dana.data.network.ApiClient.Companion.enc
import io.github.ronganam.dana.data.network.ApiClient.Companion.jsonBody
import kotlinx.serialization.Serializable
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.addJsonObject
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.put
import kotlinx.serialization.json.putJsonArray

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
private data class MorningTaskWire(val id: String = "", val title: String = "", val dueDate: OptString = null, val overdue: Boolean = false)

@Serializable
private data class MorningReminderWire(val id: String = "", val title: String = "", val time: String = "")

@Serializable
private data class MorningTasksWire(val due: LenientList<MorningTaskWire> = emptyList(), val remindersToday: LenientList<MorningReminderWire> = emptyList(), val highPriority: LenientList<MorningTaskWire> = emptyList())

@Serializable
private data class MorningInboxWire(val needsYou: Int = 0, val active: Int = 0, val points: TextList = emptyList())

@Serializable
private data class MorningLoopWire(val id: String = "", val title: String = "", val who: String = "", val direction: String = "", val deadline: OptString = null)

@Serializable
private data class MorningLoopsWire(val waitingOnMe: Int = 0, val waitingOnThem: Int = 0, val top: LenientList<MorningLoopWire> = emptyList())

@Serializable
private data class MorningSuggestionsWire(val count: Int = 0, val top: TextList = emptyList())

@Serializable
private data class MorningBirthdayWire(val id: String = "", val name: String = "", val inDays: Int = 0)

@Serializable
private data class MorningReachWire(val id: String = "", val name: String = "", val daysSince: Int? = null, val typicalGapDays: Int? = null)

@Serializable
private data class MorningPeopleWire(val birthdays: LenientList<MorningBirthdayWire> = emptyList(), val reachOut: LenientList<MorningReachWire> = emptyList())

@Serializable
private data class MorningBillWire(val label: String = "", val amount: Long = 0, val estimated: Boolean = false)

@Serializable
private data class MorningUnusualWire(val transactionId: String = "", val title: String = "", val why: String = "")

@Serializable
private data class MorningMoneyWire(val due: LenientList<MorningBillWire> = emptyList(), val unusual: LenientList<MorningUnusualWire> = emptyList())

@Serializable
private data class MorningFiredWire(val title: String = "", val times: Int = 1)

@Serializable
private data class MorningWatchesWire(val fired: LenientList<MorningFiredWire> = emptyList(), val waiting: TextList = emptyList(), val endingToday: TextList = emptyList())

@Serializable
private data class MorningJobWire(val id: String = "", val title: String = "", val ask: OptString = null)

@Serializable
private data class MorningJobsWire(val needYou: LenientList<MorningJobWire> = emptyList())

@Serializable
private data class MorningCallWire(val title: String = "")

@Serializable
private data class MorningCallsWire(val today: LenientList<MorningCallWire> = emptyList())

@Serializable
private data class MorningDataWire(
    val weekday: String = "",
    val forDate: String = "",
    val calendarOk: Boolean = true,
    val weather: MorningWeatherWire? = null,
    val events: LenientList<MorningEventWire> = emptyList(),
    val tasks: MorningTasksWire? = null,
    val inbox: MorningInboxWire? = null,
    val loops: MorningLoopsWire? = null,
    val suggestions: MorningSuggestionsWire? = null,
    val people: MorningPeopleWire? = null,
    val money: MorningMoneyWire? = null,
    val watches: MorningWatchesWire? = null,
    val jobs: MorningJobsWire? = null,
    val calls: MorningCallsWire? = null,
    val changed: TextList = emptyList(),
    val sectionPoints: Map<String, TextList> = emptyMap()
)

@Serializable
private data class MorningWire(
    val date: String = "",
    val edition: String = "morning",
    val headline: String = "",
    val points: TextList = emptyList(),
    val about: LenientList<BriefAbout> = emptyList(),
    val data: MorningDataWire? = null,
    val createdAt: OptString = null,
    val deliveredAt: OptString = null,
    val refreshedAt: OptString = null
) {
    fun toModel(): MorningBriefing {
        val d = data ?: MorningDataWire()
        val w = d.weather?.takeIf { it.condition.isNotBlank() || it.temperature != null }
        return MorningBriefing(
            date = date, edition = edition, headline = headline, points = points,
            about = points.indices.map { about.getOrNull(it) ?: BriefAbout() },
            weekday = d.weekday, forDate = d.forDate.ifBlank { date },
            weather = w?.let { BriefWeather(it.condition, it.temperature, it.unit, it.high, it.low, it.rainChance?.toInt()) },
            calendarOk = d.calendarOk,
            events = d.events.filter { it.title.isNotBlank() }.map { BriefEvent(it.title, it.time, it.end, it.location) },
            due = d.tasks?.due.orEmpty().filter { it.title.isNotBlank() }.map { BriefTask(it.id, it.title, it.dueDate, it.overdue) },
            reminders = d.tasks?.remindersToday.orEmpty().filter { it.title.isNotBlank() }.map { BriefReminder(it.id, it.title, it.time) },
            important = d.tasks?.highPriority.orEmpty().filter { it.title.isNotBlank() }.map { BriefTask(it.id, it.title) },
            inboxNeedsYou = d.inbox?.needsYou ?: 0, inboxActive = d.inbox?.active ?: 0, inboxPoints = d.inbox?.points.orEmpty(),
            loopsOnMe = d.loops?.waitingOnMe ?: 0, loopsOnThem = d.loops?.waitingOnThem ?: 0,
            loops = d.loops?.top.orEmpty().filter { it.title.isNotBlank() }.map { BriefLoop(it.title, it.who, it.direction, it.deadline, it.id) },
            suggestionsCount = d.suggestions?.count ?: 0, suggestionTitles = d.suggestions?.top.orEmpty(),
            birthdays = d.people?.birthdays.orEmpty().filter { it.name.isNotBlank() }.map { BriefBirthday(it.id, it.name, it.inDays) },
            reachOut = d.people?.reachOut.orEmpty().filter { it.name.isNotBlank() }.map { BriefReachOut(it.id, it.name, it.daysSince, it.typicalGapDays) },
            moneyDue = d.money?.due.orEmpty().filter { it.label.isNotBlank() }.map { BriefBill(it.label, it.amount, it.estimated) },
            moneyUnusual = d.money?.unusual.orEmpty().filter { it.title.isNotBlank() }.map { BriefUnusual(it.transactionId, it.title, it.why) },
            watchesFired = d.watches?.fired.orEmpty().filter { it.title.isNotBlank() }.map { it.title },
            watchesWaiting = d.watches?.waiting.orEmpty(), watchesEnding = d.watches?.endingToday.orEmpty(),
            jobs = d.jobs?.needYou.orEmpty().filter { it.title.isNotBlank() }.map { BriefJob(it.id, it.title, it.ask.orEmpty()) },
            calls = d.calls?.today.orEmpty().map { it.title }.filter { it.isNotBlank() },
            changed = d.changed,
            otherSections = d.sectionPoints.filterKeys { it !in DRAWN_SECTIONS }.filterValues { it.isNotEmpty() }.toList(),
            createdAt = createdAt, deliveredAt = deliveredAt, refreshedAt = refreshedAt
        )
    }
}

/** The sections the Morning page draws itself; any other (an add-on's) shows its plain lines. */
private val DRAWN_SECTIONS = setOf("weather", "events", "tasks", "inbox", "loops", "suggestions", "people", "money", "calls", "watches", "jobs")

@Serializable
private data class MorningAnswer(val briefing: MorningWire? = null)

@Serializable
private data class ReviewAnswer(val review: WeeklyReview? = null)

/** People, the caller card, the wake briefing and the weekly review (server docs/people.md). */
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
     * Today's briefing read in full for the Morning page ([edition] `morning` or `evening`);
     * [generate] makes the morning's now when there's none yet; [live] reads its sections again
     * (the words stay as written, what was dealt with since is marked). Null: none (yet), or no briefing for this user.
     */
    suspend fun briefingDay(edition: String = "morning", generate: Boolean = false, live: Boolean = false): MorningBriefing? =
        briefingDayOf(http.text(
            http.request("/api/briefing/today?edition=${enc(edition)}${if (generate) "&generate=1" else ""}${if (live) "&live=1" else ""}"),
            "Failed to load the briefing", "{}"
        ))

    suspend fun latestReview(): WeeklyReview? =
        http.decode(ReviewAnswer.serializer(), http.text(http.request("/api/review/latest"), "Failed to load the review", "{}")).review

    suspend fun generateReview(): WeeklyReview? =
        http.decode(ReviewAnswer.serializer(),
            http.text(http.request("/api/review/generate") { post(jsonBody(JsonObject(emptyMap()))) }, "Couldn't make a review", "{}")).review

    /** Apply the review with the user's choices. Returns how many changes were made and failed, or the server's `error`. */
    suspend fun applyReview(id: String, items: List<ReviewItem>): Result<ReviewResult> {
        val body = buildJsonObject {
            putJsonArray("items") {
                items.forEach {
                    addJsonObject {
                        put("ref", it.ref); put("action", it.action); put("enabled", it.enabled)
                        put("due_date", it.dueDate); put("group", it.group)
                    }
                }
            }
        }
        val text = http.text(http.request("/api/review/${enc(id)}/apply") { post(jsonBody(body)) }, "Couldn't apply the review", "{}")
        val json = ApiJson.parseToJsonElement(text) as? JsonObject ?: JsonObject(emptyMap())
        json.text("error")?.let { return Result.failure(ApiException(200, it)) }
        return Result.success(ApiJson.decodeFromJsonElement(ReviewResult.serializer(), json))
    }

    suspend fun dismissReview(id: String): Boolean =
        http.send(http.request("/api/review/${enc(id)}/dismiss") { post(jsonBody(JsonObject(emptyMap()))) })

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

        /** A review answer (`{review: …}`), for tests and the cache. */
        fun reviewOf(text: String): WeeklyReview? = ApiJson.decodeFromString(ReviewAnswer.serializer(), text.ifBlank { "{}" }).review

        fun briefingText(b: Briefing): String = ApiJson.encodeToString(Briefing.serializer(), b)

        /** A caller / meeting card as the server or the caller-card cache holds it. */
        fun card(element: JsonObject): PersonCard = ApiJson.decodeFromJsonElement(PersonCard.serializer(), element)

        fun cardJson(card: PersonCard): JsonObject = ApiJson.encodeToJsonElement(PersonCard.serializer(), card) as JsonObject
    }
}
