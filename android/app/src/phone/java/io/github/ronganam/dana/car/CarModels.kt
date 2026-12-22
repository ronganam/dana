package io.github.ronganam.dana.car

import io.github.ronganam.dana.data.chat.approvalView
import io.github.ronganam.dana.data.connector.HeldCall
import io.github.ronganam.dana.data.connector.HeldCalls
import io.github.ronganam.dana.data.models.ApprovalWords
import io.github.ronganam.dana.data.models.CalendarEvent
import io.github.ronganam.dana.data.models.HomeControls
import io.github.ronganam.dana.ui.screens.now.DRAFT_ACTIONS
import io.github.ronganam.dana.ui.screens.now.HomeModel
import io.github.ronganam.dana.data.models.LiveActivity
import io.github.ronganam.dana.data.models.NowAction
import io.github.ronganam.dana.data.models.NowBlock
import io.github.ronganam.dana.data.models.NowItem
import io.github.ronganam.dana.data.models.NowPayload
import io.github.ronganam.dana.data.models.OpenLoop
import io.github.ronganam.dana.data.models.Task
import io.github.ronganam.dana.data.models.TodayLine
import io.github.ronganam.dana.ui.screens.day.DayModel
import java.time.Instant
import java.time.LocalDate
import java.time.LocalDateTime
import java.time.LocalTime
import java.time.OffsetDateTime
import java.time.ZoneId

/*
 * What the car screens show, as pure functions of the server's payloads (unit-tested; the screens
 * in this package only lay them out). Driving-safe on purpose: few rows ([MAX_ROWS]), short text,
 * nothing that needs reading at length.
 */

/** Rows per list while driving (the host may allow fewer: the screens take the smaller). */
const val MAX_ROWS = 6

/** The longest line a car row or message shows before it is cut. */
const val MAX_LINE = 90

/** [text] on one line, at most [max] characters (cut at a word, with "…"). */
fun short(text: String, max: Int = MAX_LINE): String {
    val one = text.replace(Regex("\\s+"), " ").trim()
    if (one.length <= max) return one
    val cut = one.take(max - 1)
    val space = cut.lastIndexOf(' ')
    return (if (space > max / 2) cut.take(space) else cut).trimEnd(',', '.', ';', ':', ' ') + "…"
}

// --- Today ----------------------------------------------------------------------------

/**
 * A row of the day in the car: something to answer ([actions]: at most 2 server actions, [fullDetail] shown
 * verbatim in its detail), or something ahead (no actions).
 */
data class NowRow(
    val id: String,
    val kind: String,
    val title: String,
    val detail: String,
    val actions: List<NowAction>,
    val fullDetail: String = detail,
    /** A connected app asks: only the no here, its yes on its card in the app (the detail says so). */
    val cardOnly: Boolean = false,
)

object CarNow {
    /** How many things ask and can be answered here (the Home tile's count; 0 shows none). */
    fun count(p: NowPayload, nowMs: Long = System.currentTimeMillis()): Int = asks(p, DayModel.line(p, LocalTime.now()), nowMs).size

    /**
     * The day's rows (server docs/day.md): what asks and can be answered here, then what is ahead; [max] at
     * most. Nothing that can wait, and nothing that takes the phone.
     */
    fun rows(p: NowPayload, max: Int = MAX_ROWS, nowMs: Long = System.currentTimeMillis()): List<NowRow> {
        val line = DayModel.line(p, LocalTime.now())
        val ahead = DayModel.ahead(line).map { g ->
            NowRow(g.key, "ahead", short(g.title), short(listOfNotNull(g.moment, g.at.ifEmpty { null }).joinToString(" · ")), emptyList())
        }
        return (asks(p, line, nowMs) + ahead).take(max)
    }

    /** A connected app's held calls (someone waits on them), then approvals, then the queue's order. */
    private fun asks(p: NowPayload, line: TodayLine, nowMs: Long): List<NowRow> {
        val cards = DayModel.cards(line, emptyList(), p.items, emptyList())
        return HeldCalls.waiting(p.held, nowMs).map { heldRow(it) } +
            (cards.approvals + cards.cards).map { row(it) }.filter { it.actions.isNotEmpty() }
    }

