package io.github.ronganam.dana.data.network

import io.github.ronganam.dana.data.models.ActResult
import io.github.ronganam.dana.data.models.AlertChoice
import io.github.ronganam.dana.data.models.NotificationChoices
import io.github.ronganam.dana.data.models.OverviewApp
import io.github.ronganam.dana.data.models.OverviewCounts
import io.github.ronganam.dana.data.models.QuietConversation
import io.github.ronganam.dana.data.models.RuleSuggestion
import io.github.ronganam.dana.data.models.DraftAnswer
import io.github.ronganam.dana.data.models.InboxSummaries
import io.github.ronganam.dana.data.models.InboxSummary
import io.github.ronganam.dana.data.models.NotificationApp
import io.github.ronganam.dana.data.models.NotificationAround
import io.github.ronganam.dana.data.models.NotificationCounts
import io.github.ronganam.dana.data.models.NotificationsOverview
import io.github.ronganam.dana.data.models.NowBlock
import io.github.ronganam.dana.data.models.PhoneNotification
import io.github.ronganam.dana.data.network.ApiClient.Companion.enc
import io.github.ronganam.dana.data.network.ApiClient.Companion.jsonBody
import kotlinx.serialization.SerialName
import kotlinx.serialization.Serializable
import kotlinx.serialization.json.JsonElement
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.put
import kotlinx.serialization.json.putJsonArray

/** A notification captured on this phone, as the server's `posted` list takes it. */
@Serializable
data class CapturedNotification(
    val key: String,
    @SerialName("package") val packageName: String,
    val appName: String,
    val title: String,
    val text: String,
    val subText: String = "",
    val sender: String = "",
    val conversation: String = "",
    val isGroup: Boolean = false,
    val category: String = "",
    val channel: String = "",
    /** Epoch ms. */
    val postedAt: Long = 0,
    val actions: List<NotificationButton> = emptyList(),
    /** The chat's own id as its app gave it to Android (its shortcut); "" when it gave none. */
    val chatKey: String = "",
    /** A chat's messages still in the notification, oldest first. [text] is only how the last few of them read. */
    val messages: List<CapturedMessage> = emptyList()
)

/** One message of a chat's notification: when it was written (epoch ms), by whom, and whether the user wrote it (a reply from the shade). */
@Serializable
data class CapturedMessage(val at: Long, val text: String, val sender: String = "", val mine: Boolean = false)

/** One of a notification's buttons: its title and whether it takes typed text. */
@Serializable
data class NotificationButton(val title: String, val reply: Boolean = false)

/** A notification gone from the shade: its key, why (`click`, `cancel`, …) and when (epoch ms). */
@Serializable
data class RemovedNotification(val key: String, val reason: String, val at: Long, val code: Int? = null)

@Serializable
private data class NotificationBatch(
    val posted: List<CapturedNotification>,
    val removed: List<RemovedNotification>,
    val activeKeys: List<String>,
    val snoozedKeys: List<String>
)

/** The server's answer to a batch: shade keys to cancel and to snooze (key → epoch ms). */
data class BatchResult(val accepted: Int, val duplicates: Int, val cancelKeys: List<String>, val snoozeKeys: Map<String, Long>)

@Serializable
private data class BatchResultWire(
    val accepted: Int = 0,
    val duplicates: Int = 0,
    val cancelKeys: TextList = emptyList(),
    val snoozeKeys: JsonElement? = null
)

/** A notification button pressed on the web: what the phone should do. */
@Serializable
data class NotificationRequest(
    val action: OptString = null,
    val key: OptString = null,
    val text: OptString = null,
    val status: OptString = null
)

@Serializable
internal data class PhoneNotificationWire(
    val id: String = "",
    val key: OptString = null,
    @SerialName("package") val packageName: String = "",
    val appName: OptString = null,
    val title: OptString = null,
    val text: OptString = null,
    val sender: OptString = null,
    val conversation: OptString = null,
    val isGroup: Boolean = false,
    val postedAt: OptString = null,
    val status: String = "active",
    val removedReason: OptString = null,
    val triageStatus: String = "pending",
    val category: OptString = null,
    val categoryEmoji: String = "🔔",
    val priority: String = "normal",
    val bucket: String = "normal",
    val escalated: Boolean = false,
    val snoozedUntil: OptString = null,
    val transcript: OptString = null
) {
    fun toModel() = PhoneNotification(
        id = id, key = key, packageName = packageName, appName = appName ?: packageName, title = title, text = text,
        sender = sender, conversation = conversation, isGroup = isGroup, postedAt = postedAt, status = status,
        removedReason = removedReason, triageStatus = triageStatus, category = category,
        categoryEmoji = categoryEmoji.ifEmpty { "🔔" }, priority = priority.ifEmpty { "normal" },
        bucket = bucket.ifEmpty { "normal" }, escalated = escalated,
        snoozedUntil = snoozedUntil, transcript = transcript
    )
}

