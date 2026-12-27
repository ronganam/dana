package io.github.ronganam.dana.data.watches

import io.github.ronganam.dana.data.network.ApiJson
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import java.time.Instant
import java.time.LocalDateTime
import java.time.ZonedDateTime
import java.time.format.DateTimeFormatter
import java.time.temporal.ChronoUnit
import java.util.Locale

/*
 * The Watching place in plain words (pure, no Android; the web's
 * `watches-core.js` says the same things): the list's sections, a row's one
 * line ("Money · tells you · 2 h ago"), the page's status line, what a watch
 * does as labelled steps, its limits, and what each check came to. No raw
 * values reach a row: identifiers read as words ("card_bill" → "card bill"),
 * time zones and ids stay out.
 */

/** The list's sections, in their order (empty ones left out by [watchSections]). */
enum class WatchSection(val title: String) {
    NeedsYou("Needs you"),
    Reminders("Reminders"),
    Watches("Watches"),
    Paused("Paused"),
    Ended("Done and ended"),
}

/** A scheduled watch (its kind says so, or every trigger is a time): it reads as a reminder. */
fun isScheduled(w: Watch): Boolean =
    w.kind == "reminder" || (w.parsed.triggers.isNotEmpty() && w.parsed.triggers.all { it.kind == "time" })

/**
 * The list's sections: [waiting] watches (a run waits for the owner) first,
 * then scheduled ones (next first), event watches (newest fire, then newest
 * made), paused, and done or expired last.
 */
fun watchSections(watches: List<Watch>, waiting: Set<String> = emptySet()): Map<WatchSection, List<Watch>> {
    val recent = compareByDescending<Watch> { it.lastFiredMs ?: 0L }.thenByDescending { it.createdMs ?: 0L }
    val open = watches.filter { it.id !in waiting }
    val out = linkedMapOf(
        WatchSection.NeedsYou to watches.filter { it.id in waiting },
        WatchSection.Reminders to open.filter { it.isActive && isScheduled(it) }
            .sortedWith(compareBy<Watch> { io.github.ronganam.dana.data.models.isoMillis(it.nextTime) ?: Long.MAX_VALUE }),
        WatchSection.Watches to open.filter { it.isActive && !isScheduled(it) }.sortedWith(recent),
        WatchSection.Paused to open.filter { it.isPaused }.sortedWith(recent),
        WatchSection.Ended to open.filter { it.isClosed }.sortedWith(recent),
    )
    return out.filterValues { it.isNotEmpty() }
}

/** The header's line: "3 active · 2 paused" ("Nothing watched yet" when there are none). */
fun kickerWords(watches: List<Watch>): String {
    if (watches.isEmpty()) return "Nothing watched yet"
    val active = watches.count { it.isActive }
    val paused = watches.count { it.isPaused }
    return listOfNotNull(if (active > 0) "$active active" else "None active", if (paused > 0) "$paused paused" else null).joinToString(" · ")
}

private val HM = DateTimeFormatter.ofPattern("HH:mm", Locale.ENGLISH)
private val DAY_DATE = DateTimeFormatter.ofPattern("EEE d MMM", Locale.ENGLISH)
private val DATE = DateTimeFormatter.ofPattern("d MMM", Locale.ENGLISH)
private val LONG_DAY = DateTimeFormatter.ofPattern("EEEE", Locale.ENGLISH)

/** "just now", "5 min ago", "3 h ago" (today), "yesterday", "4 days ago", else "9 Nov". */
fun agoWords(ms: Long, now: ZonedDateTime): String {
    val t = Instant.ofEpochMilli(ms).atZone(now.zone)
    val min = ChronoUnit.MINUTES.between(t, now)
    val days = ChronoUnit.DAYS.between(t.toLocalDate(), now.toLocalDate())
    return when {
        min < 1 -> "just now"
        min < 60 -> "$min min ago"
        days == 0L -> "${(min + 30) / 60} h ago"
        days == 1L -> "yesterday"
        days < 7 -> "$days days ago"
        else -> DATE.format(t)
    }
}