    /**
     * A held call as a car row: the approval in every surface's words ([CarApprovals]); its id
     * `held:<id>` answers it on its own route. Deny only: a connected app's request is approved on
     * its card in the app (server docs/connector.md, "Approve only on the card").
     */
    fun heldRow(call: HeldCall): NowRow {
        val a = CarApprovals.from("", "", call.card)
        return NowRow(HELD_PREFIX + call.id, "approval", short(a.title), short(a.message), listOf(NowAction("deny", a.no)), a.message,
            cardOnly = true)
    }

    /** A held call's row id prefix ([heldRow]). */
    const val HELD_PREFIX = "held:"

    fun row(item: NowItem): NowRow {
        val full = detail(item)
        return NowRow(item.id, item.kind, short(item.title), short(full), actions(item, full), full,
            cardOnly = item.kind == "approval" && item.asker.isNotBlank())
    }

    /** The line under the title: an approval's facts + text body, else Now's why. */
    fun detail(item: NowItem): String {
        if (item.kind == "approval") {
            val parts = mutableListOf<String>()
            item.blocks.forEach { block ->
                when (block) {
                    is NowBlock.Facts -> parts += block.items.map { it.trim() }.filter { it.isNotEmpty() }
                    is NowBlock.Text -> block.text.trim().takeIf { it.isNotEmpty() }?.let { parts += it }
                    else -> Unit
                }
            }
            if (parts.isNotEmpty()) return parts.joinToString(" · ")
        }
        return item.why
    }

    /**
     * Approve / Deny for an approval (Deny-only when cut or too long to read verbatim, or when a
     * connected app asks: approved on its card in the app); else up to 2 server actions.
     */
    fun actions(item: NowItem, fullDetail: String = detail(item)): List<NowAction> {
        val all = listOfNotNull(item.primary) + item.secondary
        val server = all.filter { !it.client && it.action !in CAR_SKIPS }
        if (item.kind == "approval") {
            val cut = item.asker.isNotBlank() || fullDetail.length > CarLive.MAX_COMMAND ||
                item.blocks.any { it is NowBlock.Text && it.text.trimEnd().endsWith("…") }
            val approve = if (cut) null else server.firstOrNull { it.action == "approve" }
            return listOfNotNull(approve, server.firstOrNull { it.action == "deny" })
        }
        return server.distinctBy { it.action }.take(2)
    }

    /** Actions that need a picker or a keyboard. */
    private val CAR_SKIPS = setOf("schedule", "reply", "edit", "open") + DRAFT_ACTIONS
}

// --- Approvals ---------------------------------------------------------------------------------

/**
 * A waiting call as the car shows and says it, in the words of every other surface
 * (`docs/design.md`, "Approval card"; [approvalView]): [title] the question naming the target
 * ("Send a WhatsApp to Gal?"), [message] the exact words it would send and its facts, [yes] /
 * [no] the server's button words ("Send" / "Don't send"). [checkable] false when the words are
 * too long to read whole on a car screen (or the server cut them), or [byApp]: only [no] is offered.
 * [byApp]: a connected app asks (the card's `asker`): approved only on its card in the app, never here.
 */
data class CarApproval(val title: String, val message: String, val yes: String, val no: String, val checkable: Boolean, val byApp: Boolean = false) {
    /** What the car says aloud: the question, then the words. */
    val spoken: String get() = if (message == title) title else "$title $message"
}

