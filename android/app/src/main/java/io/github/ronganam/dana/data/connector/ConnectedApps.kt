package io.github.ronganam.dana.data.connector

import io.github.ronganam.dana.data.network.ApiClient
import io.github.ronganam.dana.data.network.ApiException
import io.github.ronganam.dana.data.network.ApiJson
import io.github.ronganam.dana.data.network.LenientList
import io.github.ronganam.dana.data.network.OptString
import io.github.ronganam.dana.data.watches.agoWords
import io.github.ronganam.dana.data.watches.dayTimeWords
import kotlinx.serialization.Serializable
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.put
import java.time.Instant
import java.time.OffsetDateTime
import java.time.ZonedDateTime

/*
 * The user's connected apps as the phone shows them (Settings → Connected apps; server
 * docs/connector.md, "Connected apps", "The switch", "Routes"): read-only, with the one switch
 * that pauses every app at once (admins). Adding, changing and removing an app stay on the web
 * page (`/#connector`).
 */

/** One connected app (an item of `GET /api/connector/apps` `apps`). */
data class ConnectedApp(
    val id: String,
    val name: String,
    /** `local` (the main listener) or `cloud` (Claude's apps, through the public door). */
    val kind: String,
    /** `read` or `act`: what it may do now (an app over the internet reads only while the server lets such apps only read). */
    val level: String,
    /** `on` or `paused` (the app's own state; the switch is apart). */
    val state: String,
    val expired: Boolean,
    val expiresAt: String?,
    val lastUsedAt: String?,
    val callsToday: Int,
    /** Ends within a week. */
    val endsSoon: Boolean,
    /** Why [level] is not the level the user chose (the server's sentence), or null when it is. */
    val levelNote: String? = null,
) {
    val cloud: Boolean get() = kind == "cloud"
}

/**
 * `GET /api/connector/apps`, the part the phone shows: the apps, whether the switch is on and, when the server lets
 * apps over the internet only read, its sentence saying so (`cloud.levels_why`).
 */
data class ConnectedApps(val apps: List<ConnectedApp>, val paused: Boolean, val cloudReadsOnly: String? = null)

/** `GET /api/connector/state` (admins): the switch, who changed it last and when, and what the public door refused. */
data class ConnectorState(
    val paused: Boolean,
    val changedAt: String?,
    /** The id of the user who changed it; null when it was the command line (or never changed). */
    val changedBy: String?,
    val refusedToday: Int,
    val refusedWeek: Int,
)

/** The words of the Connected apps page and its row in Settings. */
object ConnectorWords {
    /** The switch's one sentence. */
    const val PAUSE_HELP = "No connected app can use Dana until you turn this back on. Nothing is removed."

    /** The page's line on where the apps are managed. */
    const val MANAGE_ON_WEB = "Add, change or remove an app on the web page."

    /** The page's sentence while there is no app. */
    const val NONE = "No app is connected yet. Add Claude or Claude Code on the web page to let it use your Dana."

    /** Settings' row: the switch first (warm: something is stopped), else how many apps. */
    fun hubLine(apps: ConnectedApps?): String = when {
        apps == null -> "Apps that use your Dana"
        apps.paused -> "Paused · no app can use Dana"
        apps.apps.isEmpty() -> "None yet"
        else -> {
            val on = apps.apps.count { it.state == "on" && !it.expired }
            val n = apps.apps.size
            val count = if (n == 1) "1 app" else "$n apps"
            when (on) {
                n -> if (n == 1) "$count · on" else "$count · all on"
                0 -> "$count · none on"
                else -> "$count · $on on"
            }
        }
    }

    /** An app's state at its row's end: "On", "Paused", "Expired"; every app is "Paused" while the switch is on. */
    fun stateWords(app: ConnectedApp, switchedOff: Boolean): String = when {
        app.expired -> "Expired"
        switchedOff || app.state == "paused" -> "Paused"
        else -> "On"
    }

    /**
     * An app's line: "Reads only · over the internet · used 2 h ago" ("never used" before its first
     * call; "ends tomorrow 23:59" within its last week).
     */
    fun appLine(app: ConnectedApp, now: ZonedDateTime): String {
        val level = when {
            app.level == "act" -> "Reads and acts"
            app.level == "full" -> "Acts like Dana"
            app.levelNote != null -> "Reads only for now"
            else -> "Reads only"
        }
        val where = if (app.cloud) "over the internet" else "on your network"
        val used = epochMs(app.lastUsedAt)?.let { "used ${agoWords(it, now)}" } ?: "never used"
        val ends = if (app.endsSoon && !app.expired) epochMs(app.expiresAt)?.let { "ends ${dayTimeWords(Instant.ofEpochMilli(it).atZone(now.zone), now)}" } else null
        return listOfNotNull(level, where, used, ends).joinToString(" · ")
    }