/** "today 20:30", "tomorrow 08:00", "yesterday 09:10", else "Tue 24 Nov 20:30". */
fun dayTimeWords(t: ZonedDateTime, now: ZonedDateTime): String {
    val days = ChronoUnit.DAYS.between(now.toLocalDate(), t.toLocalDate())
    val hm = HM.format(t)
    return when (days) {
        0L -> "today $hm"
        1L -> "tomorrow $hm"
        -1L -> "yesterday $hm"
        else -> "${DAY_DATE.format(t)} $hm"
    }
}

/** A spec's local "YYYY-MM-DD HH:MM" (or ISO) as a time in [now]'s zone; null when it is not one. */
internal fun specTime(s: String?, now: ZonedDateTime): ZonedDateTime? {
    if (s.isNullOrBlank()) return null
    val t = s.trim()
    runCatching { return LocalDateTime.parse(t.replace(' ', 'T').take(16)).atZone(now.zone) }
    return io.github.ronganam.dana.data.models.isoMillis(t)?.let { Instant.ofEpochMilli(it).atZone(now.zone) }
}

/** An identifier as words ("card_bill" → "card bill", "first_time" → "first time"); other text unchanged. */
fun humanize(v: String): String =
    if (Regex("^[a-z0-9]+(?:[_.][a-z0-9]+)+$").matches(v)) v.replace('_', ' ').replace('.', ' ') else v

/** [s] without parenthesised time zones ("(Asia/Jerusalem)"), which mean nothing to people. */
fun withoutZones(s: String): String = s.replace(Regex("\\s*\\((?:UTC|GMT|[A-Z][A-Za-z]+/[A-Za-z_/+-]+)\\)"), "").trim()

/** A time trigger in words: "Every day at 22:45", "Weekdays at 07:30", "Every Friday at 09:00", "Today 20:30". */
fun timeTriggerWords(t: WatchTrigger, now: ZonedDateTime): String {
    if (t.relativeTo != null) {
        val m = t.offsetMinutes ?: 0
        val amount = if (kotlin.math.abs(m) >= 60 && m % 60 == 0) "${kotlin.math.abs(m) / 60} h" else "${kotlin.math.abs(m)} min"
        return if (m == 0) "At the set time" else "$amount ${if (m < 0) "before" else "after"} the set time"
    }
    val at = specTime(t.at, now)
    val hm = at?.let { HM.format(it) }
    val tail = hm?.let { " at $it" }.orEmpty()
    return when (t.every) {
        "daily" -> "Every day$tail"
        "weekdays" -> "Weekdays$tail"
        "weekly" -> (at?.let { "Every ${LONG_DAY.format(it)}" } ?: "Every week") + tail
        "monthly" -> (at?.let { "Monthly on the ${it.dayOfMonth}${ordinal(it.dayOfMonth)}" } ?: "Every month") + tail
        null, "" -> at?.let { dayTimeWords(it, now).replaceFirstChar { c -> c.uppercase() } } ?: "At a set time"
        else -> humanize(t.every).replaceFirstChar { it.uppercase() } + tail
    }
}

private fun ordinal(n: Int): String = if (n % 100 in 11..13) "th" else when (n % 10) { 1 -> "st"; 2 -> "nd"; 3 -> "rd"; else -> "th" }

/** The app a trigger listens to ("WhatsApp"), when its rule names one. */
private fun appOf(t: WatchTrigger): String? =
    t.where.firstOrNull { it.field == "app" && it.op in setOf("eq", "contains", "in", "contains_any") }?.value
        ?.split('|')?.firstOrNull()?.trim()?.takeIf(String::isNotEmpty)

/** Where a watch listens, short, for its row: "Money", "WhatsApp", "Email", "Home", "Every day at 22:45". */
fun sourceLabel(spec: WatchSpec, now: ZonedDateTime): String {
    val t = spec.triggers.firstOrNull { it.kind == "event" } ?: spec.triggers.firstOrNull() ?: return "Nothing yet"
    if (t.kind == "time") return timeTriggerWords(t, now)
    val app = appOf(t)
    val type = t.eventType.orEmpty()
    return when {
        app != null && app.contains("home assistant", ignoreCase = true) -> "Home"
        app != null -> app
        type.contains("whatsapp") -> "WhatsApp"
        type.contains("telegram") -> "Telegram"
        type.startsWith("ha.") || type.startsWith("home") -> "Home"
        else -> when (sourceKind(t)) {
            SourceKind.Message -> "Messages"
            SourceKind.Email -> "Email"
            SourceKind.Notification -> "Notifications"
            SourceKind.Place -> "Places"
            SourceKind.Car -> "Car"
            SourceKind.Train -> "Train"
            SourceKind.Money -> "Money"
            SourceKind.Time -> "A set time"
            SourceKind.Task -> "Reminders"
            SourceKind.Call -> "Calls"
            SourceKind.Wake -> "Waking up"
            SourceKind.Home -> "Home"
            SourceKind.Page -> "Web page"
        }
    }
}