@Serializable
internal data class NotificationAroundWire(
    val why: OptString = null,
    val chat: LenientList<BlockLineWire> = emptyList(),
    val suggest: OptString = null,
    val draft: NowBlockWire? = null
) {
    fun toModel() = NotificationAround(
        why?.trim()?.takeIf { it.isNotEmpty() }, chat.mapNotNull { m -> m.text?.let { NowBlock.Chat.Message(it, m.mine, m.who) } },
        suggest.orEmpty(), draft?.toDraft()
    )
}

@Serializable
private data class NotificationPage(
    val items: LenientList<PhoneNotificationWire> = emptyList(),
    val counts: NotificationCounts = NotificationCounts()
)

@Serializable
private data class InboxSummaryWire(val summary: OptString = null, val count: Int = 0, val stale: Boolean = false, val points: TextList? = null) {
    fun toModel() = InboxSummary(summary = summary, count = count, stale = stale,
        points = points ?: summary?.split('\n')?.filter { it.isNotBlank() }.orEmpty())
}

@Serializable
private data class SummariesWire(
    val overall: InboxSummaryWire? = null,
    val apps: Map<String, InboxSummaryWire> = emptyMap(),
    val refreshing: Boolean = false
)

@Serializable
private data class NotificationAppWire(
    @SerialName("package") val packageName: String = "",
    val appName: OptString = null,
    val total: Int = 0,
    val opened: Int = 0,
    val swiped: Int = 0,
    val suggestedDismiss: Int = 0,
    val rule: OptString = null
) {
    fun toModel() = NotificationApp(packageName, appName ?: packageName, total, opened, swiped, suggestedDismiss, rule)
}

@Serializable
private data class AppsWire(val apps: LenientList<NotificationAppWire> = emptyList())

@Serializable
private data class DeviceKeys(val deviceKeys: JsonElement? = null, val updated: Int = 0)

@Serializable
internal data class OverviewAppWire(
    @SerialName("package") val packageName: OptString = null,
    val app: OptString = null,
    val rule: OptString = null,
    val ruleAction: OptString = null,
    val count: Int = 0,
    val needsYou: Int = 0,
    val noise: Int = 0,
    val summary: TextList = emptyList(),
    val summarySource: OptString = null,
    val latestAt: OptString = null
) {
    fun toModel(): OverviewApp? = packageName?.let { pkg ->
        OverviewApp(pkg, app ?: pkg, rule ?: "normal", ruleAction, count, needsYou, noise, summary, summarySource, latestAt)
    }
}

/** An offer to keep an app quiet (`rule_suggestions`, `cleared`) or a conversation (`conversation_suggestions`: `sender`, `count`). */
@Serializable
internal data class RuleSuggestionWire(
    @SerialName("package") val packageName: OptString = null,
    val app: OptString = null,
    val action: OptString = null,
    val cleared: Int? = null,
    val count: Int? = null,
    val opened: Int = 0,
    val reason: OptString = null,
    val sender: OptString = null,
    val isGroup: Boolean = false
) {
    fun toModel(): RuleSuggestion? = packageName?.let { pkg ->
        RuleSuggestion(pkg, app ?: pkg, action ?: "quiet", cleared ?: count ?: 0, opened, reason.orEmpty(), sender.orEmpty(), isGroup)
    }
}

@Serializable
internal data class QuietConversationWire(
    @SerialName("package") val packageName: OptString = null,
    val app: OptString = null,
    val sender: OptString = null,
    val since: OptString = null
) {
    fun toModel(): QuietConversation? = packageName?.let { QuietConversation(it, app ?: it, sender.orEmpty(), since) }
}

@Serializable
internal data class AlertChoiceWire(
    @SerialName("package") val packageName: OptString = null,
    val app: OptString = null,
    val category: OptString = null,
    val state: OptString = null,
    val ignored: Int = 0,
    val changedAt: OptString = null,
    val message: OptString = null
) {
    fun toModel(): AlertChoice? = packageName?.let { pkg ->
        val app = app ?: pkg
        AlertChoice(pkg, app, category ?: "other", state ?: "stopped", ignored, changedAt, message ?: app)
    }
}

