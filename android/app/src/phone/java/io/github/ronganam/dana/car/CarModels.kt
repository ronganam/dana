package io.github.ronganam.dana.car

import io.github.ronganam.dana.data.chat.approvalView
import io.github.ronganam.dana.data.connector.HeldCall
import io.github.ronganam.dana.data.connector.HeldCalls
import io.github.ronganam.dana.data.models.ApprovalWords
import io.github.ronganam.dana.data.models.HomeControls
import io.github.ronganam.dana.data.models.HomeTile
import io.github.ronganam.dana.data.models.LineItem
import io.github.ronganam.dana.data.models.LinePoint
import io.github.ronganam.dana.data.models.Loop
import io.github.ronganam.dana.data.models.NowBlock
import io.github.ronganam.dana.data.models.NowItem
import io.github.ronganam.dana.data.models.NowPayload
import io.github.ronganam.dana.data.models.ZoneItem
import io.github.ronganam.dana.ui.screens.day.DayModel
import io.github.ronganam.dana.ui.screens.now.HomeGlyph
import io.github.ronganam.dana.ui.screens.now.HomeModel
import java.net.URLEncoder
import java.time.Instant
import java.time.LocalDateTime
import java.time.LocalTime
import java.time.OffsetDateTime
import java.time.ZoneId

/*
 * What the car shows and says, as pure functions of the server's payloads (unit-tested; the screens in
 * this package only lay them out). The rules behind them: docs/car.md. Few rows, short words, and
 * whatever has to be known whole is said aloud, never left to be read.
 */

/** Rows per list while driving (the host may allow fewer: the screens take the smaller). */
const val MAX_ROWS = 6

/** Home buttons on one screen (the server sends the way in first). */
const val MAX_HOME = 8

/** The longest line a car row shows before it is cut. */
const val MAX_LINE = 90

private const val MINUTE = 60_000L
private const val HOUR = 60 * MINUTE

/** [text] on one line, at most [max] characters (cut at a word, with "…"). */
fun short(text: String, max: Int = MAX_LINE): String {
    val one = text.replace(Regex("\\s+"), " ").trim()
    if (one.length <= max) return one
    val cut = one.take(max - 1)
    val space = cut.lastIndexOf(' ')
    return (if (space > max / 2) cut.take(space) else cut).trimEnd(',', '.', ';', ':', ' ') + "…"
}

/** A server time in epoch ms ([zone] for one without an offset); null when it isn't one. */
fun parseMs(iso: String?, zone: ZoneId): Long? {
    val s = iso?.trim()?.replace(' ', 'T')?.takeIf { it.isNotEmpty() } ?: return null
    return runCatching { OffsetDateTime.parse(s).toInstant().toEpochMilli() }.getOrNull()
        ?: runCatching { LocalDateTime.parse(s).atZone(zone).toInstant().toEpochMilli() }.getOrNull()
}

// --- Approvals ---------------------------------------------------------------------------------

/**
 * A waiting call as the car shows and says it, in the words of every other surface (`docs/design.md`,
 * "Approval card"; [approvalView]): [title] the question naming the target ("Send a WhatsApp to Gal?"),
 * [message] the exact words it would send and its facts, [yes] / [no] the server's button words.
 * [checkable]: it can be approved here, because all of it is said aloud first; not when it is too long to
 * listen to or the server cut it, nor when a connected app asks ([byApp]: approved only on its card in
 * the app, server docs/connector.md "Approve only on the card"). The no is always offered.
 */
data class CarApproval(val title: String, val message: String, val yes: String, val no: String, val checkable: Boolean, val byApp: Boolean = false) {
    /** What the car says aloud: the question, then the words. */
    val spoken: String get() = if (message == title) title else "$title\n$message"
}

object CarApprovals {
    /** Longer than this is not for the ears. In step with the server's `SPOKEN_MAX_CHARS` (`core/approval_text.py`). */
    const val SPOKEN_MAX = 600

    fun from(toolName: String, toolArgs: String, card: ApprovalWords?, reason: String = ""): CarApproval {
        val view = approvalView(toolName, toolArgs, card, reason)
        val facts = view.details.joinToString("\n") { (k, v) -> if (k.isBlank()) v.trim() else "${k.trim()}: ${v.trim()}" }
        val message = listOfNotNull(view.body?.trim()?.takeIf { it.isNotEmpty() }, facts.takeIf { it.isNotBlank() })
            .joinToString("\n").ifEmpty { view.title }
        val cut = view.title.length + message.length > SPOKEN_MAX ||
            view.body?.trimEnd()?.endsWith("…") == true || message.trimEnd().endsWith("…")
        val byApp = card?.byApp == true
        // Without the server's card there are no words to vouch for: only the no.
        return CarApproval(view.title, message, view.yes, view.no, checkable = card != null && !cut && !byApp, byApp = byApp)
    }
}

