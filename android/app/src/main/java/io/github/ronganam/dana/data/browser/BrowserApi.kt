package io.github.ronganam.dana.data.browser

import io.github.ronganam.dana.data.network.ApiClient
import io.github.ronganam.dana.data.network.ApiClient.Companion.enc
import io.github.ronganam.dana.data.network.ApiException
import io.github.ronganam.dana.data.network.ApiJson
import io.github.ronganam.dana.data.network.HttpResult
import io.github.ronganam.dana.data.network.text
import kotlinx.serialization.KSerializer
import kotlinx.serialization.Serializable
import kotlinx.serialization.json.JsonElement
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.put
import okhttp3.Request

/**
 * The browser add-on's routes (server docs/browser.md → Dana's API). Every
 * failure throws [ApiException] with the server's `error` code as its message
 * (403 `not_connected`, 404 `not_found`, 409 `exists` / `not_waiting`, 429
 * `too_many`…), or [java.io.IOException] when the server is out of reach.
 */
class BrowserApi(private val http: ApiClient) {

    suspend fun overview(): BrowserOverview = OverviewWire.serializer().get("/api/browser").toModel()

    suspend fun saveSettings(ask: AskMode? = null, lan: Boolean? = null, defaultSession: String? = null): BrowserSettings =
        SettingsAnswer.serializer().send("PUT", "/api/browser/settings", buildJsonObject {
            ask?.let { put("ask", it.wire) }
            lan?.let { put("lan", it) }
            defaultSession?.let { put("default_session", it) }
        }).settings.toModel()

    suspend fun addProfile(name: String): BrowserProfile =
        ProfileAnswer.serializer().send("POST", "/api/browser/profiles", buildJsonObject { put("name", name) }).profile.toModel()

    suspend fun renameProfile(id: String, name: String): BrowserProfile =
        ProfileAnswer.serializer().send("PATCH", "/api/browser/profiles/${enc(id)}", buildJsonObject { put("name", name) }).profile.toModel()

    suspend fun deleteProfile(id: String) { ok("DELETE", "/api/browser/profiles/${enc(id)}") }

    /** A session for the user to drive: of profile [profileId], or a sandbox when it is null. */
    suspend fun openSession(profileId: String?): BrowserSession =
        SessionAnswer.serializer().send("POST", "/api/browser/sessions", buildJsonObject {
            if (profileId != null) put("profile_id", profileId) else put("fresh", true)
        }).session.toModel()

    suspend fun closeSession(id: String) { ok("DELETE", "/api/browser/sessions/${enc(id)}") }

    suspend fun setControl(sessionId: String, control: BrowserControl): BrowserSession =
        SessionAnswer.serializer().send("POST", "/api/browser/sessions/${enc(sessionId)}/control", buildJsonObject { put("control", control.wire) })
            .session.toModel()

    /** Start a task: in [sessionId], else in profile [profileId], else a sandbox when [fresh]; [ask] null = the user's default. */
    suspend fun startTask(text: String, sessionId: String? = null, profileId: String? = null, fresh: Boolean = false, ask: AskMode? = null): BrowserTask =
        task("POST", "/api/browser/tasks", buildJsonObject {
            put("text", text)
            when {
                sessionId != null -> put("session_id", sessionId)
                profileId != null -> put("profile_id", profileId)
                fresh -> put("fresh", true)
            }
            ask?.let { put("ask", it.wire) }
        })

    suspend fun answer(taskId: String, approvalId: String, approve: Boolean): BrowserTask =
        task("POST", "/api/browser/tasks/${enc(taskId)}/answer", buildJsonObject { put("approval_id", approvalId); put("approve", approve) })

    suspend fun resume(taskId: String, note: String = ""): BrowserTask =
        task("POST", "/api/browser/tasks/${enc(taskId)}/resume", buildJsonObject { if (note.isNotBlank()) put("note", note) })

    suspend fun setAsk(taskId: String, ask: AskMode): BrowserTask =
        task("POST", "/api/browser/tasks/${enc(taskId)}/ask", buildJsonObject { put("ask", ask.wire) })

    suspend fun stop(taskId: String): BrowserTask = task("POST", "/api/browser/tasks/${enc(taskId)}/stop", null)

    /** The live view's request (`GET /api/browser/sessions/{id}/view`, a WebSocket), with the bearer token. */
    fun viewRequest(sessionId: String): Request = http.request("/api/browser/sessions/${enc(sessionId)}/view")

    private suspend fun task(method: String, path: String, body: JsonElement?): BrowserTask =
        TaskAnswer.serializer().send(method, path, body).task.toModel()

    private suspend fun <T> KSerializer<T>.get(path: String): T = ApiJson.decodeFromJsonElement(this, checked(http.call("GET", path)))

    private suspend fun <T> KSerializer<T>.send(method: String, path: String, body: JsonElement?): T =
        ApiJson.decodeFromJsonElement(this, checked(http.call(method, path, body)))

    private suspend fun ok(method: String, path: String) { checked(http.call(method, path)) }

    private fun checked(r: HttpResult): JsonObject {
        if (!r.ok) throw ApiException(r.code, r.error.ifBlank { r.json().text("message") ?: "HTTP ${r.code}" })
        return r.json()
    }

