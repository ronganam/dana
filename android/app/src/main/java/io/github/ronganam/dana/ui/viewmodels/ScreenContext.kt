package io.github.ronganam.dana.ui.viewmodels

/**
 * Something on screen that Dana should see with the next message
 * (`screen: {kind, id}` on `POST /api/assistant/message`, server
 * `docs/agent-actions.md` → On-screen context). [title] is only for the
 * "On screen · …" line.
 */
data class ScreenRef(val kind: String, val id: String, val title: String = "")

/**
 * What the shell has open, flattened so the mapping to a [ScreenRef] stays a
 * pure function (tested in `ScreenContextTest`).
 */
data class ShellSnapshot(
    val place: Place,
    /** The Day's open card: its id (`sug:12`, `task:…`), title and `ref`. */
    val nowItem: NowPick? = null,
    /** The reminder open in the editor. */
    val reminder: Pair<String, String>? = null,
    /** The open notification app: package, app name, newest waiting notification id. */
    val notifApp: NotifPick? = null,
    val library: LibraryItem? = null,
    /** The call open in Calls (id, title). */
    val call: Pair<String, String>? = null,
    /** The person open in People (id, name). */
    val person: Pair<String, String>? = null,
    /** The page drawn over the shell (it hides the place under it). */
    val fullPage: FullPage? = null,
    /** The idea open on the page of what Dana suggests (id, title), while that page is shown. */
    val idea: Pair<String, String>? = null,
    /** What Projects or Money has open ([ShellController.placeRef]). */
    val placeRef: ScreenRef? = null
) {
    data class NowPick(val id: String, val title: String, val refType: String?, val refId: String?)
    data class NotifPick(val packageName: String, val appName: String, val newestId: String?)
}

object ScreenContext {
    /** Kinds the server accepts in `screen`. */
    val KINDS = setOf("suggestion", "call", "task", "person", "notification", "idea", "transaction", "saving")

    /** A card → kind + id; approvals (their thread) and checks have none. */
    fun fromNowItem(itemId: String, refType: String?, refId: String?): Pair<String, String>? {
        val (prefix, rest) = itemId.substringBefore(':', "") to itemId.substringAfter(':', "")
        val byPrefix = when (prefix) {
            "sug" -> "suggestion"
            "task" -> "task"
            "notif" -> "notification"
            else -> null
        }
        if (byPrefix != null && rest.isNotBlank()) return byPrefix to rest
        if (refType in KINDS && !refId.isNullOrBlank()) return refType!! to refId
        return null
    }

    /** What is open in the shell right now, as Dana should see it. */
    fun forShell(s: ShellSnapshot): ScreenRef? = if (s.fullPage != null) null
    else if (s.idea != null) ScreenRef("idea", s.idea.first, s.idea.second)
    else when (s.place) {
        Place.DAY -> s.nowItem?.let { n ->
            fromNowItem(n.id, n.refType, n.refId)?.let { (k, id) -> ScreenRef(k, id, n.title) }
        }
        // An app page has no kind of its own: its newest waiting notification stands for it.
        Place.MESSAGES -> s.notifApp?.let { a -> a.newestId?.let { ScreenRef("notification", it, a.appName) } }
        Place.LIBRARY -> when (s.library) {
            LibraryItem.REMINDERS -> s.reminder?.let { (id, title) -> ScreenRef("task", id, title) }
            // Dana reads the shopping list with her own tool; it adds no context.
            LibraryItem.SHOPPING -> null
            LibraryItem.MONEY, LibraryItem.PROJECTS -> s.placeRef
            LibraryItem.CALLS -> s.call?.let { (id, title) -> ScreenRef("call", id, title) }
            LibraryItem.PEOPLE -> s.person?.let { (id, name) -> ScreenRef("person", id, name) }
            else -> null
        }
    }

    /**
     * The context a message carries. On the cover screen only what the
     * thread was opened from ([pinned]) counts; unfolded the pin wins while
     * the screen still shows what it was pinned over ([liveAtPin]), else what
     * is on screen ([live]) unless the owner dropped exactly that ([dropped]).
     */
    fun effective(stacked: Boolean, live: ScreenRef?, pinned: ScreenRef?, liveAtPin: ScreenRef?, dropped: ScreenRef?): ScreenRef? {
        if (stacked) return pinned
        if (pinned != null && live == liveAtPin) return pinned
        return live?.takeIf { it != dropped }
    }

    /** "a call", "a reminder"… for a pin whose title isn't known. */
    fun kindLabel(kind: String): String = when (kind) {
        "task" -> "A reminder"
        "call" -> "A call"
        "person" -> "A person"
        "notification" -> "A notification"
        "suggestion" -> "A suggestion"
        "idea" -> "Something Dana suggests"
        else -> kind.replaceFirstChar { it.uppercase() }
    }
}