// --- Drive -------------------------------------------------------------------------------------

enum class DriveKind { CATCH_UP, APPROVAL, REMINDER, EVENT, PLACE, SHOPPING }

/** What a tap on a Drive row does. */
sealed interface DriveTap {
    /** Dana says what matters most now, one thing at a time. */
    data object CatchUp : DriveTap
    /** The approval session [sessionId] waits on, said and answered. */
    data class Approve(val sessionId: String) : DriveTap
    /** A connected app's request: said, and only refused here. */
    data class Held(val call: HeldCall) : DriveTap
    data class Reminder(val taskId: String, val title: String, val goTo: String?) : DriveTap
    data class Navigate(val uri: String) : DriveTap
    /** Say this ([LineItem.note]: the shopping list) aloud. */
    data class Say(val text: String) : DriveTap
}

data class DriveRow(val key: String, val kind: DriveKind, val title: String, val detail: String, val tap: DriveTap?)

object CarGeo {
    /** A place as the navigation app takes it: the user's own zone by its name, else a search for [place]. */
    fun uri(place: String, zones: List<ZoneItem>): String? {
        val p = place.trim()
        // A meeting link is not somewhere to drive to.
        if (p.isEmpty() || "://" in p) return null
        val own = zones.firstOrNull { it.name.trim().equals(p, ignoreCase = true) }
        if (own?.latitude != null && own.longitude != null) return "geo:${own.latitude},${own.longitude}"
        return "geo:0,0?q=" + URLEncoder.encode(p.replace(Regex("\\s+"), " "), "UTF-8").replace("+", "%20")
    }
}

/**
 * The Drive tab: what this drive can use, most useful first. Catch-up; what waits for a yes or no; what
 * is due; the next event with its way there; what is for the car, for a place on the way, for getting
 * home. Nothing Dana does by herself, and nothing that needs reading.
 */
object CarDrive {
    fun rows(p: NowPayload?, loops: List<Loop>, zones: List<ZoneItem>, now: LocalTime, nowMs: Long, max: Int = MAX_ROWS): List<DriveRow> {
        val line = p?.let { DayModel.line(it, now) }
        val rows = mutableListOf<DriveRow>()
        if (p != null) {
            HeldCalls.waiting(p.held, nowMs).forEach { rows += heldRow(it) }
            p.items.filter { it.kind == "approval" }.mapNotNullTo(rows) { approvalRow(it) }
            p.items.filter { it.kind == "reminder" }.mapNotNullTo(rows) { dueRow(it) }
        }
        if (line != null) {
            val points = line.ahead
            val leave = points.flatMap { pt -> pt.items.filter(DayModel::isLeave).map { pt to it } }
            val ahead = points.flatMap { pt -> pt.items.filterNot { it.byDana || DayModel.isLeave(it) }.map { pt to it } }
            line.happening.firstOrNull { it.kind == "event" }?.let { i -> rows += eventRow("now:${i.ref?.id}", i, null, null, zones) }
            ahead.firstOrNull { (pt, i) -> i.kind == "event" && within(pt, now, EVENT_AHEAD_MIN) }?.let { (pt, i) ->
                rows += eventRow(pt.key, i, pt, leave.firstOrNull { (_, l) -> l.ref?.id != null && l.ref.id == i.ref?.id }?.first, zones)
            }
            ahead.filter { (pt, _) -> isMoment(pt) }.mapNotNullTo(rows) { (pt, i) -> momentRow(pt, i, zones) }
            ahead.filter { (pt, i) -> i.kind != "event" && !isMoment(pt) && within(pt, now, TIMED_AHEAD_MIN) }
                .mapNotNullTo(rows) { (pt, i) -> momentRow(pt, i, zones) }
        }
        val shown = rows.distinctBy { it.tap ?: it.key }.take(max - 1)
        return listOf(DriveRow("catch_up", DriveKind.CATCH_UP, "Catch me up", catchUpWords(rows, CarPeople.waiting(loops).size), DriveTap.CatchUp)) + shown
    }