object CarApprovals {
    fun from(toolName: String, toolArgs: String, card: ApprovalWords?, reason: String = ""): CarApproval {
        val view = approvalView(toolName, toolArgs, card, reason)
        val facts = view.details.joinToString("\n") { (k, v) -> if (k.isBlank()) v.trim() else "${k.trim()}: ${v.trim()}" }
        val message = listOfNotNull(view.body?.trim()?.takeIf { it.isNotEmpty() }, facts.takeIf { it.isNotBlank() })
            .joinToString("\n").ifEmpty { view.title }
        val cut = message.length > CarLive.MAX_COMMAND || view.body?.trimEnd()?.endsWith("…") == true || message.trimEnd().endsWith("…")
        val byApp = card?.byApp == true
        return CarApproval(view.title, message, view.yes, view.no, checkable = !cut && !byApp, byApp = byApp)
    }
}

object CarWords {
    /**
     * The verb a failed action's line uses ("Couldn't send: …"): the button's own word in lower
     * case ("Send" → "send", "Turn on" → "turn on"); a no ("Don't send", "Keep it", "Deny") or
     * nothing → "answer".
     */
    fun failedVerb(label: String): String {
        val l = label.trim()
        if (l.isEmpty() || l.startsWith("Don") || l.startsWith("Keep") || l.equals("Deny", ignoreCase = true) || l.equals("No", ignoreCase = true)) {
            return "answer"
        }
        return l.replaceFirstChar { it.lowercaseChar() }
    }
}

// --- Home controls -----------------------------------------------------------------------------

/**
 * One pinned home control as a car row (server docs/access.md "Pinned home controls"):
 * [toggle] true when a row toggle switches it (lights, switches, covers… while available), else
 * the row only shows its state in words (a climate, a sensor). Driving-safe: on / off in the list
 * row only, nothing else.
 */
data class CarControl(val entityId: String, val name: String, val state: String, val on: Boolean, val toggle: Boolean)

object CarHome {
    /** The pinned tiles as rows, in the owner's order; [max] at most. */
    fun controls(home: HomeControls?, max: Int = MAX_ROWS): List<CarControl> =
        home?.pinned.orEmpty().take(max).map { t ->
            CarControl(t.entityId, short(t.name, 40), HomeModel.stateWords(t), t.isOn == true, t.canToggle && home?.reachable != false)
        }
}

// --- On the way ---------------------------------------------------------------------------

enum class WayKind { EVENT, CAR, PLACE, LOOP }

/** One "On the way" row. [navigateTo]: an address to hand to the navigation app; [at]: epoch ms of an event. */
data class WayItem(val kind: WayKind, val title: String, val detail: String, val navigateTo: String? = null, val at: Long? = null)

object CarWay {
    /** The start of [event] in epoch ms ([zone] for a time without offset); null when all-day or unreadable. */
    fun startMs(event: CalendarEvent, zone: ZoneId): Long? {
        if (event.allDay) return null
        return parseMs(event.start, zone)
    }

    fun parseMs(iso: String?, zone: ZoneId): Long? {
        val s = iso?.trim()?.takeIf { it.isNotEmpty() } ?: return null
        return runCatching { OffsetDateTime.parse(s).toInstant().toEpochMilli() }.getOrNull()
            ?: runCatching { Instant.parse(s).toEpochMilli() }.getOrNull()
            ?: runCatching { LocalDateTime.parse(s).atZone(zone).toInstant().toEpochMilli() }.getOrNull()
    }

    /** The next timed event starting from [now] (or under way for less than 10 minutes) within [withinMs]. */
    fun nextEvent(events: List<CalendarEvent>, now: Long, zone: ZoneId, withinMs: Long = 12 * HOUR): Pair<CalendarEvent, Long>? =
        events.mapNotNull { e -> startMs(e, zone)?.let { e to it } }
            .filter { (_, at) -> at >= now - 10 * MINUTE && at <= now + withinMs }
            .minByOrNull { it.second }

    /** Open reminders that fire in the car (getting in or out). */
    fun carReminders(tasks: List<Task>): List<Task> = tasks.filter { it.status == "needs_action" && it.triggers.car != null }

    /** Open reminders that fire at a place. */
    fun placeReminders(tasks: List<Task>): List<Task> =
        tasks.filter { it.status == "needs_action" && !it.triggers.location?.location.isNullOrBlank() }

