package io.github.ronganam.dana.data.network

import io.github.ronganam.dana.data.models.ActResult
import io.github.ronganam.dana.data.models.DaySlotInfo
import io.github.ronganam.dana.data.models.DaySlotItem
import io.github.ronganam.dana.data.models.DraftAnswer
import io.github.ronganam.dana.data.models.FewerKind
import io.github.ronganam.dana.data.models.HiddenCard
import io.github.ronganam.dana.data.models.NowAction
import io.github.ronganam.dana.data.models.NowBlock
import io.github.ronganam.dana.data.models.NowGlance
import io.github.ronganam.dana.data.models.NowHidden
import io.github.ronganam.dana.data.models.NowItem
import io.github.ronganam.dana.data.models.NowNotification
import io.github.ronganam.dana.data.models.NowNotificationButton
import io.github.ronganam.dana.data.models.NowNotificationCounts
import io.github.ronganam.dana.data.models.NowPayload
import io.github.ronganam.dana.data.models.NowRef
import io.github.ronganam.dana.data.models.QuietEntry
import io.github.ronganam.dana.data.models.SearchResult
import io.github.ronganam.dana.data.network.ApiClient.Companion.enc
import kotlinx.serialization.SerialName
import kotlinx.serialization.Serializable
import kotlinx.serialization.json.JsonElement
import kotlinx.serialization.json.JsonNull
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.put

/*
 * The wire shapes of `/api/now`, `/api/notifications/overview` and
 * `/api/search` (server docs/now.md). Lenient on purpose: missing fields get
 * defaults, unknown block types become [NowBlock.Unknown], rows without an id
 * are dropped.
 */

@Serializable
internal data class NowActionWire(val action: OptString = null, val label: OptString = null, val args: JsonObject? = null, val client: Boolean = false) {
    fun toModel(): NowAction? = action?.let { a ->
        NowAction(a, label ?: a.replaceFirstChar { it.uppercase() }, args ?: JsonObject(emptyMap()), client)
    }
}

@Serializable
internal data class NowRefWire(val type: OptString = null, val id: OptString = null) {
    fun toModel(): NowRef? = if (type != null && id != null) NowRef(type, id) else null
}

@Serializable
internal data class NowButtonWire(val title: OptString = null, val reply: Boolean = false)

@Serializable
internal data class NowNotificationWire(
    val id: OptString = null,
    val key: OptString = null,
    @SerialName("package") val packageName: String = "",
    val app: OptString = null,
    val canReply: Boolean = false,
    val onPhone: Boolean = false,
    val actions: LenientList<NowButtonWire> = emptyList(),
    val suggest: OptString = null,
    val draft: NowBlockWire? = null
) {
    fun toModel(): NowNotification? = id?.let {
        NowNotification(it, key, packageName, app, canReply, onPhone, actions.mapNotNull { a -> a.title?.let { t -> NowNotificationButton(t, a.reply) } },
            suggest.orEmpty(), draft?.toDraft())
    }
}

@Serializable
internal data class BlockLineWire(val text: OptString = null, val who: OptString = null, val hit: Boolean = false, val mine: Boolean = false)

@Serializable
internal data class BlockCellWire(val label: String = "", val value: OptString = null, val ok: Boolean? = null)

@Serializable
internal data class BlockOptionWire(
    val label: String = "",
    val value: JsonElement = JsonNull,
    val selected: Boolean = false,
    val checked: Boolean = false,
    val actionLabel: OptString = null,
    val message: OptString = null,
    /** A draft's text. */
    val text: OptString = null,
    /** The message an open loop is about. */
    val detail: OptString = null,
    /** An open loop's prepared answer. */
    val draft: NowBlockWire? = null
)