/** What a watch does when it fires, short and lower case for a row: "tells you", "asks you first" ([free]: a call it may make without asking). */
fun outcomeWords(a: WatchActionSpec?, free: Boolean = false): String {
    val asks = (a?.autonomy ?: "ask_first") == "ask_first"
    return when (a?.type) {
        null, "" -> "does nothing yet"
        "notify" -> "tells you"
        "agent" -> if (asks) "asks you first" else "acts, then tells you"
        "tool" -> if (free) "acts without asking" else if (asks) "asks you first" else "acts, then tells you"
        "create_task" -> "adds a reminder"
        "complete_task" -> "closes the task"
        else -> humanize(a.type).lowercase()
    }
}

/**
 * A watch's one line in the list: where it listens, the AI check when it has
 * one, what it does, and when it last fired: "Money · tells you · 2 h ago",
 * "WhatsApp · AI check · asks you first", "Every day at 22:45 · tells you"; a watch whose connected app can no
 * longer act: "Stays paused · Notes app can no longer act for you"; one Dana paused herself: "Web page · tells you ·
 * Dana paused it"; a followed page that never fired: "… · looked 20 min ago".
 */
fun rowWords(w: Watch, now: ZonedDateTime): String {
    // Made by a connected app that can no longer act: no switch on its row, so the row says why.
    if (w.cannotResume && !w.isActive) {
        val who = w.app?.name?.takeIf(String::isNotBlank)?.let { "\u2068$it\u2069" } ?: "Its app"
        return "Stays paused · $who can no longer act for you"
    }
    val spec = w.parsed
    val ai = spec.triggers.any { !it.semantic.isNullOrBlank() }
    val free = actsFreely(spec, w.standing)
    val acts = spec.onMatch.map { outcomeWords(it, free) }.distinct()
    return listOfNotNull(
        sourceLabel(spec, now),
        if (ai) "AI check" else null,
        acts.joinToString(", ").ifEmpty { outcomeWords(null) },
        // A reminder says when it comes next; a watch when it last fired.
        (if (w.isActive && isScheduled(w)) specTime(w.nextTime, now)?.let { "next ${dayTimeWords(it, now)}" } else null)
            ?: pausedWords(w)?.let { "Dana paused it" }
            ?: w.lastFiredMs?.let { agoWords(it, now) }
            ?: lookedWords(w, now),
    ).joinToString(" · ")
}

/** The page's status line: "Watching since 5 Dec · fired once · last 2 h ago" ("Paused · …", reminders "Set 5 Dec · … · next today 20:30"). */
fun statusWords(w: Watch, now: ZonedDateTime): String {
    val made = w.createdMs?.let { DATE.format(Instant.ofEpochMilli(it).atZone(now.zone)) }
    val head = when {
        w.isPaused -> "Paused"
        w.status == "done" -> "Done"
        w.isClosed -> "Ended"
        made == null -> "Watching"
        isScheduled(w) -> "Set $made"
        else -> "Watching since $made"
    }
    val next = if (w.isActive) specTime(w.nextTime, now)?.let { "next ${dayTimeWords(it, now)}" } else null
    return listOfNotNull(
        head,
        when (w.firesCount) { 0 -> "not fired yet"; 1 -> "fired once"; else -> "fired ${w.firesCount} times" },
        w.lastFiredMs?.let { "last ${agoWords(it, now)}" },
        next,
        lookedWords(w, now),
    ).joinToString(" · ")
}

/** "looked 20 min ago": when Dana last went to see what an active watch follows (a web page); null for the rest. */
private fun lookedWords(w: Watch, now: ZonedDateTime): String? = w.lookedMs?.takeIf { w.isActive }?.let { "looked ${agoWords(it, now)}" }

