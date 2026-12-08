package io.github.ronganam.dana.data.browser

/**
 * The browser add-on's objects (server docs/browser.md → Dana's API; wire:
 * `server/tests/fixtures/browser_web.json`), as the app uses them. Read from
 * the wire only in [BrowserApi].
 */

/** How often Dana asks before a step: `never` / `auto` / `always`. */
enum class AskMode(val wire: String, val label: String, val line: String) {
    NEVER("never", "Never ask", "Every step runs"),
    AUTO("auto", "Ask when it matters", "Before buying, sending, booking or changing an account"),
    ALWAYS("always", "Ask every step", "Before every click, typing or page change");

    companion object {
        fun of(wire: String?): AskMode = entries.firstOrNull { it.wire == wire } ?: AUTO
    }
}

/** The user's defaults: the ask mode, LAN access, the default session ("<profile id>", "fresh" or "" for the first profile). */
data class BrowserSettings(val ask: AskMode = AskMode.AUTO, val lan: Boolean = false, val defaultSession: String = "") {
    companion object {
        const val FRESH = "fresh"
    }
}

/** A persistent profile (cookies and sign-ins kept); [open]: a session of it is open. */
data class BrowserProfile(val id: String, val name: String, val createdAt: String, val lastUsedAt: String?, val open: Boolean)

data class BrowserTab(val id: String, val url: String, val title: String, val active: Boolean)

/** The active tab's page and the session's tabs. */
data class BrowserPage(val url: String = "", val title: String = "", val loading: Boolean = false, val tabs: List<BrowserTab> = emptyList()) {
    /** What to call it in a line: the title, else the host, else the address. */
    val label: String get() = title.ifBlank { host(url).ifBlank { url } }

    companion object {
        /** "shop.example" of "https://shop.example/cart"; "" for about:blank and the like. */
        fun host(url: String): String {
            val rest = url.substringAfter("://", "")
            return rest.substringBefore('/').substringBefore('?').substringBefore('#').substringAfter('@')
        }
    }
}

/** Who drives a session: Dana's browsing sub-agent or the user. */
enum class BrowserControl(val wire: String) {
    AGENT("agent"), USER("user");

    companion object {
        fun of(wire: String?): BrowserControl = if (wire == "user") USER else AGENT
    }
}

/** One open browser of the user. [profile] null: a sandbox (nothing kept). */
data class BrowserSession(
    val id: String,
    val fresh: Boolean,
    val profile: ProfileRef?,
    val control: BrowserControl,
    val page: BrowserPage,
    val width: Int,
    val height: Int,
    val taskId: String?,
    val createdAt: String
) {
    data class ProfileRef(val id: String, val name: String)

    /** "Default" or "Sandbox". */
    val name: String get() = profile?.name ?: "Sandbox"
}

enum class BrowserTaskStatus(val wire: String) {
    RUNNING("running"), NEEDS_APPROVAL("needs_approval"), NEEDS_USER("needs_user"), DONE("done"), FAILED("failed"), STOPPED("stopped");

    /** Still going (running, or waiting on the user). */
    val open: Boolean get() = this == RUNNING || this == NEEDS_APPROVAL || this == NEEDS_USER

    /** Waiting on the user. */
    val waits: Boolean get() = this == NEEDS_APPROVAL || this == NEEDS_USER

    val words: String get() = when (this) {
        RUNNING -> "Working"
        NEEDS_APPROVAL -> "Asks you"
        NEEDS_USER -> "Needs you"
        DONE -> "Done"
        FAILED -> "Failed"
        STOPPED -> "Stopped"
    }

    companion object {
        fun of(wire: String?): BrowserTaskStatus = entries.firstOrNull { it.wire == wire } ?: RUNNING
    }
}

/** One step of a task: `action`, `look`, `note`, `ask` or `user`. */
data class BrowserStep(val at: String, val kind: String, val text: String, val ok: Boolean)

/** What a task waits on. */
sealed interface BrowserPending {
    /** A step that asks first: [action] in words ("Click “Place order”"), [detail] the page it is on. */
    data class Approval(val id: String, val action: String, val detail: String) : BrowserPending
    /** Only a person can go on (sign in, a captcha…): [reason]. */
    data class User(val reason: String) : BrowserPending
}

data class BrowserTask(
    val id: String,
    val sessionId: String,
    val text: String,
    val status: BrowserTaskStatus,
    val ask: AskMode,
    val createdAt: String,
    val updatedAt: String,
    val steps: List<BrowserStep>,
    val pending: BrowserPending?,
    val result: String
)

/** `GET /api/browser`. */
data class BrowserOverview(
    val settings: BrowserSettings,
    val profiles: List<BrowserProfile>,
    val sessions: List<BrowserSession>,
    val tasks: List<BrowserTask>
) {
    fun session(id: String?): BrowserSession? = sessions.firstOrNull { it.id == id }
    fun task(id: String?): BrowserTask? = tasks.firstOrNull { it.id == id }

    /** The task shown with [session]: its own, else the newest of it. */
    fun taskOf(session: BrowserSession): BrowserTask? =
        task(session.taskId) ?: tasks.filter { it.sessionId == session.id }.maxByOrNull { it.updatedAt }

    /** This overview with [s] in place of its old copy (or added first). */
    fun with(s: BrowserSession): BrowserOverview =
        copy(sessions = if (sessions.any { it.id == s.id }) sessions.map { if (it.id == s.id) s else it } else listOf(s) + sessions)

    /** This overview with [t] in place of its old copy (or added first). */
    fun with(t: BrowserTask): BrowserOverview =
        copy(tasks = if (tasks.any { it.id == t.id }) tasks.map { if (it.id == t.id) t else it } else listOf(t) + tasks)

    fun without(sessionId: String): BrowserOverview = copy(sessions = sessions.filter { it.id != sessionId })

    /** The session to show first: the one whose task waits on the user, else one with a running task, newest task first. */
    fun active(): BrowserSession? {
        val open = tasks.filter { it.status.open }.sortedByDescending { it.updatedAt }
        val pick = open.firstOrNull { it.status.waits } ?: open.firstOrNull()
        return pick?.let { session(it.sessionId) }
    }
}

/** A message of the live view WebSocket (text frames; the binary ones are JPEG frames). */
sealed interface BrowserViewMessage {
    /** The page's size in CSS pixels (the frame may be scaled). */
    data class Viewport(val width: Int, val height: Int) : BrowserViewMessage
    data class Page(val page: BrowserPage) : BrowserViewMessage
    /** The session closed: the view ends. */
    data class Closed(val reason: String) : BrowserViewMessage
    data class Session(val session: BrowserSession) : BrowserViewMessage
    data class Task(val task: BrowserTask) : BrowserViewMessage
}