@Serializable
internal data class NowBlockWire(
    val type: String = "",
    val label: OptString = null,
    val lines: LenientList<BlockLineWire> = emptyList(),
    val messages: LenientList<BlockLineWire> = emptyList(),
    val items: TextList = emptyList(),
    val text: OptString = null,
    val cells: LenientList<BlockCellWire> = emptyList(),
    val key: String = "",
    val options: LenientList<BlockOptionWire> = emptyList(),
    val loopId: OptString = null,
    val notificationId: OptString = null,
    val to: OptString = null,
    val app: OptString = null,
    val missing: TextList = emptyList(),
    val madeAt: OptString = null,
    val note: OptString = null
) {
    fun toModel(): NowBlock = when (type) {
        "lines" -> NowBlock.Lines(label, lines.mapNotNull { l -> l.text?.let { NowBlock.Lines.Line(it, l.who, l.hit) } })
        "chat" -> NowBlock.Chat(label, messages.mapNotNull { m -> m.text?.let { NowBlock.Chat.Message(it, m.mine, m.who) } })
        "facts" -> NowBlock.Facts(label, items)
        "text" -> NowBlock.Text(label, text.orEmpty())
        "week" -> NowBlock.Week(label, cells.map { NowBlock.Week.Cell(it.label, it.value ?: "–", it.ok) })
        "choices" -> NowBlock.Choices(label, key, options.map {
            NowBlock.Choices.Option(it.label, it.value, it.selected, it.actionLabel, it.message)
        })
        "checks" -> NowBlock.Checks(label, key, options.map { NowBlock.Checks.Option(it.label, it.value, it.checked, it.detail, it.draft?.toDraft()) })
        "draft" -> toDraft() ?: NowBlock.Unknown(type, label)
        else -> NowBlock.Unknown(type, label)
    }

    /** A prepared answer; null without the loop (or the notification) it answers or without a text. */
    fun toDraft(): NowBlock.Draft? {
        val texts = options.mapNotNull { o -> o.text?.takeIf { it.isNotBlank() }?.let { NowBlock.Draft.Option(o.label.trim(), it) } }
        val loop = loopId.orEmpty()
        val notification = notificationId.orEmpty()
        return if (type != "draft" || texts.isEmpty() || (loop.isBlank() && notification.isBlank())) null
        else NowBlock.Draft(label, loop, to.orEmpty(), app.orEmpty(), texts, missing.filter { it.isNotBlank() }, madeAt, note?.trim().orEmpty(), notification)
    }
}

@Serializable
internal data class NowItemWire(
    val id: OptString = null,
    val kind: OptString = null,
    val source: OptString = null,
    val title: OptString = null,
    val why: OptString = null,
    /** An approval's own request (newer servers send it instead of `why`). */
    val asked: OptString = null,
    val primary: NowActionWire? = null,
    val secondary: LenientList<NowActionWire> = emptyList(),
    val schedulable: Boolean = false,
    val ref: NowRefWire? = null,
    val notification: NowNotificationWire? = null,
    val blocks: LenientList<NowBlockWire> = emptyList(),
    /** An approval's card: only who asks is read here (the blocks carry its words). */
    val card: NowCardWire? = null,
    /** On the card of who waits: each loop as `/api/loops` gives it. */
    val loops: LenientList<LoopWire> = emptyList()
) {
    fun toModel(): NowItem? = id?.let {
        NowItem(
            id = it, kind = kind ?: it.substringBefore(':'), source = source.orEmpty(), title = title.orEmpty(),
            why = why?.takeIf { it.isNotBlank() } ?: asked?.trim()?.takeIf { it.isNotEmpty() }?.let { "You asked: ${io.github.ronganam.dana.ui.components.quoted(it)}" }.orEmpty(),
            primary = primary?.toModel(), secondary = secondary.mapNotNull { a -> a.toModel() }, schedulable = schedulable,
            ref = ref?.toModel(), notification = notification?.toModel(), blocks = blocks.map { b -> b.toModel() },
            asker = card?.asker?.trim().orEmpty(), loops = loops.mapNotNull { l -> l.toModel() }
        )
    }
}

/** An approval item's card (server core/approval_text.py): [asker] the connected app that asks, if any. */
@Serializable
internal data class NowCardWire(val asker: OptString = null)

@Serializable
internal data class QuietWire(
    val id: OptString = null,
    val kind: OptString = null,
    val title: OptString = null,
    val source: OptString = null,
    val primary: NowActionWire? = null,
    val secondary: LenientList<NowActionWire> = emptyList(),
    val ref: NowRefWire? = null
) {
    fun toModel(): QuietEntry? = id?.let {
        QuietEntry(it, kind ?: "suggestion", title.orEmpty(), source.orEmpty(), primary?.toModel(), secondary.mapNotNull { a -> a.toModel() }, ref?.toModel())
    }
}

@Serializable
internal data class SlotItemWire(
    val title: String = "",
    val kind: String = "",
    val time: OptString = null,
    val taskId: OptString = null,
    val eventId: OptString = null,
    val allDay: Boolean = false
) {
    fun toModel() = DaySlotItem(title, kind, time, taskId, eventId, allDay)
}

@Serializable
internal data class SlotWire(val key: OptString = null, val label: OptString = null, val items: LenientList<SlotItemWire> = emptyList()) {
    fun toModel(): DaySlotInfo? = key?.let { k -> DaySlotInfo(k, label ?: k, items.map { it.toModel() }) }
}