/** Why Dana paused a watch herself ("The page is gone…"); null for one the user paused, or one that is on. */
fun pausedWords(w: Watch): String? = w.pausedWhy?.takeIf { w.isPaused }

/** One call of "Without asking" in words (the web's `standingRows`): [button] asks for [turnOn]. */
data class StandingRow(val id: String, val title: String, val note: String, val button: String, val turnOn: Boolean)

fun standingRows(w: Watch): List<StandingRow> = w.standing.filter { it.id.isNotBlank() && it.words.isNotBlank() }.map { s ->
    StandingRow(
        s.id, s.words,
        note = listOf(if (s.on) "Done without asking" else "Asks you first", s.detail).filter(String::isNotBlank).joinToString(" · "),
        button = if (s.on) "Ask me again" else "Don't ask again",
        turnOn = !s.on,
    )
}

/**
 * Why a watch cannot be turned on (the web's `takeOverWords`): the connected app that made it can no longer act,
 * so it stays paused; null otherwise. The server's `service.ORPHAN` says the same when a stale screen asks.
 */
fun takeOverWords(w: Watch): String? {
    if (!w.cannotResume) return null
    val who = w.app?.name?.takeIf(String::isNotBlank)?.let { "“\u2068$it\u2069”" } ?: "A connected app that was removed"
    return "$who made this watch and can no longer act for you, so it stays paused: what it does was written by that app. " +
        "Delete it, or ask for a watch of your own."
}

/** Who asked for a watch, over its request (the web's `saidWords`): "You said", or the connected app that made it. */
fun saidLabel(w: Watch): String {
    val app = w.app ?: return "You said"
    return if (app.name.isNotBlank()) "Asked by \u2068${app.name}\u2069, a connected app" else "Asked by a connected app that was removed"
}

/** A noisy watch in words (the web's `noiseWords`): "Checked 680 times, fired 3", what it is narrowed to, the suggestion. */
data class NoiseWords(val line: String, val narrowed: String?, val suggestion: String?, val backedOff: Boolean, val auto: Boolean)

/** [NoiseWords] of a noisy watch, null otherwise. */
fun noiseWords(w: Watch): NoiseWords? {
    val n = w.noise?.takeIf { it.noisy } ?: return null
    val what = n.narrowed?.let { (it.words + it.sources).filter(String::isNotBlank).take(8) }.orEmpty()
    return NoiseWords(
        line = "Checked ${n.checks} times, fired ${if (n.fires == 1) "once" else n.fires.toString()}",
        narrowed = what.takeIf { it.isNotEmpty() }?.let { "Only checks messages with: ${it.joinToString(", ")}" },
        suggestion = n.suggestion?.takeIf(String::isNotBlank),
        backedOff = n.backedOff,
        auto = n.auto,
    )
}

/** One labelled step of what a watch does. */
enum class StepKind { When, Rule, Ai, Then, Deadline }

data class WatchStep(val kind: StepKind, val label: String, val lines: List<String>, val source: SourceKind = SourceKind.Notification)

/** A field as the subject of a sentence: "Who has “Studio”", where a short line says "With “Studio”". */
private fun subjectWord(field: String): String = when (field) {
    "counterparty", "person" -> "Who"
    "sender", "from" -> "Sender"
    "conversation" -> "Chat"
    else -> fieldWord(field)
}

/** One condition for the page's Rule step: "Amount is more than 500", "Kind is “card bill”". */
fun ruleConditionWords(c: WatchCondition): String {
    val v = c.value.orEmpty().split('|').joinToString("|") { humanize(it.trim()) }
    val q = "“\u2068$v\u2069”"
    if (c.field == "app") return "In ${c.value.orEmpty().split('|').joinToString(" or ") { "\u2068${it.trim()}\u2069" }}"
    val words = conditionWords(c.copy(value = v, value2 = c.value2?.let(::humanize)), subjectWord(c.field))
    // conditionWords says "Field: “a”, “b”" for lists; make it a sentence.
    return when (c.op) {
        "in", "contains_any" -> "${subjectWord(c.field)} is ${v.split('|').filter(String::isNotBlank).joinToString(" or ") { "“\u2068${it.trim()}\u2069”" }}"
        "eq" -> if (c.field == "amount" || c.field == "url" || words.startsWith("A ") || words.startsWith("In ") || words.startsWith("Not ")) words else "${subjectWord(c.field)} is $q"
        else -> words
    }
}

