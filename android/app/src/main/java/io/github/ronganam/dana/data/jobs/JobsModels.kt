package io.github.ronganam.dana.data.jobs

/*
 * The jobs add-on's payloads (server docs/jobs.md, "Routes"; fixture
 * `server/tests/fixtures/jobs_web.json`), as the phone uses them. Parsed in
 * [JobsApi] (lenient: missing fields take the defaults below). Ids are text
 * (the server sends numbers; a Now card's ref sends the same id as a string).
 */

/** The chip the server picked ("Needs you" · needs), shown as it comes. */
data class JobChip(val label: String, val tone: String) {
    val kind: JobTone get() = JobTone.of(tone)
}

/** The chip tones the server sends (`chip_tones`); [OTHER] for one this build doesn't know. */
enum class JobTone(val wire: String) {
    NEEDS("needs"), WORKING("working"), WAITING("waiting"), OK("ok"), DONE("done"), STOPPED("stopped"), OTHER("");

    companion object {
        fun of(tone: String): JobTone = entries.firstOrNull { it.wire == tone && it != OTHER } ?: OTHER
    }
}

/** The next step: its words and, when it has one, its time ([whenLabel]: "Wed 19:00"). */
data class JobNext(val text: String, val whenIso: String?, val whenLabel: String)

/** One job as a row (`JobCard`): the list, Now's "Dana is on it", the top of its page. */
data class JobCard(
    val id: String,
    val title: String,
    /** Where it stands, one line. */
    val state: String,
    /** `active` · `done` · `stopped`. */
    val status: String,
    val chip: JobChip,
    /** `""` · `you` · `them`. */
    val waitingOn: String,
    /** With [waitingOn] `you`: what Dana needs, as a question. */
    val ask: String,
    /** A run is going on in the job's session. */
    val running: Boolean,
    val next: JobNext?,
    /** Local date or date-time it must be done by; null when none. */
    val due: String?,
    val dueLabel: String,
    val outcome: String,
    val closedAt: String?,
    val closedLabel: String,
    val updatedAt: String,
    /** The job's Dana path (`/jobs/12`). */
    val open: String,
) {
    val isActive: Boolean get() = status == "active"
    val isClosed: Boolean get() = !isActive
}

/** When Dana looks again on her own, and why. */
data class JobCheck(val at: String, val atLabel: String, val why: String)

/** Something the job waits for (a watch it owns): `waiting` · `happened` · `missed` · `cancelled` · `paused`. */
data class JobWait(
    val id: String,
    val condition: String,
    val until: String?,
    val untilLabel: String,
    val status: String,
    /** The watch's Dana path (`/watching/41`). */
    val open: String,
) {
    val isOpen: Boolean get() = status == "waiting"
}

/**
 * The approval card of a job's open prompt, in either shape the server sends:
 * core's approval words (`title` naming the target, `question`, `body`,
 * `facts`, `yes` / `no`) or the short one (`question`, `title`: the words it
 * would send, `lines`: "To: Noam").
 */
data class JobApprovalCard(
    val title: String = "",
    val question: String = "",
    val bodyLabel: String = "",
    val body: String = "",
    val facts: List<Pair<String, String>> = emptyList(),
    val lines: List<String> = emptyList(),
    val yes: String = "",
    val no: String = "",
)

/** The job's open prompt: an approval ([card]) or a choice among [options]. */
data class JobPending(
    /** `approval` · `selection`. */
    val kind: String,
    val callId: String,
    val question: String,
    val card: JobApprovalCard?,
    val options: List<String>,
    val multiple: Boolean,
) {
    val isApproval: Boolean get() = kind == "approval"
    val isSelection: Boolean get() = kind == "selection"
}

/**
 * One line of the timeline, newest first: the job's own steps (`s:41`) and
 * what Dana did for it (`a:<action log id>`, with its [outcome] and an Undo
 * while [undoId] is set).
 */
data class JobStep(
    val id: String,
    val at: String,
    val atLabel: String,
    /** `note` · `reply` · `you` · `event` · `start` · `done` · `stopped` · `reopened` · `stuck` · `action` · `approval`. */
    val kind: String,
    val text: String,
    val detail: String,
    /** `""` · `done` · `failed` · `asked` · `approved` · `denied` · `no_answer`. */
    val outcome: String,
    val undoId: String?,
)

/** One job in full (`GET /api/jobs/{id}`): its card plus the goal, check, waits, open prompt and timeline. */
data class Job(
    val card: JobCard,
    val goal: String,
    val sessionId: String,
    val createdAt: String,
    val check: JobCheck?,
    val waits: List<JobWait>,
    val pending: JobPending?,
    val timeline: List<JobStep>,
) {
    val id: String get() = card.id
}

data class JobCounts(val active: Int, val needsYou: Int)

/** A task Dana offered to take and the user said no to: she may offer it again. */
data class DeclinedOffer(val id: String, val title: String)

/** Dana's offers to take a task (server docs/jobs.md, "I can take this one"): [pausedUntil] after three times no (ISO). */
data class JobOffers(val on: Boolean = false, val pausedUntil: String? = null, val declined: List<DeclinedOffer> = emptyList())

/** `GET /api/jobs`: active jobs (those needing the user first), the last closed ones, the counts, and the offers. */
data class JobsList(val jobs: List<JobCard>, val closed: List<JobCard>, val counts: JobCounts, val offers: JobOffers = JobOffers()) {
    companion object {
        val EMPTY = JobsList(emptyList(), emptyList(), JobCounts(0, 0))
    }
}

/** `POST /api/jobs/{id}/tell` and `/answer`: the job as it is now, and the run that started (null when queued). */
data class JobRun(val job: Job, val runId: String?, val sessionId: String?)

/** `POST /api/jobs/{id}/act`: the job, and the undo of a done / stop (reopens it). */
data class JobActed(val job: Job, val undoId: String?)