@Serializable
internal data class DayWire(val slots: LenientList<SlotWire> = emptyList(), val today: LenientList<SlotItemWire> = emptyList(), val calendar: Boolean = true)

@Serializable
internal data class NowPayloadWire(
    val now: OptString = null,
    val lede: OptString = null,
    val items: LenientList<NowItemWire> = emptyList(),
    val quiet: LenientList<QuietWire> = emptyList(),
    val quietTotal: Int? = null,
    val notifications: NowNotificationCounts = NowNotificationCounts(),
    val day: DayWire? = null,
    val setup: LenientList<NowItemWire> = emptyList(),
    val home: HomeWire? = null,
    val held: LenientList<io.github.ronganam.dana.data.connector.HeldItemWire> = emptyList(),
    val line: TodayLineWire? = null,
    val glances: LenientList<NowGlance> = emptyList()
) {
    fun toModel() = NowPayload(
        now = now, lede = lede, items = items.mapNotNull { it.toModel() }, quiet = quiet.mapNotNull { it.toModel() },
        quietTotal = quietTotal ?: quiet.size, notifications = notifications,
        daySlots = day?.slots.orEmpty().mapNotNull { it.toModel() }, calendarOk = day?.calendar ?: true,
        setup = setup.mapNotNull { it.toModel() },
        dayToday = day?.today.orEmpty().filter { it.title.isNotBlank() }.map { it.toModel() },
        home = home?.toModel(),
        held = held.mapNotNull { it.toModel() },
        line = line?.toModel(),
        glances = glances.filter { it.title.isNotBlank() && it.at.isNotBlank() }
    )
}

@Serializable
internal data class HiddenCardWire(
    val id: OptString = null,
    val kind: OptString = null,
    val title: OptString = null,
    val source: OptString = null,
    val reason: OptString = null,
    val until: OptString = null,
    val hiddenAt: OptString = null
) {
    fun toModel(): HiddenCard? = id?.let {
        HiddenCard(it, kind ?: it.substringBefore(':'), title?.ifBlank { null } ?: "A card you hid", source.orEmpty(), reason.orEmpty(), until, hiddenAt)
    }
}

@Serializable
internal data class FewerWire(val kind: OptString = null, val label: OptString = null, val since: OptString = null) {
    fun toModel(): FewerKind? = kind?.let { FewerKind(it, label ?: it, since) }
}

@Serializable
internal data class NowHiddenWire(val items: LenientList<HiddenCardWire> = emptyList(), val fewer: LenientList<FewerWire> = emptyList()) {
    fun toModel() = NowHidden(items.mapNotNull { it.toModel() }, fewer.mapNotNull { it.toModel() })
}

@Serializable
internal data class SearchResultWire(
    val kind: String = "",
    val id: OptString = null,
    val title: OptString = null,
    val subtitle: OptString = null,
    @SerialName("package") val packageName: OptString = null,
    val projectId: OptString = null
) {
    fun toModel(): SearchResult? = id?.let { SearchResult(kind, it, title.orEmpty(), subtitle.orEmpty(), packageName, projectId) }
}

@Serializable
internal data class SearchWire(val results: LenientList<SearchResultWire> = emptyList())

/** Result of `POST /api/undo/{id}`. */
enum class UndoOutcome { DONE, TOO_LATE }

/** Now, acting on its cards, Undo and search (server docs/now.md). */
class NowApi(private val http: ApiClient) {

    /**
     * The raw `/api/now` answer (cached on disk so the screen is never blank); read it with [parse].
     * Callers at the same moment share one request ([SharedRequests]).
     */
    suspend fun nowText(): String =
        SharedRequests.shared(http.sharedKey("/api/now")) { http.text(http.request("/api/now"), "Failed to load Now", "{}") }

    /** Act on a Now card. Throws [ApiException] with the server's reason (400 / 404 / 409 / 500). */
    suspend fun act(id: String, action: String, args: JsonObject = JsonObject(emptyMap())): ActResult {
        val payload = buildJsonObject {
            put("id", id)
            put("action", action)
            if (args.isNotEmpty()) put("args", args)
        }
        return NotificationsApi.actResult(http.post("/api/now/act", payload, "That didn't work"))
    }

    /** What the user's notifications should be (`GET /api/shade`, server docs/shade.md). */
    suspend fun shade(): io.github.ronganam.dana.push.ShadeState =
        io.github.ronganam.dana.push.ShadeState.from(ApiJson.parseToJsonElement(http.text(http.request("/api/shade"), "Couldn't read what needs you", "")) as kotlinx.serialization.json.JsonObject)
            ?: throw java.io.IOException("Not a state")