/** Whether every call the watch makes is one the user let it make without asking (the web's rule: all of them, or none is said). */
private fun actsFreely(spec: WatchSpec, standing: List<WatchStanding>): Boolean {
    val calls = (spec.onMatch + spec.onDeadline).count { it.type == "tool" }
    return calls > 0 && standing.count { it.on } >= calls
}

/** The page a trigger follows ("shop.example/lamp"), which the When step says and the Rule leaves out. */
private fun isAddress(c: WatchCondition) = c.field == "url" && c.op == "eq" && !c.value.isNullOrBlank()

/** What the When step already says: the page's address, and which way the money goes ("Money comes in"). */
private fun saidInWhen(c: WatchCondition, t: WatchTrigger) =
    isAddress(c) || (sourceKind(t) == SourceKind.Money && c.field == "direction" && c.op == "eq" && c.value in setOf("in", "out"))

/**
 * What a watch does, as labelled steps: When, Rule (when it says something), AI check (when there is one), Then, and
 * what happens at the deadline. [standing]: the calls it may make without asking, so Then says so.
 */
fun watchSteps(spec: WatchSpec, now: ZonedDateTime, standing: List<WatchStanding> = emptyList()): List<WatchStep> {
    val trigs = spec.triggers
    val free = actsFreely(spec, standing)
    val out = mutableListOf<WatchStep>()
    val first = trigs.firstOrNull { it.kind == "event" } ?: trigs.firstOrNull()
    val whens = trigs.map { t ->
        if (t.kind == "time") timeTriggerWords(t, now)
        else {
            // The page names the app as it is ("Home Assistant"); the row's short label may not.
            val src = appOf(t) ?: sourceLabel(spec.copy(triggers = listOf(t)), now)
            val type = t.eventType.orEmpty()
            when {
                type == "phone.notification.received" && sourceKind(t) == SourceKind.Message -> "A $src message"
                type == "phone.notification.received" -> "A $src notification"
                else -> sourceWordsOf(t, src)
            }
        }
    }.distinct()
    out += WatchStep(StepKind.When, "When", whens.ifEmpty { listOf("Nothing yet") }, sourceKind(first))
    val rules = trigs.filter { it.kind != "time" }.mapNotNull { t ->
        val bits = mutableListOf<String>()
        val conds = t.where.filter { !saidInWhen(it, t) && (it.field != "app" || appOf(t) == null) }.map(::ruleConditionWords)
        if (conds.isNotEmpty()) bits += conds.joinToString(", ")
        if (t.keywords.isNotEmpty()) bits += "mentions " + t.keywords.joinToString(" or ") { "“\u2068$it\u2069”" }
        t.during?.split("-")?.takeIf { it.size == 2 }?.let { bits += "between ${it[0].trim()} and ${it[1].trim()}" }
        bits.joinToString(" · ").takeIf { it.isNotEmpty() }?.replaceFirstChar { it.uppercase() }
    }
    if (rules.isNotEmpty()) out += WatchStep(StepKind.Rule, "Rule", rules)
    val sem = trigs.mapNotNull { it.semantic?.trim()?.takeIf(String::isNotEmpty) }
    if (sem.isNotEmpty()) out += WatchStep(StepKind.Ai, "AI check", sem.map(::withoutZones))
    out += WatchStep(StepKind.Then, "Then", spec.onMatch.map { thenWords(it, free) }.ifEmpty { listOf("Nothing to do yet") })
    val dl = spec.onDeadline.map { thenWords(it, free) }
    if (dl.isNotEmpty()) out += WatchStep(StepKind.Deadline, "If nothing happens by the end", dl)
    return out
}