@Serializable
internal data class OverviewWire(
    val counts: OverviewCounts = OverviewCounts(),
    val apps: LenientList<OverviewAppWire> = emptyList(),
    val quietApps: LenientList<OverviewAppWire> = emptyList(),
    val ruleSuggestions: LenientList<RuleSuggestionWire> = emptyList(),
    val summariesRefreshing: Boolean = false,
    val quietConversations: LenientList<QuietConversationWire> = emptyList(),
    val conversationSuggestions: LenientList<RuleSuggestionWire> = emptyList(),
    val alertChoices: LenientList<AlertChoiceWire> = emptyList()
) {
    fun toModel() = NotificationsOverview(
        counts, apps.mapNotNull { it.toModel() }, quietApps.mapNotNull { it.toModel() }, ruleSuggestions.mapNotNull { it.toModel() },
        summariesRefreshing, quietConversations.mapNotNull { it.toModel() }, conversationSuggestions.mapNotNull { it.toModel() },
        alertChoices.mapNotNull { it.toModel() }
    )
}

@Serializable
private data class ChoicesWire(
    val quiet: LenientList<QuietConversationWire> = emptyList(),
    val alerts: LenientList<AlertChoiceWire> = emptyList(),
    val offers: LenientList<RuleSuggestionWire> = emptyList()
) {
    fun toModel() = NotificationChoices(quiet.mapNotNull { it.toModel() }, alerts.mapNotNull { it.toModel() }, offers.mapNotNull { it.toModel() })
}

/** The notification Inbox, its rules and summaries (server docs/notifications.md). */
class NotificationsApi(private val http: ApiClient) {

    /** Upload captured notifications and shade removals. */
    suspend fun postBatch(
        posted: List<CapturedNotification>, removed: List<RemovedNotification>, activeKeys: List<String>, snoozedKeys: List<String>
    ): BatchResult {
        val body = jsonBody(NotificationBatch.serializer(), NotificationBatch(posted, removed, activeKeys, snoozedKeys))
        val wire = http.decode(BatchResultWire.serializer(),
            http.text(http.request("/api/notifications/batch") { post(body) }, "Notification upload failed", "{}"))
        return BatchResult(wire.accepted, wire.duplicates, wire.cancelKeys, snoozeKeys(wire.snoozeKeys))
    }

    suspend fun list(
        status: String = "active", bucket: String? = null, query: String? = null, limit: Int = 300
    ): Pair<List<PhoneNotification>, NotificationCounts> {
        val qs = buildString {
            append("?status=").append(enc(status)).append("&limit=").append(limit)
            bucket?.let { append("&bucket=").append(enc(it)) }
            query?.takeIf { it.isNotBlank() }?.let { append("&q=").append(enc(it)) }
        }
        val page = http.decode(NotificationPage.serializer(), http.text(http.request("/api/notifications$qs"), "Failed to fetch notifications", "{}"))
        return page.items.map { it.toModel() } to page.counts
    }

    /** Active notifications of one app, newest first. */
    suspend fun forApp(packageName: String, limit: Int = 100): List<PhoneNotification> {
        val text = http.text(http.request("/api/notifications?status=active&package=${enc(packageName)}&limit=$limit"), "Failed to fetch notifications", "{}")
        return http.decode(NotificationPage.serializer(), text).items.map { it.toModel() }
    }

    suspend fun get(id: String): PhoneNotification? = runCatching {
        http.decode(PhoneNotificationWire.serializer(), http.text(http.request("/api/notifications/${enc(id)}"), "Failed to fetch the notification", "{}")).toModel()
    }.getOrNull()?.takeIf { it.packageName.isNotBlank() }

    /** What the page of [id] shows around it. */
    suspend fun around(id: String): NotificationAround =
        http.decode(NotificationAroundWire.serializer(), http.text(http.request("/api/notifications/${enc(id)}"), "Failed to fetch the notification", "{}")).toModel()

    /** A reply the user could send to [id], in their own style; [another]: in place of the one there is. Nothing is sent. */
    suspend fun replyDraft(id: String, another: Boolean = false): DraftAnswer {
        val failure = "Couldn't write a reply"
        val r = http.call("POST", "/api/notifications/${enc(id)}/reply-draft", buildJsonObject { if (another) put("another", true) })
        val body = r.json()
        if (r.code == 409 && body.text("code") == "answered") return DraftAnswer.Answered(r.error.ifBlank { "You already answered." })
        if (!r.ok) throw ApiException(r.code, r.error.ifBlank { "$failure (HTTP ${r.code})" })
        val block = (body["block"] as? JsonObject)?.let { ApiJson.decodeFromJsonElement(NowBlockWire.serializer(), it).toDraft() }
        return DraftAnswer.Written(block ?: throw ApiException(r.code, failure))
    }