    /** "2 to approve · 3 waiting for an answer"; says plainly when nothing does. */
    fun catchUpWords(rows: List<DriveRow>, people: Int): String {
        val approvals = rows.count { it.kind == DriveKind.APPROVAL }
        return listOfNotNull(
            approvals.takeIf { it > 0 }?.let { "$it to approve" },
            people.takeIf { it > 0 }?.let { if (it == 1) "1 person waits for an answer" else "$it people wait for an answer" },
        ).joinToString(" · ").ifEmpty { "What's new, and what's ahead" }
    }

    private fun heldRow(c: HeldCall) = CarApprovals.from("", "", c.card).let { a ->
        DriveRow("held:${c.id}", DriveKind.APPROVAL, short(a.title), "Approve it on your phone later", DriveTap.Held(c))
    }

    private fun approvalRow(i: NowItem): DriveRow? {
        val session = i.id.removePrefix("approval:").takeIf { it != i.id && it.isNotBlank() } ?: return null
        return DriveRow(i.id, DriveKind.APPROVAL, short(i.title), "Hear it, then say yes or no", DriveTap.Approve(session))
    }

    private fun dueRow(i: NowItem): DriveRow? {
        val task = i.ref?.takeIf { it.type == "task" }?.id ?: return null
        return DriveRow(i.id, DriveKind.REMINDER, short(i.title), short(i.why).ifEmpty { "Due" }, DriveTap.Reminder(task, i.title, null))
    }

    private fun eventRow(key: String, i: LineItem, at: LinePoint?, leave: LinePoint?, zones: List<ZoneItem>): DriveRow {
        val uri = i.note?.let { CarGeo.uri(it, zones) }
        val detail = listOfNotNull(
            if (at == null) "Now" else DayModel.timeWords(at).ifEmpty { null },
            leave?.time?.let { "leave at $it" },
            i.note?.trim()?.takeIf { uri != null },
        ).joinToString(" · ")
        return DriveRow("event:$key", DriveKind.EVENT, short(i.title), short(detail), uri?.let { DriveTap.Navigate(it) })
    }

    private fun momentRow(pt: LinePoint, i: LineItem, zones: List<ZoneItem>): DriveRow? {
        val whenWords = DayModel.whenWords(pt)
        if (i.kind == "shopping") {
            val list = i.note?.takeIf { it.isNotBlank() }
            return DriveRow("shopping", DriveKind.SHOPPING, short(i.title), short(list ?: whenWords), DriveTap.Say(listOfNotNull(i.title, list).joinToString(". ")))
        }
        val task = i.ref?.takeIf { it.type == "task" }?.id ?: return null
        val place = pt.key.removePrefix("arrive:").takeIf { it != pt.key }
        return DriveRow("${pt.key}:$task", if (place != null) DriveKind.PLACE else DriveKind.REMINDER, short(i.title), short(whenWords),
            DriveTap.Reminder(task, i.title, place?.let { ownPlace(it, zones) }))
    }

    /** Only a place Dana knows: a reminder's place is one of the user's own. */
    private fun ownPlace(name: String, zones: List<ZoneItem>): String? =
        CarGeo.uri(zones.firstOrNull { it.name.equals(name, ignoreCase = true) && it.latitude != null }?.name.orEmpty(), zones)

    /** A moment this drive can bring: getting in or out of the car, a place, the way home. */
    private fun isMoment(pt: LinePoint): Boolean =
        pt.key.startsWith("car:") || pt.key.startsWith("arrive:") || pt.key == "way_home" || pt.key == "home"

    private fun within(pt: LinePoint, now: LocalTime, minutes: Int): Boolean {
        val at = DayModel.minutesOf(pt.time) ?: return false
        return at - (now.hour * 60 + now.minute) in -10..minutes
    }

    private const val EVENT_AHEAD_MIN = 12 * 60
    private const val TIMED_AHEAD_MIN = 3 * 60
}

// --- People ------------------------------------------------------------------------------------

/** Someone waiting for the user: [ready] when Dana has an answer that can go as it is. */
data class PersonRow(val loop: Loop, val name: String, val detail: String, val ready: Boolean)

/** A person as the car says them: who, their words, and the answer ready to go. */
data class PersonWords(val said: String, val options: List<NowBlock.Draft.Option>)

object CarPeople {
    /** Who waits, one row each: those with an answer ready first, then the newest. */
    fun waiting(loops: List<Loop>): List<Loop> = loops
        .filter { it.isOpen && it.state != "snoozed" && it.onMe && it.proposal == null && it.who.isNotBlank() }
        .sortedWith(compareByDescending<Loop> { ready(it).isNotEmpty() }.thenByDescending { it.openedAt.orEmpty() })
        .distinctBy { it.personId ?: it.who }