    /** People waiting on the user (call them back while driving). */
    fun waitingOnMe(loops: List<OpenLoop>): List<OpenLoop> = loops.filter { it.waitingOnMe && it.who.isNotBlank() }

    /** A loop that is due: its deadline is today or past, or Dana already nudged about it. */
    fun isDue(loop: OpenLoop, today: LocalDate, zone: ZoneId): Boolean {
        if (loop.nudged) return true
        val d = loop.deadline.takeIf { it.isNotBlank() } ?: return false
        val date = runCatching { LocalDate.parse(d.take(10)) }.getOrNull()
            ?: parseMs(d, zone)?.let { Instant.ofEpochMilli(it).atZone(zone).toLocalDate() } ?: return false
        return !date.isAfter(today)
    }

    /**
     * The rows, in driving order: the next event (navigable when it has a place), reminders for the
     * car, reminders at places, people waiting on the user; [max] at most.
     */
    fun items(tasks: List<Task>, events: List<CalendarEvent>, loops: List<OpenLoop>, now: Long, zone: ZoneId, max: Int = MAX_ROWS): List<WayItem> {
        val rows = mutableListOf<WayItem>()
        nextEvent(events, now, zone)?.let { (e, at) ->
            rows += WayItem(WayKind.EVENT, short(e.title), short(e.location.orEmpty()), e.location?.takeIf { it.isNotBlank() }, at)
        }
        carReminders(tasks).forEach { rows += WayItem(WayKind.CAR, short(it.title), "") }
        placeReminders(tasks).forEach { rows += WayItem(WayKind.PLACE, short(it.title), short(it.triggers.location?.location.orEmpty())) }
        waitingOnMe(loops).forEach { rows += WayItem(WayKind.LOOP, short(it.who), short(it.title)) }
        return rows.take(max)
    }

    const val MINUTE = 60_000L
    const val HOUR = 60 * MINUTE
}

// --- Live ------------------------------------------------------------------------------------

/**
 * A coding agent's permission prompt on a live activity (server docs/live.md "agent sessions"):
 * the exact [command] and the answers it takes. [checkable] false when the command is too long to
 * show whole (the server cut it, or it is longer than a car screen should hold): Deny only.
 */
data class Permission(val command: String, val allow: String?, val always: String?, val deny: String, val checkable: Boolean)

/** A live row: [title] and [detail] as the activity shows now, [endsInMinutes] for a countdown. */
data class LiveRow(
    val id: String,
    val title: String,
    val detail: String,
    val icon: String,
    val countdownLabel: String,
    val endsInMinutes: Long?,
    val permission: Permission?,
    val serverActions: List<io.github.ronganam.dana.data.models.LiveAction>,
)

object CarLive {
    /** Longer than this, a command is not something to check while driving. */
    const val MAX_COMMAND = 240

    fun permission(a: LiveActivity): Permission? {
        val ids = a.actions.filter { it.kind == "server" }.map { it.id }
        val deny = ids.firstOrNull { it.startsWith("deny.") } ?: return null
        val allow = ids.firstOrNull { it.startsWith("allow.") }
        val always = ids.firstOrNull { it.startsWith("always.") }
        val command = a.text.trim()
        val checkable = allow != null && command.isNotEmpty() && command.length <= MAX_COMMAND && "(cut:" !in command
        return Permission(command, allow.takeIf { checkable }, always.takeIf { checkable }, deny, checkable)
    }

    /** Running activities, newest-updated first (the server's order), [max] at most. */
    fun rows(list: List<LiveActivity>, now: Long, max: Int = MAX_ROWS): List<LiveRow> =
        list.filter { !it.ended }.take(max).map { a ->
            val look = a.look()
            val minutes = look.countdown?.toMs?.let { to -> ((to - now).coerceAtLeast(0) + 59_999) / 60_000 }
            LiveRow(
                id = a.id, title = short(look.title), detail = short(listOf(look.text, look.context).filter { it.isNotBlank() }.joinToString(" · ")),
                icon = look.icon, countdownLabel = look.countdown?.label.orEmpty(), endsInMinutes = minutes,
                permission = permission(a),
                serverActions = a.actions.filter { it.kind == "server" && permission(a) == null }.take(2),
            )
        }
}