    /** The user's reply went out with [id]'s own button: it is settled. Returns the shade keys to cancel. */
    suspend fun replied(id: String, text: String): List<String> =
        cancelKeys(http.post("/api/notifications/${enc(id)}/replied", buildJsonObject { put("text", text) }, "Couldn't update notifications")["device_keys"])

    /** Dismiss / archive / restore. Returns the device keys to cancel in the shade. */
    suspend fun setStatus(ids: List<String>, status: String, bucket: String? = null): List<String> {
        val payload = buildJsonObject {
            putJsonArray("ids") { ids.forEach { add(JsonPrimitive(it)) } }
            put("status", status)
            bucket?.let { put("bucket", it) }
        }
        val text = http.text(http.request("/api/notifications/status") { post(jsonBody(payload)) }, "Couldn't update notifications", "{}")
        return cancelKeys(http.decode(DeviceKeys.serializer(), text).deviceKeys)
    }

    /**
     * Clear notifications in Dana: by [ids], a whole app ([packageName]) or a
     * bucket (`dismiss` = the noise). Returns the shade keys to cancel and the undo id.
     */
    suspend fun clear(ids: List<String> = emptyList(), packageName: String? = null, bucket: String? = null): ActResult {
        val payload = buildJsonObject {
            put("status", "dismissed")
            if (ids.isNotEmpty()) putJsonArray("ids") { ids.forEach { add(JsonPrimitive(it)) } }
            packageName?.let { put("package", it) }
            bucket?.let { put("bucket", it) }
        }
        val json = http.post("/api/notifications/status", payload, "Couldn't clear")
        val n = json.long("updated")?.toInt() ?: 0
        return actResult(json, if (n == 1) "Cleared 1" else "Cleared $n")
    }

    /** The user saw these on the alert screen: the server stops re-nudging. */
    suspend fun markSeen(ids: List<String>) {
        val body = buildJsonObject { putJsonArray("ids") { ids.forEach { add(JsonPrimitive(it)) } } }
        http.text(http.request("/api/notifications/seen") { post(jsonBody(body)) }, "Couldn't mark notifications seen", "{}")
    }

    /** Snooze until [untilMillis] (epoch ms), or wake them with null. Returns the shade keys to snooze → their end time. */
    suspend fun snooze(ids: List<String>, untilMillis: Long?): Map<String, Long> {
        val payload = buildJsonObject {
            putJsonArray("ids") { ids.forEach { add(JsonPrimitive(it)) } }
            if (untilMillis == null) put("clear", true) else put("until", java.time.Instant.ofEpochMilli(untilMillis).toString())
        }
        val text = http.text(http.request("/api/notifications/snooze") { post(jsonBody(payload)) }, "Couldn't snooze", "{}")
        return snoozeKeys(http.decode(DeviceKeys.serializer(), text).deviceKeys)
    }

    /** A notification button pressed on the web: what to do. */
    suspend fun request(id: String): NotificationRequest =
        http.decode(NotificationRequest.serializer(), http.text(http.request("/api/notifications/requests/${enc(id)}"), "Couldn't fetch the request", "{}"))

    /** Tell the web whether the phone did it. */
    suspend fun finishRequest(id: String, ok: Boolean, error: String?) {
        val payload = buildJsonObject { put("ok", ok); if (!error.isNullOrBlank()) put("error", error) }
        http.text(http.request("/api/notifications/requests/${enc(id)}/result") { post(jsonBody(payload)) }, "Couldn't report the result", "{}")
    }

    /** AI summary per app + the Inbox briefing (cached on the server; never waits for the model). */
    suspend fun summaries(): InboxSummaries {
        val w = http.decode(SummariesWire.serializer(), http.text(http.request("/api/notifications/summaries"), "Failed to fetch summaries", "{}"))
        return InboxSummaries(w.overall?.toModel(), w.apps.mapValues { it.value.toModel() }, w.refreshing)
    }

    suspend fun apps(): List<NotificationApp> =
        http.decode(AppsWire.serializer(), http.text(http.request("/api/notifications/apps"), "Failed to fetch apps", "{}")).apps.map { it.toModel() }