    companion object {
        /** `GET /api/browser`'s answer (the fixture's `overview`). */
        fun overview(json: JsonElement): BrowserOverview = ApiJson.decodeFromJsonElement(OverviewWire.serializer(), json).toModel()

        fun session(json: JsonElement): BrowserSession = ApiJson.decodeFromJsonElement(SessionWire.serializer(), json).toModel()

        fun task(json: JsonElement): BrowserTask = ApiJson.decodeFromJsonElement(TaskWire.serializer(), json).toModel()

        /** One text message of the live view; null for a type this app doesn't know (a newer server) or bad JSON. */
        fun viewMessage(text: String): BrowserViewMessage? {
            val o = runCatching { ApiJson.parseToJsonElement(text).jsonObject }.getOrNull() ?: return null
            return runCatching {
                when (o.text("type")) {
                    "viewport" -> ApiJson.decodeFromJsonElement(SizeWire.serializer(), o).let { BrowserViewMessage.Viewport(it.width, it.height) }
                    "page" -> BrowserViewMessage.Page(ApiJson.decodeFromJsonElement(PageWire.serializer(), o.getValue("page")).toModel())
                    "closed" -> BrowserViewMessage.Closed(o.text("reason").orEmpty())
                    "session" -> BrowserViewMessage.Session(session(o.getValue("session")))
                    "task" -> BrowserViewMessage.Task(task(o.getValue("task")))
                    else -> null
                }
            }.getOrNull()
        }
    }
}

// ---------- wire ----------

@Serializable
private data class OverviewWire(
    val settings: SettingsWire = SettingsWire(),
    val profiles: List<ProfileWire> = emptyList(),
    val sessions: List<SessionWire> = emptyList(),
    val tasks: List<TaskWire> = emptyList()
) {
    fun toModel() = BrowserOverview(settings.toModel(), profiles.map { it.toModel() }, sessions.map { it.toModel() }, tasks.map { it.toModel() })
}

@Serializable
private data class SettingsWire(val ask: String = "auto", val lan: Boolean = false, val defaultSession: String = "") {
    fun toModel() = BrowserSettings(AskMode.of(ask), lan, defaultSession)
}

@Serializable
private data class SettingsAnswer(val settings: SettingsWire = SettingsWire())

@Serializable
private data class ProfileWire(val id: String, val name: String = "", val createdAt: String = "", val lastUsedAt: String? = null, val open: Boolean = false) {
    fun toModel() = BrowserProfile(id, name, createdAt, lastUsedAt?.takeIf { it.isNotBlank() }, open)
}

@Serializable
private data class ProfileAnswer(val profile: ProfileWire)

@Serializable
private data class TabWire(val id: String = "", val url: String = "", val title: String = "", val active: Boolean = false) {
    fun toModel() = BrowserTab(id, url, title, active)
}

@Serializable
private data class PageWire(val url: String = "", val title: String = "", val loading: Boolean = false, val tabs: List<TabWire> = emptyList()) {
    fun toModel() = BrowserPage(url, title, loading, tabs.map { it.toModel() })
}

@Serializable
private data class SizeWire(val width: Int = 0, val height: Int = 0)

@Serializable
private data class ProfileRefWire(val id: String = "", val name: String = "")

@Serializable
private data class SessionWire(
    val id: String,
    val kind: String = "persistent",
    val profile: ProfileRefWire? = null,
    val control: String = "agent",
    val page: PageWire = PageWire(),
    val viewport: SizeWire = SizeWire(),
    val taskId: String? = null,
    val createdAt: String = ""
) {
    fun toModel() = BrowserSession(
        id = id,
        fresh = kind == "fresh",
        profile = profile?.let { BrowserSession.ProfileRef(it.id, it.name) },
        control = BrowserControl.of(control),
        page = page.toModel(),
        width = viewport.width,
        height = viewport.height,
        taskId = taskId?.takeIf { it.isNotBlank() },
        createdAt = createdAt
    )
}

@Serializable
private data class SessionAnswer(val session: SessionWire)

@Serializable
private data class StepWire(val at: String = "", val kind: String = "action", val text: String = "", val ok: Boolean = true) {
    fun toModel() = BrowserStep(at, kind, text, ok)
}

@Serializable
private data class PendingWire(val kind: String = "", val id: String = "", val action: String = "", val detail: String = "", val reason: String = "") {
    fun toModel(): BrowserPending? = when (kind) {
        "approval" -> BrowserPending.Approval(id, action, detail)
        "user" -> BrowserPending.User(reason)
        else -> null
    }
}

@Serializable
private data class TaskWire(
    val id: String,
    val sessionId: String = "",
    val text: String = "",
    val status: String = "running",
    val ask: String = "auto",
    val createdAt: String = "",
    val updatedAt: String = "",
    val steps: List<StepWire> = emptyList(),
    val pending: PendingWire? = null,
    val result: String = ""
) {
    fun toModel() = BrowserTask(
        id, sessionId, text, BrowserTaskStatus.of(status), AskMode.of(ask), createdAt, updatedAt,
        steps.map { it.toModel() }, pending?.toModel(), result
    )
}

@Serializable
private data class TaskAnswer(val task: TaskWire)