    /** The user saw these good-to-know things (`POST /api/shade/seen`, server docs/shade.md). */
    suspend fun seenGoodToKnow(ids: List<String>) {
        http.post("/api/shade/seen", buildJsonObject { put("ids", kotlinx.serialization.json.JsonArray(ids.map(::JsonPrimitive))) }, "Couldn't mark them as seen")
    }

    /**
     * Send the text the user read and edited as the answer to [loopId] (the server knows to whom). [madeAt] says which
     * prepared answer was on screen: the server does not send one over a message that came after it. [brief]: from a
     * notification, which shows no new answer, so the server doesn't write one first.
     */
    suspend fun sendDraft(id: String, loopId: String, text: String, madeAt: String?, brief: Boolean = false): DraftAnswer =
        draftAct(id, "send_draft", buildJsonObject {
            put("loop_id", loopId); put("text", text)
            madeAt?.let { put("made_at", it) }
            if (brief) put("brief", true)
        }, "Couldn't send it")

    /** Another text for [loopId]'s answer. */
    suspend fun redraft(id: String, loopId: String): DraftAnswer =
        draftAct(id, "redraft", buildJsonObject { put("loop_id", loopId) }, "Couldn't write another")

    private suspend fun draftAct(id: String, action: String, args: JsonObject, failure: String): DraftAnswer {
        val r = http.call("POST", "/api/now/act", buildJsonObject { put("id", id); put("action", action); put("args", args) })
        val body = r.json()
        val block = (body["block"] as? JsonObject)?.let { ApiJson.decodeFromJsonElement(NowBlockWire.serializer(), it).toDraft() }
        val sentence = r.error.ifBlank { failure }
        return when {
            r.ok && action == "send_draft" -> DraftAnswer.Sent(NotificationsApi.actResult(body, "Sent"))
            r.ok -> DraftAnswer.Written(block ?: throw ApiException(r.code, failure))
            r.code == 409 && body.text("code") == "answered" -> DraftAnswer.Answered(sentence)
            r.code == 409 && body.text("code") == "moved_on" -> DraftAnswer.MovedOn(sentence, block)
            else -> throw ApiException(r.code, r.error.ifBlank { "$failure (HTTP ${r.code})" })
        }
    }

    /** The user's [answer] to something Dana said unasked (server docs/speak.md, "Answers"). */
    suspend fun answerSay(id: String, answer: String): HttpResult =
        http.call("POST", "/api/says/${enc(id)}", buildJsonObject { put("answer", answer) })

    /** What the owner took off Now (`GET /api/now/hidden`). */
    suspend fun hidden(): NowHidden = parseHidden(SharedRequests.shared(http.sharedKey("/api/now/hidden")) {
        http.text(http.request("/api/now/hidden"), "Failed to load hidden cards", "{}")
    })

    /** Bring a hidden card (or a `fewer:<kind>` row) back on Now; 404 when it isn't hidden. */
    suspend fun restoreHidden(id: String): ActResult =
        NotificationsApi.actResult(http.post("/api/now/hidden/restore", buildJsonObject { put("id", id) }, "Couldn't bring it back"))

    /** "Fewer like this" on a kind ([on]), or "Show all" again; `approval` is refused (400). */
    suspend fun fewer(kind: String, on: Boolean): ActResult =
        NotificationsApi.actResult(http.post("/api/now/fewer", buildJsonObject { put("kind", kind); put("on", on) }, "That didn't work"))

    /** Undo an action by its `undo_id`. 404 = expired / already used; a refused undo throws with the reason. */
    suspend fun undo(undoId: String): UndoOutcome = try {
        http.post("/api/undo/${enc(undoId)}", JsonObject(emptyMap()), "Couldn't undo")
        UndoOutcome.DONE
    } catch (e: ApiException) {
        if (e.code == 404) UndoOutcome.TOO_LATE else throw e
    }

    suspend fun search(query: String, limit: Int = 5): List<SearchResult> =
        http.decode(SearchWire.serializer(), http.text(http.request("/api/search?q=${enc(query)}&limit=$limit"), "Search failed", "{}"))
            .results.mapNotNull { it.toModel() }

    companion object {
        /** A `/api/now` answer (from the server or the disk cache). */
        fun parse(text: String): NowPayload = ApiJson.decodeFromString(NowPayloadWire.serializer(), text.ifBlank { "{}" }).toModel()

        /** A `/api/now/hidden` answer. */
        fun parseHidden(text: String): NowHidden = ApiJson.decodeFromString(NowHiddenWire.serializer(), text.ifBlank { "{}" }).toModel()
    }
}