    /**
     * Who turned the switch on and when, while it is on: "You paused them today 09:30", "Another
     * admin paused them yesterday 21:02", "Paused on the server today 09:30" (the command line).
     */
    fun pausedBy(state: ConnectorState, myId: String?, now: ZonedDateTime): String? {
        if (!state.paused) return null
        val at = epochMs(state.changedAt)?.let { " " + dayTimeWords(Instant.ofEpochMilli(it).atZone(now.zone), now) }.orEmpty()
        return when {
            state.changedBy.isNullOrBlank() -> "Paused on the server$at"
            state.changedBy == myId -> "You paused them$at"
            else -> "Another admin paused them$at"
        }
    }

    fun epochMs(iso: String?): Long? =
        iso?.takeIf { it.isNotBlank() }?.let { runCatching { OffsetDateTime.parse(it).toInstant().toEpochMilli() }.getOrNull() }
}

@Serializable
private data class ConnectedAppWire(
    val id: OptString = null,
    val name: OptString = null,
    val kind: OptString = null,
    val level: OptString = null,
    val levelNote: OptString = null,
    val state: OptString = null,
    val expired: Boolean = false,
    val expiresAt: OptString = null,
    val lastUsedAt: OptString = null,
    val callsToday: Int = 0,
    val endsSoon: Boolean = false,
) {
    fun toModel(): ConnectedApp? {
        val id = id ?: return null
        return ConnectedApp(
            id = id, name = name ?: "An app", kind = kind ?: "local", level = level ?: "read", levelNote = levelNote, state = state ?: "on",
            expired = expired, expiresAt = expiresAt, lastUsedAt = lastUsedAt, callsToday = callsToday, endsSoon = endsSoon,
        )
    }
}

@Serializable
private data class CloudWire(val levels: List<String>? = null, val levelsWhy: OptString = null)

@Serializable
private data class ConnectedAppsWire(
    val apps: LenientList<ConnectedAppWire> = emptyList(),
    val paused: Boolean = false,
    val cloud: CloudWire? = null,
)

@Serializable
private data class RefusedWire(val week: Int = 0, val today: Int = 0)

@Serializable
private data class ConnectorStateWire(
    val paused: Boolean = false,
    val changedAt: OptString = null,
    val changedBy: OptString = null,
    val refused: RefusedWire? = null,
)

/** The connector's routes the phone reads (`api.connector`). */
class ConnectorApi(private val http: ApiClient) {

    /** The user's apps and the switch; null when this server has no connector (404). */
    suspend fun apps(): ConnectedApps? {
        val r = http.result(http.request("/api/connector/apps"))
        if (r.code == 404) return null
        if (!r.ok) throw ApiException(r.code, r.error.ifBlank { "Couldn't read the connected apps (HTTP ${r.code})" })
        return parseApps(r.json())
    }

    /** The switch and its last change (admins); null for a member (403) or a server without it (404). */
    suspend fun state(): ConnectorState? {
        val r = http.result(http.request("/api/connector/state"))
        if (r.code == 403 || r.code == 404) return null
        if (!r.ok) throw ApiException(r.code, r.error.ifBlank { "Couldn't read the switch (HTTP ${r.code})" })
        return parseState(r.json())
    }

    /** Pause ([paused]) or resume every connected app (admins; a member gets 403); the switch as it now is. */
    suspend fun setPaused(paused: Boolean): ConnectorState {
        val r = http.call("PUT", "/api/connector/state", buildJsonObject { put("paused", paused) })
        if (!r.ok) throw ApiException(r.code, json(r.json(), "detail") ?: if (r.code == 403) "Only an admin can do that." else "That didn't work (HTTP ${r.code})")
        return parseState(r.json())
    }

    companion object {
        fun parseApps(json: JsonObject): ConnectedApps {
            val w = ApiJson.decodeFromJsonElement(ConnectedAppsWire.serializer(), json)
            val readsOnly = w.cloud?.takeIf { c -> c.levels != null && "act" !in c.levels }?.let { it.levelsWhy ?: "Apps over the internet only read." }
            return ConnectedApps(w.apps.mapNotNull { it.toModel() }, w.paused, readsOnly)
        }

        fun parseState(json: JsonObject): ConnectorState {
            val w = ApiJson.decodeFromJsonElement(ConnectorStateWire.serializer(), json)
            return ConnectorState(w.paused, w.changedAt, w.changedBy, w.refused?.today ?: 0, w.refused?.week ?: 0)
        }

        private fun json(o: JsonObject, key: String): String? =
            (o[key] as? kotlinx.serialization.json.JsonPrimitive)?.takeIf { it.isString }?.content?.takeIf { it.isNotBlank() }
    }
}