// --- The car brief ---------------------------------------------------------------------------

/** What the car brief says (empty: it stays quiet). */
data class BriefFacts(val approvals: Int, val carReminders: List<String>, val event: Pair<String, Long>?, val waiting: List<String>) {
    val isEmpty: Boolean get() = approvals == 0 && carReminders.isEmpty() && event == null && waiting.isEmpty()
}

object CarBriefRules {
    /** At most one brief an hour. */
    const val INTERVAL_MS = 60 * 60_000L

    fun due(lastAt: Long, now: Long): Boolean = lastAt <= 0 || now - lastAt >= INTERVAL_MS

    /** Approvals waiting, reminders for the car, the next event within 2 hours, people waiting on the user whose loop is due. */
    fun facts(now: NowPayload?, tasks: List<Task>, events: List<CalendarEvent>, loops: List<OpenLoop>, nowMs: Long, zone: ZoneId): BriefFacts {
        val today = Instant.ofEpochMilli(nowMs).atZone(zone).toLocalDate()
        return BriefFacts(
            approvals = (now?.items?.count { it.kind == "approval" } ?: 0) + HeldCalls.waiting(now?.held.orEmpty(), nowMs).size,
            carReminders = CarWay.carReminders(tasks).map { short(it.title, 60) }.take(3),
            event = CarWay.nextEvent(events, nowMs, zone, withinMs = 2 * CarWay.HOUR)?.let { (e, at) -> short(e.title, 60) to at },
            waiting = CarWay.waitingOnMe(loops).filter { CarWay.isDue(it, today, zone) }.map { it.who }.distinct().take(3),
        )
    }
}

// --- Listening ---------------------------------------------------------------------------------

/**
 * When an utterance from the car's microphone ends (it has no voice activity detection of its own):
 * speech is [speechRms] or louder for [speechMs]; after speech, [silenceMs] of quiet ends it; nothing
 * said within [waitMs] ends it with no speech; [maxMs] caps it. Feed it 16-bit little-endian mono PCM.
 */
class Endpointer(
    private val sampleRate: Int = 16_000,
    private val speechRms: Double = 900.0,
    private val speechMs: Long = 150,
    private val silenceMs: Long = 1_200,
    private val waitMs: Long = 7_000,
    private val maxMs: Long = 15_000,
) {
    enum class State { WAITING, SPEAKING, DONE, NO_SPEECH }

    var state = State.WAITING
        private set
    val heardSpeech: Boolean get() = state == State.SPEAKING || state == State.DONE
    private var elapsedMs = 0L
    private var loudMs = 0L
    private var quietMs = 0L

    /** Take [length] bytes of [pcm]; the state after them. */
    fun feed(pcm: ByteArray, length: Int = pcm.size): State {
        if (state == State.DONE || state == State.NO_SPEECH) return state
        val samples = length / 2
        if (samples == 0) return state
        var sum = 0.0
        for (i in 0 until samples) {
            val v = ((pcm[2 * i + 1].toInt() shl 8) or (pcm[2 * i].toInt() and 0xFF)).toShort().toDouble()
            sum += v * v
        }
        val rms = kotlin.math.sqrt(sum / samples)
        val ms = samples * 1000L / sampleRate
        elapsedMs += ms
        if (rms >= speechRms) { loudMs += ms; quietMs = 0 } else { quietMs += ms; if (state == State.WAITING) loudMs = 0 }
        if (state == State.WAITING && loudMs >= speechMs) state = State.SPEAKING
        state = when {
            state == State.SPEAKING && (quietMs >= silenceMs || elapsedMs >= maxMs) -> State.DONE
            state == State.WAITING && elapsedMs >= waitMs -> State.NO_SPEECH
            else -> state
        }
        return state
    }
}