    /** [action]: mute | important | alert | none. */
    suspend fun setRule(packageName: String, action: String, sender: String = ""): Boolean =
        http.send(http.request("/api/notifications/rules") { post(jsonBody(ruleBody(packageName, action, sender))) })

    /**
     * Same rule change, answered with the server's wording and an undo id
     * (restores the rule and the buckets it moved). [sender]: one conversation of the app.
     */
    suspend fun changeRule(packageName: String, action: String, sender: String = ""): ActResult =
        actResult(http.post("/api/notifications/rules", ruleBody(packageName, action, sender), "Couldn't save the rule"))

    suspend fun deleteForApp(packageName: String): Boolean =
        http.send(http.request("/api/notifications?package=${enc(packageName)}") { delete() })

    /** [open]: the user just opened the screen (summaries due under the shorter floor are rewritten). */
    suspend fun overview(open: Boolean = false): NotificationsOverview =
        parseOverview(http.text(http.request("/api/notifications/overview" + if (open) "?open=1" else ""), "Failed to load notifications", "{}"))

    /** Everything the user chose about their notifications: kept quiet, alert kinds, Dana's offers. */
    suspend fun choices(): NotificationChoices =
        parseChoices(http.text(http.request("/api/notifications/choices"), "Couldn't load your choices", "{}"))

    /**
     * "Dana noticed": accept (the app, or its conversation [sender], gets the
     * mute rule) or decline (not offered again for 60 days).
     */
    suspend fun answerRuleSuggestion(packageName: String, accept: Boolean, sender: String = ""): ActResult =
        actResult(http.post("/api/notifications/rule-suggestions", buildJsonObject {
            put("package", packageName); put("accept", accept); if (sender.isNotEmpty()) put("sender", sender)
        }, "Couldn't save that"))

    /** A kind of alert: [state] `alerting` (alert again; Dana won't stop it again) or `stopped`. */
    suspend fun setAlertKind(packageName: String, category: String, state: String): ActResult =
        actResult(http.post("/api/notifications/alert-kinds", buildJsonObject {
            put("package", packageName); put("category", category); put("state", state)
        }, "Couldn't change the alerts"))

    private fun ruleBody(packageName: String, action: String, sender: String) = buildJsonObject {
        put("package", packageName); put("sender", sender); put("action", action); put("apply", true)
    }

    companion object {
        /** A `GET /api/notifications/overview` answer. */
        fun parseOverview(text: String): NotificationsOverview = ApiJson.decodeFromString(OverviewWire.serializer(), text.ifBlank { "{}" }).toModel()

        /** A `GET /api/notifications/choices` answer. */
        fun parseChoices(text: String): NotificationChoices = ApiJson.decodeFromString(ChoicesWire.serializer(), text.ifBlank { "{}" }).toModel()

        /** A notification row (`GET /api/notifications/{id}`, or one of a list). */
        fun parseNotification(text: String): PhoneNotification = ApiJson.decodeFromString(PhoneNotificationWire.serializer(), text.ifBlank { "{}" }).toModel()

        /** `[{key, until_ms}]` → key to epoch millis. */
        fun snoozeKeys(element: JsonElement?): Map<String, Long> =
            (element as? kotlinx.serialization.json.JsonArray).orEmpty().mapNotNull { v ->
                (v as? JsonObject)?.let { o -> o.text("key")?.let { k -> o.long("until_ms")?.takeIf { it > 0 }?.let { k to it } } }
            }.toMap()

        /** `["key", …]` (blanks dropped). */
        fun cancelKeys(element: JsonElement?): List<String> =
            (element as? kotlinx.serialization.json.JsonArray).orEmpty().mapNotNull { v ->
                (v as? JsonPrimitive)?.takeIf { it.isString }?.content?.takeIf(String::isNotBlank)
            }

        /**
         * An action / clearing result: `{message, undo_id, device_keys, task_id}`.
         * `device_keys` is a list of keys (dismiss) or of `{key, until_ms}` (snooze).
         */
        fun actResult(o: JsonObject, fallbackMessage: String = "Done"): ActResult {
            val keys = o["device_keys"]
            return ActResult(
                message = o.text("message") ?: o.text("label") ?: fallbackMessage,
                undoId = o.text("undo_id"),
                cancelKeys = cancelKeys(keys),
                snoozeKeys = snoozeKeys(keys),
                taskId = o.text("task_id")
            )
        }
    }
}