    fun rows(loops: List<Loop>, nowMs: Long, zone: ZoneId, max: Int = MAX_ROWS): List<PersonRow> = waiting(loops).take(max).map { l ->
        val ready = ready(l).isNotEmpty()
        val how = if (l.source == "missed_call") (if (l.count > 1) "Called ${l.count} times" else "Missed call") else l.app
        PersonRow(l, short(l.who, 40), listOfNotNull(
            how.takeIf { it.isNotBlank() }, age(parseMs(l.openedAt, zone), nowMs), "answer ready".takeIf { ready },
        ).joinToString(" · "), ready)
    }

    /** The texts that can go as they are: nothing in them is still missing. */
    fun ready(l: Loop): List<NowBlock.Draft.Option> =
        l.draft?.takeIf { it.missing.isEmpty() }?.options?.filter { it.text.isNotBlank() && it.text.length <= CarApprovals.SPOKEN_MAX }?.take(2).orEmpty()

    fun words(l: Loop, nowMs: Long, zone: ZoneId): PersonWords {
        val when_ = age(parseMs(l.openedAt, zone), nowMs)
        val head = if (l.source == "missed_call") "${l.who} called${when_?.let { ", $it" }.orEmpty()}."
            else "${l.who}${l.app.takeIf { it.isNotBlank() }?.let { " on $it" }.orEmpty()}${when_?.let { ", $it" }.orEmpty()}:"
        val body = l.detail.trim().ifEmpty { l.title.trim() }.takeIf { it.isNotEmpty() && l.source != "missed_call" }?.let { short(it, SAID_MAX) }
        val options = ready(l)
        val answers = when (options.size) {
            0 -> null
            1 -> "Your answer would be:\n${options[0].text.trim()}"
            else -> options.mapIndexed { i, o -> "Answer ${i + 1}:\n${o.text.trim()}" }.joinToString("\n")
        }
        return PersonWords(listOfNotNull(head, body, answers).joinToString("\n"), options)
    }

    /** "just now", "20 min ago", "3 hours ago", "yesterday", "4 days ago"; null without a time. */
    fun age(at: Long?, nowMs: Long): String? {
        val ms = (nowMs - (at ?: return null)).coerceAtLeast(0)
        return when {
            ms < 2 * MINUTE -> "just now"
            ms < HOUR -> "${ms / MINUTE} min ago"
            ms < 24 * HOUR -> (ms / HOUR).let { if (it == 1L) "an hour ago" else "$it hours ago" }
            ms < 48 * HOUR -> "yesterday"
            else -> "${ms / (24 * HOUR)} days ago"
        }
    }

    /** Someone's words said aloud: the start of a long message is enough to know what it is about. */
    private const val SAID_MAX = 300
}

// --- Home --------------------------------------------------------------------------------------

/** One Home button: [glyph] and whether it is [on]; [canTap] false for a reading or while it can't be reached. */
data class CarTile(val entityId: String, val name: String, val state: String, val glyph: HomeGlyph, val on: Boolean, val canTap: Boolean)

object CarHome {
    fun tiles(home: HomeControls?, max: Int = MAX_HOME): List<CarTile> = home?.pinned.orEmpty().take(max).map { t ->
        CarTile(t.entityId, short(t.name, 30), HomeModel.stateWords(t), HomeModel.glyph(t.domain), t.isOn == true, t.canToggle && !t.unavailable && home?.reachable != false)
    }

    /** What a tap is doing until Home Assistant answers: "Opening…", "Turning off…". */
    fun doing(entityId: String, on: Boolean): String =
        if (entityId.startsWith("cover.")) (if (on) "Opening…" else "Closing…") else if (on) "Turning on…" else "Turning off…"

    /** A way in or a cover moves for a while: a second tap in that time would turn it back. */
    const val SETTLE_MS = 5_000L
}

// --- The car brief ---------------------------------------------------------------------------

/**
 * What the car says once when a drive starts (empty: it stays quiet): approvals waiting, the next event
 * within two hours, people with an answer ready or a question open since today. Not the reminders for
 * the car: those ring by themselves (push/CarReminders).
 */
data class BriefFacts(val approvals: Int, val event: Pair<String, String>?, val people: List<String>) {
    val isEmpty: Boolean get() = approvals == 0 && event == null && people.isEmpty()
}

object CarBriefRules {
    /** At most one brief an hour. */
    const val INTERVAL_MS = HOUR