private fun sourceWordsOf(t: WatchTrigger, src: String): String = when (sourceKind(t)) {
    SourceKind.Money -> when (t.where.firstOrNull { it.field == "direction" }?.value) { "out" -> "Money goes out"; "in" -> "Money comes in"; else -> "A transaction" }
    SourceKind.Email -> "An email"
    SourceKind.Place -> {
        val zone = t.where.firstOrNull { it.field == "zone" || it.field == "target" }?.value ?: "a place"
        when (t.where.firstOrNull { it.field == "action" }?.value) { "leave" -> "You leave $zone"; "arrive" -> "You arrive at $zone"; else -> "You're at $zone" }
    }
    SourceKind.Car -> when (t.where.firstOrNull { it.field == "action" }?.value) { "enter" -> "You get in the car"; "leave" -> "You leave the car"; else -> "The car" }
    SourceKind.Train -> when (t.where.firstOrNull { it.field == "action" }?.value) { "enter" -> "You are on the train"; "leave" -> "You are off the train"; else -> "The train" }
    SourceKind.Task -> if (t.eventType.orEmpty().endsWith("completed")) "A task is done" else "A task is added"
    SourceKind.Call -> "A call ends"
    SourceKind.Wake -> "You wake up"
    SourceKind.Message -> "A $src message"
    SourceKind.Home -> "Something at home"
    SourceKind.Page -> t.where.firstOrNull(::isAddress)?.let { "The page \u2068${it.value.orEmpty().trim().substringAfter("://").removeSuffix("/")}\u2069 changes" } ?: "A web page changes"
    else -> src
}

private val FIELD = Regex("\\{+[^{}]*\\}+")

/** A text with places the event fills in ("{sender}: {text}") as a person reads it, each one "…"; null when it is only those. */
private fun plainText(text: String?): String? {
    val s = text.orEmpty().replace(Regex("\\s+"), " ").trim()
    return if (FIELD.replace(s, "").any(Char::isLetterOrDigit)) FIELD.replace(s, "…") else null
}

/** A tool's call in words: its name, and what it is about when an argument says it: "Add task “Take the bins out”". */
private fun callWords(a: WatchActionSpec): String {
    val name = a.tool?.takeIf(String::isNotBlank)?.let(::toolWords) ?: return "Acts for you"
    val args = a.argsJson?.let { runCatching { ApiJson.parseToJsonElement(it) as? JsonObject }.getOrNull() }
    val about = listOf("title", "text", "message", "name", "item").firstNotNullOfOrNull { k ->
        plainText((args?.get(k) as? JsonPrimitive)?.takeIf { it.isString }?.content)
    }
    return name + about?.let { " “\u2068$it\u2069”" }.orEmpty()
}

/** An action in a sentence for the page: "Tells you “Rent arrived”", "Dana: Ask Jamie … (asks you first)", "Add task “Pay rent” (without asking)" ([free]). */
fun thenWords(a: WatchActionSpec, free: Boolean = false): String {
    val asks = (a.autonomy ?: "ask_first") == "ask_first"
    val ask = if (asks) " (asks you first)" else " (then tells you)"
    return when (a.type) {
        "notify" -> plainText(a.text)?.let { "Tells you “\u2068${withoutZones(it)}\u2069”" } ?: if (a.text.isNullOrBlank()) "Tells you" else "Tells you what happened"
        "agent" -> (plainText(a.instructions)?.let { "Dana: ${withoutZones(it)}" } ?: "Dana acts") + ask
        "tool" -> callWords(a) + if (free) " (without asking)" else ask
        "create_task" -> plainText(a.text)?.let { "Adds the reminder “\u2068$it\u2069”" } ?: "Adds a reminder"
        "complete_task" -> "Closes the task"
        else -> humanize(a.type).replaceFirstChar { it.uppercase() }
    }
}

/** The steps' footnote: "Runs until Sat 26 Dec 15:04 · at most once every 10 min" (null when it has no limits). */
fun limitWords(spec: WatchSpec, now: ZonedDateTime): String? {
    val until = specTime(spec.windowEnd, now)?.let { "Runs until ${dayTimeWords(it, now)}" }
    val from = specTime(spec.windowStart, now)?.takeIf { it.isAfter(now) }?.let { "starts ${dayTimeWords(it, now)}" }
    val once = if (spec.repeat == "once") "fires once" else null
    val cool = spec.cooldownMinutes?.takeIf { it > 0 }?.let { m ->
        "at most once every " + if (m >= 60 && m % 60 == 0) "${m / 60} h" else "$m min"
    }
    val parts = listOfNotNull(until, from, once, cool)
    return parts.takeIf { it.isNotEmpty() }?.joinToString(" · ")?.replaceFirstChar { it.uppercase() }
}

/** How a check ended, for "What it did". */
enum class CheckOutcome { Fired, Waiting, Failed, Missed, Held }

/** A check in words: its outcome and one line saying what came of it. */
data class CheckWords(val outcome: CheckOutcome, val line: String)

/**
 * What a check came to: a fire says what it did ("Told you", "Waiting for
 * your OK", "Couldn't send: …"); a miss says why ("Didn't match · Amount was 120").
 */
fun checkWords(row: TraceRow, fire: WatchFire?): CheckWords {
    if (row.outcome == "fired" || fire != null) {
        val actions = fire?.actions.orEmpty()
        val failed = actions.firstOrNull { it.status == "failed" }
        if (failed != null) return CheckWords(CheckOutcome.Failed, "Couldn't ${verbOf(failed.type)}" + failed.detail.takeIf(String::isNotBlank)?.let { ": ${it.trim().trimEnd('.')}" }.orEmpty())
        if (actions.any { it.status == "held" }) return CheckWords(CheckOutcome.Waiting, "Waiting for your OK")
        val done = actions.filter { it.status != "skipped" }.map { pastOf(it.type) }.distinct()
        return CheckWords(CheckOutcome.Fired, done.joinToString(", ").ifEmpty { if (actions.isNotEmpty()) "Fired, nothing to do" else "Fired" })
    }
    return when (row.outcome) {
        "semantic_failed" -> CheckWords(CheckOutcome.Failed, "Couldn't check it: the AI check didn't answer")
        "cooldown", "repeat", "skipped", "narrowed", "backoff" -> CheckWords(CheckOutcome.Held, "Held back" + reasonWords(row).takeIf(String::isNotBlank)?.let { " · $it" }.orEmpty())
        "semantic_no" -> CheckWords(CheckOutcome.Missed, "The AI check said no" + reasonWords(row).takeIf(String::isNotBlank)?.let { " · $it" }.orEmpty())
        "semantic_yes" -> CheckWords(CheckOutcome.Fired, "The AI check said yes")
        else -> CheckWords(CheckOutcome.Missed, "Didn't match" + reasonWords(row).takeIf(String::isNotBlank)?.let { " · ${humanizeQuoted(it)}" }.orEmpty())
    }
}

/** Identifiers inside quotes read as words ("“card_bill”" → "“card bill”"). */
private fun humanizeQuoted(s: String): String = Regex("“\u2068?([a-z0-9_.]+)\u2069?”").replace(s) { m -> "“\u2068${humanize(m.groupValues[1])}\u2069”" }

private fun verbOf(type: String): String = when (type) {
    "notify" -> "tell you"
    "create_task" -> "add the reminder"
    "complete_task" -> "close the task"
    "agent", "tool" -> "do it"
    else -> "do it"
}

private fun pastOf(type: String): String = when (type) {
    "notify" -> "Told you"
    "create_task" -> "Added a reminder"
    "complete_task" -> "Closed the task"
    "agent", "tool" -> "Dana did it"
    else -> "Done"
}

/** The fire a "fired" check made (the same moment, give or take a few seconds). */
fun fireOf(r: TraceRow, fires: List<WatchFire>): WatchFire? {
    if (r.outcome != "fired") return null
    val at = r.atMs ?: return null
    return fires.firstOrNull { f -> f.atMs?.let { kotlin.math.abs(it - at) < 5_000 } == true && (f.triggerId == null || f.triggerId == r.triggerId) }
}

/**
 * "What it did": the checks worth a row, newest first: every fire and
 * failure, then the latest misses up to [misses] (far misses never).
 */
fun didRows(trace: List<TraceRow>, misses: Int = 5): List<TraceRow> {
    val sorted = trace.filter { it.outcome != "unstored" }.sortedByDescending { it.atMs ?: 0L }
    val loud = setOf("fired", "semantic_failed", "semantic_yes")
    var left = misses
    return sorted.filter { r -> if (r.outcome in loud) true else if (left > 0) { left--; true } else false }
}
