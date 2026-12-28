package io.github.ronganam.dana.data.models

/**
 * Something Dana suggests (server docs/looks.md, "An idea"): what and why, and up to three first steps ready to be
 * done with one tap, alternatives of each other, best first.
 */
data class Idea(
    val id: String,
    /** `reply`, `plan`, `money`…: an icon. */
    val kind: String,
    val title: String,
    val why: String = "",
    val sources: List<String> = emptyList(),
    /** `open`, `later`, `running`, `done`, `no`, `over`, `expired`. */
    val state: String = OPEN,
    val isNew: Boolean = false,
    /** Until when it is good for: "By tonight 18:05". */
    val byText: String = "",
    /** Markdown to read, when something was prepared to read. */
    val page: String = "",
    val steps: List<IdeaStep> = emptyList(),
    /** What went wrong the last time a step was tried; of one done, what was done. */
    val result: String = "",
    /** Put off: when it comes back, in words. */
    val laterText: String = "",
    /** Refused: why, in words. */
    val reason: String = ""
) {
    companion object {
        const val OPEN = "open"
        const val DONE = "done"
        const val NO = "no"
        /** The id of its card, for `POST /api/now/act`. */
        const val PREFIX = "idea:"
    }
}

/** One way to do it: every one of [calls] is shown before [button] is. */
data class IdeaStep(
    /** Names it among several. */
    val label: String,
    val button: String,
    /** It goes to other people. */
    val sends: Boolean = false,
    /** A message's words, which may be edited; null: nothing to edit. */
    val text: String? = null,
    val calls: List<IdeaCall> = emptyList()
)

/** One thing a step does, as its approval card says it. */
data class IdeaCall(val title: String, val bodyLabel: String = "", val body: String = "", val facts: List<Pair<String, String>> = emptyList())

/** When a put-off idea may come back. */
data class IdeaLater(val label: String, val until: String)

data class IdeaReason(val reason: String, val label: String)

/** What Dana suggests now (`line.ideas`), and the choices its "Later" and "No" give. */
data class LineIdeas(
    val count: Int = 0,
    val new: Int = 0,
    val items: List<Idea> = emptyList(),
    val later: List<IdeaLater> = emptyList(),
    val reasons: List<IdeaReason> = emptyList()
)

/** `GET /api/ideas`: those shown, put off, and what became of the last ones. */
data class IdeasAnswer(
    val shown: LineIdeas,
    val putOff: List<Idea>,
    val before: List<Idea>,
    /** Dana is going over everything now. */
    val running: Boolean,
    /** When she last did (ISO); null: never. */
    val last: String?
)