    fun due(lastAt: Long, now: Long): Boolean = lastAt <= 0 || now - lastAt >= INTERVAL_MS

    fun facts(p: NowPayload?, loops: List<Loop>, now: LocalTime, nowMs: Long, zone: ZoneId): BriefFacts {
        val minute = now.hour * 60 + now.minute
        val event = p?.let { DayModel.line(it, now) }?.ahead.orEmpty()
            .firstNotNullOfOrNull { pt ->
                val at = DayModel.minutesOf(pt.time) ?: return@firstNotNullOfOrNull null
                pt.items.firstOrNull { it.kind == "event" && at - minute in 0..120 }?.let { short(it.title, 60) to pt.time.orEmpty() }
            }
        return BriefFacts(
            approvals = (p?.items?.count { it.kind == "approval" } ?: 0) + HeldCalls.waiting(p?.held.orEmpty(), nowMs).size,
            event = event,
            people = CarPeople.waiting(loops).filter { l -> parseMs(l.openedAt, zone)?.let { nowMs - it < 12 * HOUR } == true }.map { short(it.who, 30) }.take(3),
        )
    }
}

// --- Listening ---------------------------------------------------------------------------------

/**
 * When an utterance from the car's microphone ends (it has no voice detection of its own). A car is
 * loud and its noise changes with the road, so the level that counts as speech follows it: twice the
 * noise floor (the quiet fifth of the last three seconds), between [MIN_RMS] and [MAX_RMS]. Quiet after speech is a
 * level near the noise or far below the speech itself. After speech, [silenceMs] of quiet ends it;
 * nothing said within [waitMs] ends it with no speech; [maxMs] caps it. Feed it 16-bit little-endian mono PCM.
 */
class Endpointer(
    private val sampleRate: Int = 16_000,
    private val waitMs: Long = 7_000,
    private val speechMs: Long = 150,
    private val silenceMs: Long = 1_200,
    private val maxMs: Long = 30_000,
) {
    enum class State { WAITING, SPEAKING, DONE, NO_SPEECH }

    var state = State.WAITING
        private set
    val heardSpeech: Boolean get() = state == State.SPEAKING || state == State.DONE
    private var elapsedMs = 0L
    private var loudMs = 0L
    private var quietMs = 0L
    private var speechLevel = 0.0
    private val recent = ArrayDeque<Pair<Double, Long>>()
    private var recentMs = 0L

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
        val ms = (samples * 1000L / sampleRate).coerceAtLeast(1)
        elapsedMs += ms
        recent.addLast(rms to ms)
        recentMs += ms
        while (recentMs > FLOOR_MS && recent.size > 1) recentMs -= recent.removeFirst().second
        val noise = recent.map { it.first }.sorted()[recent.size / 5]
        val threshold = (noise * 2).coerceIn(MIN_RMS, MAX_RMS)
        if (state == State.WAITING) {
            if (rms >= threshold) loudMs += ms else loudMs = 0
            if (loudMs >= speechMs) { state = State.SPEAKING; speechLevel = rms }
        } else {
            // Long speech raises the "noise" it is measured against; the speech's own level keeps it honest.
            val quiet = rms < maxOf(minOf(threshold, speechLevel * 0.6), speechLevel * 0.3)
            if (quiet) quietMs += ms else { quietMs = 0; speechLevel = speechLevel * 0.9 + rms * 0.1 }
        }
        state = when {
            state == State.SPEAKING && (quietMs >= silenceMs || elapsedMs >= maxMs) -> State.DONE
            state == State.WAITING && elapsedMs >= waitMs -> State.NO_SPEECH
            else -> state
        }
        return state
    }

    private companion object {
        const val MIN_RMS = 400.0
        const val MAX_RMS = 1800.0
        const val FLOOR_MS = 3_000L
    }
}

// --- Speaking ----------------------------------------------------------------------------------

object CarWords {
    /** [text] as it should sound: Markdown marks, link targets and emoji dropped. */
    fun spoken(text: String): String = text
        .replace(Regex("\\[([^\\]]*)]\\([^)]*\\)"), "$1")
        .replace(Regex("https?://\\S+"), "")
        .replace(Regex("(?m)^\\s*[-•]\\s+"), "")
        .replace(Regex("[*_#`>]+"), "")
        .replace(Regex("[\\x{1F000}-\\x{1FAFF}\\x{2600}-\\x{27BF}\\x{FE0F}\\x{200E}\\x{200F}\\x{2066}-\\x{2069}]"), "")
        .replace(Regex("[ \\t]+"), " ")
        .replace(Regex("\\s*\\n\\s*"), "\n")
        .trim()

    /**
     * [text] the user is asked to send or allow, as it sounds: nothing is left out, a link is named by where it
     * leads ("a link to shop.example"), since a yes must not send something nobody heard.
     */
    fun exact(text: String): String = text
        .replace(Regex("\\[([^\\]]*)]\\((https?://[^)\\s]*)\\)")) { "${it.groupValues[1]}, ${linkTo(it.groupValues[2])}" }
        .replace(Regex("https?://\\S+")) { linkTo(it.value) }
        .replace(Regex("[*_`\\x{200E}\\x{200F}\\x{2066}-\\x{2069}]"), "")
        .replace(Regex("[ \\t]+"), " ")
        .replace(Regex("\\s*\\n\\s*"), "\n")
        .trim()

    private fun linkTo(url: String): String = "a link to " + url.substringAfter("://").substringBefore('/').substringBefore('?').substringBefore('#').removePrefix("www.")

    /** Whether Dana just asked something: the car listens for the answer. */
    fun asksBack(text: String): Boolean = spoken(text).trimEnd('"', '”', '\'', ')', ' ').endsWith("?")

    /** A run of [text] in one language ([tag] "" = the phone's own). */
    data class Segment(val text: String, val tag: String)

    /**
     * [text] cut where its script changes, so each part gets a voice that can say it ("Noa on WhatsApp:"
     * in the phone's language, the Hebrew words after it in Hebrew). A lone word of the other script
     * inside a sentence stays with it: the voices cope, and switching for one word sounds worse.
     */
    fun segments(text: String, exact: Boolean = false): List<Segment> {
        val out = mutableListOf<Segment>()
        for (line in (if (exact) exact(text) else spoken(text)).split('\n').filter { it.isNotBlank() }) {
            for (sentence in line.split(Regex("(?<=[.!?:])\\s+")).filter { it.isNotBlank() }) {
                val tag = tagOf(sentence) ?: out.lastOrNull()?.tag.orEmpty()
                val last = out.lastOrNull()
                if (last != null && last.tag == tag) out[out.size - 1] = Segment("${last.text}\n$sentence", tag) else out += Segment(sentence, tag)
            }
        }
        return out
    }

    /** The language of most of [s]'s letters; null when it has none. */
    private fun tagOf(s: String): String? {
        val counts = HashMap<String, Int>()
        for (c in s) if (c.isLetter()) {
            val tag = when (Character.UnicodeBlock.of(c)) {
                Character.UnicodeBlock.HEBREW -> "he-IL"
                Character.UnicodeBlock.ARABIC -> "ar"
                Character.UnicodeBlock.CYRILLIC -> "ru-RU"
                else -> ""
            }
            counts[tag] = (counts[tag] ?: 0) + 1
        }
        return counts.maxByOrNull { it.value }?.key
    }
}

/**
 * Dana's answer as it is written, given out a whole sentence at a time so the car starts talking early.
 * One per run: [delta] what became a sentence, [stepEnd] what was left when she turned to a tool,
 * [finish] what the final text still has that was not given out.
 */
class SentenceStream {
    private val text = StringBuilder()
    private var given = 0

    fun delta(d: String): String {
        text.append(d)
        val end = END.findAll(text, given).lastOrNull()?.range?.last ?: return ""
        return take(end + 1)
    }

    fun stepEnd(): String = take(text.length).also { text.clear(); given = 0 }

    fun finish(final: String): String {
        val said = text.substring(0, given)
        val whole = final.trim().ifEmpty { text.toString().trim() }
        text.clear(); given = 0
        // The final text is what was streamed; if it isn't, saying it whole beats leaving a part out.
        return if (whole.startsWith(said.trim())) whole.removePrefix(said.trim()).trim() else whole
    }

    private fun take(to: Int): String = text.substring(given, to).trim().also { given = to }

    private companion object {
        /** A sentence is over at its mark and the space after it ("7.30" is not one), or at a line's end. */
        val END = Regex("[.!?…]+[\"”')]*(?=\\s)|\\n")
    }
}

/** What Dana may open on the car's screen: only the navigation and the dialer, whatever the event says. */
fun carUri(action: String, uri: String): String? = when (action) {
    "navigate" -> uri.takeIf { it.startsWith("geo:") }
    "call" -> uri.takeIf { it.startsWith("tel:") }
    else -> null
}
