package io.github.ronganam.dana.ui.screens.notifications

import io.github.ronganam.dana.data.models.CallSuggestion
import io.github.ronganam.dana.data.models.NotificationCounts
import io.github.ronganam.dana.data.models.NowBlock
import io.github.ronganam.dana.data.models.PhoneNotification
import io.github.ronganam.dana.ui.theme.Hue
import java.time.Instant
import java.time.LocalDate
import java.time.ZoneOffset

/**
 * Messages' pure part: the same product as the web's
 * (`server/addons/phone/web/inbox-core.js`, `DanaInboxCore`): the views, the
 * default view's sections, what a row says, tiles' initials and hues, times
 * in words on the writer's clock. Tested by `InboxModelTest`, which mirrors
 * `server/addons/phone/tests/test_web_inbox.mjs`.
 */
object InboxModel {

    /** Messages' views (the web's `VIEWS`). [status] / [bucket]: the `GET /api/notifications` query; [count]: which count the tab shows. */
    enum class View(val id: String, val label: String, val status: String?, val bucket: String?, val count: ((NotificationCounts) -> Int)?) {
        INBOX("inbox", "Messages", "active", null, null),
        TO_CLEAR("dismiss", "To clear", "active", "dismiss", { it.dismiss }),
        SNOOZED("snoozed", "Snoozed", "snoozed", null, { it.snoozed }),
        DISMISSED("history", "Dismissed", "dismissed", null, null),
        CHOICES("choices", "Your choices", null, null, null);
    }

    private val OLD_VIEWS = mapOf("needs" to "inbox", "all" to "inbox")

    /** A view the Inbox knows (an old or unknown stored one → [View.INBOX]). */
    fun viewOf(stored: String?): View {
        val id = OLD_VIEWS[stored] ?: stored
        return View.entries.firstOrNull { it.id == id } ?: View.INBOX
    }

    /** How Dana treats an app (`POST /api/notifications/rules` `action`), in the web's words. */
    data class Rule(val action: String, val label: String, val hint: String)

    val RULES = listOf(
        Rule("none", "Dana decides", "Sorted one by one."),
        Rule("important", "Always needs me", "Always goes to Needs you."),
        Rule("alert", "Alert me", "Needs you, and the full-screen alert on your phone."),
        Rule("mute", "Suggest clearing", "Straight to To clear, without asking the model.")
    )

    /** A stored rule action → one of [RULES] (unknown → Dana decides). */
    fun ruleOf(action: String?): Rule = RULES.firstOrNull { it.action == action } ?: RULES[0]

    // --- Tiles -------------------------------------------------------------------------

    private val KIND_HUES = listOf(
        Regex("whatsapp|telegram|messag|sms|signal|chat", RegexOption.IGNORE_CASE) to Hue.TEAL,
        Regex("calendar|mail", RegexOption.IGNORE_CASE) to Hue.SKY,
        Regex("dialer|phone|call", RegexOption.IGNORE_CASE) to Hue.SAGE,
        Regex("contact", RegexOption.IGNORE_CASE) to Hue.PLUM
    )
    private val HUES = listOf(Hue.AMBER, Hue.SAGE, Hue.TEAL, Hue.SKY, Hue.PLUM, Hue.ROSE)

    /** An app's tile hue: messaging teal, calendar and mail sky, calls sage, contacts plum; anything else steady from its name. */
    fun hue(s: String?): Hue = KIND_HUES.firstOrNull { it.first.containsMatchIn(s.orEmpty()) }?.second ?: nameHue(s)

    /** A steady hue from a name (the web's hash: h = (h·31 + code point) mod 997). */
    fun nameHue(s: String?): Hue {
        var h = 0
        s.orEmpty().codePoints().forEach { c -> h = (h * 31 + c) % 997 }
        return HUES[h % HUES.size]
    }

    private val WORD_HAS_LETTER = Regex("[\\p{L}\\p{N}]")
    private val LEADING_SYMBOLS = Regex("^[^\\p{L}\\p{N}]+")

    /** One or two letters for a name's tile ("Riley Brooks" → "RB", "גל" → "ג", "  " → "?"). */
    fun initials(name: String?): String {
        val words = name.orEmpty().trim().split(Regex("\\s+")).filter { WORD_HAS_LETTER.containsMatchIn(it) }
        if (words.isEmpty()) return "?"
        fun first(w: String): String {
            val s = w.replace(LEADING_SYMBOLS, "")
            return if (s.isEmpty()) "" else String(Character.toChars(s.codePointAt(0)))
        }
        val out = if (words.size > 1) first(words.first()) + first(words.last()) else first(words.first())
        return out.uppercase().ifEmpty { "?" }
    }

    /** The app's name, else the last part of its package, else "App". */
    fun appName(appName: String?, packageName: String?): String =
        appName?.takeIf { it.isNotBlank() && it != packageName }
            ?: packageName?.substringAfterLast('.')?.takeIf { it.isNotBlank() }
            ?: appName?.takeIf { it.isNotBlank() }
            ?: "App"

    fun appName(n: PhoneNotification): String = appName(n.appName, n.packageName)

    // --- Rows --------------------------------------------------------------------------

    data class RowText(val title: String, val line: String)

    private val SPACES = Regex("\\s+")

    /**
     * A row's two lines: the title is who it is from (the conversation for a
     * group, else the sender), else the notification's own title, else the
     * app; the line is what it says (in a group "Sender: text"; the
     * notification's own title before its text when it is not the sender).
     */
    fun rowText(sender: String?, conversation: String?, isGroup: Boolean, title: String?, text: String?, app: String): RowText {
        val s = sender.orEmpty().trim()
        val convo = conversation.orEmpty().trim()
        val own = title.orEmpty().trim()
        val body = text.orEmpty().replace(SPACES, " ").trim()
        val group = isGroup || (convo.isNotEmpty() && s.isNotEmpty() && convo != s)
        val t = (if (group) convo.ifEmpty { null } else null) ?: s.ifEmpty { null } ?: convo.ifEmpty { null } ?: own.ifEmpty { null } ?: app
        val parts = mutableListOf<String>()
        if (own.isNotEmpty() && own != t && own != s) parts += own
        if (body.isNotEmpty() && body != t) parts += if (group && s.isNotEmpty() && s != t) "$s: $body" else body
        return RowText(t, parts.joinToString(" · ").ifEmpty { app })
    }

    fun rowText(n: PhoneNotification): RowText = rowText(n.sender, n.conversation, n.isGroup, n.title, n.text, appName(n))

    // --- Sections ----------------------------------------------------------------------

    /** One section of the default view: notifications, then (in Worth knowing) Dana's suggestions. */
    data class Section(val key: String, val title: String, val items: List<PhoneNotification> = emptyList(), val suggestions: List<CallSuggestion> = emptyList())

    data class Sections(val sections: List<Section>, val clear: Int)

    /** Someone's own message (not an app's notice): it names a conversation or a sender. */
    fun fromPerson(n: PhoneNotification): Boolean = !n.conversation.isNullOrEmpty() || !n.sender.isNullOrEmpty()

    /**
     * The default view's sections, in order: Waiting for you ([waits]), Worth knowing (what else needs them, and
     * what Dana suggests), Everything else (the rest, without what Dana
     * suggests clearing), each only when it holds something; plus
     * [Sections.clear]: how many Dana suggests clearing.
     */
    fun sections(items: List<PhoneNotification>?, suggestions: List<CallSuggestion>?, nowMs: Long = System.currentTimeMillis()): Sections {
        val list = items.orEmpty()
        val (people, notices) = list.filter { it.bucket == "needs_you" }.partition { waits(it, nowMs) }
        val rest = list.filter { it.bucket != "needs_you" && it.bucket != "dismiss" }
        val sugg = suggestions.orEmpty()
        val out = buildList {
            if (people.isNotEmpty()) add(Section("needs", "Waiting for you", items = people))
            if (notices.isNotEmpty() || sugg.isNotEmpty()) add(Section("know", "Worth knowing", items = notices, suggestions = sugg))
            if (rest.isNotEmpty()) add(Section("rest", "Everything else", items = rest))
        }
        return Sections(out, list.count { it.bucket == "dismiss" })
    }

    /** Waits for an answer: a person's message of the last day that needs the user, as the badge counts (`notifications.people` of `GET /api/now`). */
    fun waits(n: PhoneNotification, nowMs: Long): Boolean =
        n.bucket == "needs_you" && fromPerson(n) && parts(n.postedAt).let { it == null || nowMs - epochMs(it) < WAITING_MS }

    private const val WAITING_MS = 24 * 3_600_000L

    /** How many wait for an answer. */
    fun waiting(items: List<PhoneNotification>?, nowMs: Long = System.currentTimeMillis()): Int = items.orEmpty().count { waits(it, nowMs) }

    /** The rows on screen in order (the sections' notifications; suggestions skipped). */
    fun order(sections: List<Section>): List<PhoneNotification> = sections.flatMap { it.items }

    /** The header's supporting line: "2 waiting for you · 1 suggestion · 9 in all" (zero parts left out); [waiting]: people's messages, not notices. */
    fun kicker(waiting: Int, suggestions: Int, active: Int): String {
        val bits = buildList {
            if (waiting > 0) add("$waiting waiting for you")
            if (suggestions > 0) add("$suggestions suggestion${if (suggestions == 1) "" else "s"}")
            if (active > 0) add("$active in all")
        }
        return bits.joinToString(" · ").ifEmpty { "Nothing waiting" }
    }

    /** What the notification is, in words: "Needs you · Important · Group chat". */
    fun statusLine(n: PhoneNotification, nowMs: Long, why: String? = null): String = buildList {
        add(when (n.bucket) { "needs_you" -> "Needs you"; "dismiss" -> "Dana suggests clearing it"; "normal" -> "Can wait"; else -> "" })
        if (!why.isNullOrBlank()) add(why)  // says more than its priority and kind
        else when (n.priority) { "urgent" -> add("Urgent"); "important" -> add("Important") }
        n.category?.takeIf { it.isNotBlank() && why.isNullOrBlank() }?.let { c -> add(c.replace('_', ' ').replaceFirstChar { it.uppercase() }) }
        if (n.isGroup) add("Group chat")
        if (n.escalated) add("Alerted on your phone")
        n.snoozedUntil?.let { add("Snoozed until ${whenLabel(it, nowMs)}") }
        when (n.triageStatus) {
            "failed" -> add("Dana couldn't sort it")
            "done", "skipped" -> Unit
            else -> if (n.triageStatus.isNotBlank()) add("Not sorted yet")
        }
    }.filter { it.isNotBlank() }.joinToString(" · ")

    /** The earlier messages of the conversation: those the notification itself doesn't say. */
    fun earlier(n: PhoneNotification, chat: List<NowBlock.Chat.Message>): List<NowBlock.Chat.Message> {
        val own = n.text.orEmpty()
        // The server cuts a long message with "…".
        return chat.dropLastWhile { m -> m.text.trimEnd('…', ' ').let { it.isEmpty() || it in own } }
    }

    // --- Suggestions -------------------------------------------------------------------

    data class SuggText(val title: String, val line: String, val action: String)

    /** A suggestion's row: what it would add, from where and when; its one action. [appOf]: an app's name by its package. */
    fun suggText(s: CallSuggestion, nowMs: Long, appOf: (String) -> String? = { null }): SuggText {
        val t = s.triggers
        val src = s.source
        val own = s.kind in setOf("task", "event", "alert", "task_update")
        val bits = mutableListOf(when {
            s.kind == "event" -> "Event"
            s.kind == "task_update" -> "Already on your list: ${s.taskTitle ?: "a reminder"}"
            own -> "Reminder"
            else -> "Suggestion"
        })
        if (s.fromNotification) {
            val who = src?.sender?.takeIf { it.isNotBlank() } ?: src?.title?.takeIf { it.isNotBlank() }
            val app = src?.packageName?.let { appOf(it) ?: appName(null, it) }
            listOfNotNull(app, who).takeIf { it.isNotEmpty() }?.let { bits += "from " + it.joinToString(" · ") }
        } else if (src != null) bits += "from a call with ${src.contact?.takeIf { it.isNotBlank() } ?: "someone"}"
        s.start?.let { bits += whenLabel(it, nowMs) }
        if (t.time != null) bits += whenLabel(t.time, nowMs)
        else s.dueDate?.let { bits += "due ${dateLabel(it, nowMs)}" }
        if (t.wake == true) bits += "on waking"
        t.location?.location?.let { bits += "${if (t.location.event == "leave") "leaving" else "arriving"} $it" }
        t.car?.let { bits += if (it == "leave") "leaving the car" else "in the car" }
        t.train?.let { bits += if (it == "leave") "off the train" else "on the train" }
        val action = when {
            s.kind == "event" -> "Add to calendar"
            s.kind == "task_update" -> "Add to the reminder"
            own -> "Add reminder"
            else -> s.actionLabel ?: "Apply"
        }
        return SuggText(s.title, bits.filter { it.isNotBlank() }.joinToString(" · "), action)
    }

    // --- Times -------------------------------------------------------------------------

    /** An ISO time as the server wrote it: its local fields and the zone's offset in minutes (0 for "Z" or none). */
    data class Parts(val y: Int, val mo: Int, val d: Int, val h: Int, val mi: Int, val s: Int, val off: Int)

    private val ISO = Regex("""^(\d{4})-(\d{2})-(\d{2})[T ](\d{2}):(\d{2})(?::(\d{2})(?:\.\d+)?)?(Z|[+-]\d{2}:?\d{2})?$""")
    private val ZONE = Regex("""([+-])(\d{2}):?(\d{2})""")

    fun parts(iso: String?): Parts? {
        val m = ISO.matchEntire(iso.orEmpty().trim()) ?: return null
        val g = m.groupValues
        var off = 0
        if (g[7].isNotEmpty() && g[7] != "Z") {
            val z = ZONE.find(g[7])!!.groupValues
            off = (if (z[1] == "-") -1 else 1) * (z[2].toInt() * 60 + z[3].toInt())
        }
        return Parts(g[1].toInt(), g[2].toInt(), g[3].toInt(), g[4].toInt(), g[5].toInt(), g[6].ifEmpty { "0" }.toInt(), off)
    }

    private val WEEKDAYS = listOf("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")
    private val MONTHS = listOf("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")
    private fun pad(x: Int) = x.toString().padStart(2, '0')
    private fun weekday(d: LocalDate) = WEEKDAYS[d.dayOfWeek.value - 1]
    private fun epochMs(p: Parts) = LocalDate.of(p.y, p.mo, p.d).atTime(p.h, p.mi, p.s).toEpochSecond(ZoneOffset.UTC) * 1000 - p.off * 60_000L
    /** Today's date on the writer's clock (its offset). */
    private fun today(nowMs: Long, off: Int) = Instant.ofEpochMilli(nowMs + off * 60_000L).atOffset(ZoneOffset.UTC).toLocalDate()

    /** A row's time on the clock of the zone it was written in: "Now", "15 min", "14:53", "Yesterday", "Sat", "12 Dec"; "" when it does not read. */
    fun timeLabel(iso: String?, nowMs: Long): String {
        val p = parts(iso) ?: return ""
        val mins = Math.floorDiv(nowMs - epochMs(p), 60_000L)
        if (mins < 1) return "Now"
        if (mins < 60) return "$mins min"
        val date = LocalDate.of(p.y, p.mo, p.d)
        val days = today(nowMs, p.off).toEpochDay() - date.toEpochDay()
        return when {
            days <= 0 -> "${pad(p.h)}:${pad(p.mi)}"
            days == 1L -> "Yesterday"
            days < 7 -> weekday(date)
            else -> "${p.d} ${MONTHS[p.mo - 1]}"
        }
    }

    /** A moment to come, in words: "Today 20:00", "Tomorrow 08:00", "Sat 08:00", "12 Dec 08:00". */
    fun whenLabel(iso: String?, nowMs: Long): String {
        val p = parts(iso) ?: return ""
        val date = LocalDate.of(p.y, p.mo, p.d)
        val days = date.toEpochDay() - today(nowMs, p.off).toEpochDay()
        val time = "${pad(p.h)}:${pad(p.mi)}"
        return when {
            days == 0L -> "Today $time"
            days == 1L -> "Tomorrow $time"
            days in 2..6 -> "${weekday(date)} $time"
            else -> "${p.d} ${MONTHS[p.mo - 1]} $time"
        }
    }

    /** A date ("2026-12-12") in words: "Today", "Tomorrow", "Sat 12 Dec" (on this device's clock). */
    fun dateLabel(date: String?, nowMs: Long, zone: java.time.ZoneId = java.time.ZoneId.systemDefault()): String {
        val m = Regex("""^(\d{4})-(\d{2})-(\d{2})""").find(date.orEmpty()) ?: return date.orEmpty()
        val d = LocalDate.of(m.groupValues[1].toInt(), m.groupValues[2].toInt(), m.groupValues[3].toInt())
        val days = d.toEpochDay() - Instant.ofEpochMilli(nowMs).atZone(zone).toLocalDate().toEpochDay()
        return when (days) {
            0L -> "Today"
            1L -> "Tomorrow"
            else -> "${weekday(d)} ${d.dayOfMonth} ${MONTHS[d.monthValue - 1]}"
        }
    }

    // --- Snooze ------------------------------------------------------------------------

    /** A snooze preset: its words, a hint ("20:00") and when it ends (epoch ms). */
    data class SnoozeChoice(val label: String, val hint: String, val untilMs: Long)

    /** The web's snooze presets: In 1 hour, In 3 hours, This evening (when it is over 30 min away), Tomorrow morning, Next week (not on a Sunday). */
    fun snoozeChoices(now: java.time.ZonedDateTime): List<SnoozeChoice> = buildList {
        val ms = now.toInstant().toEpochMilli()
        add(SnoozeChoice("In 1 hour", "", ms + 3_600_000))
        add(SnoozeChoice("In 3 hours", "", ms + 3 * 3_600_000))
        val eve = now.toLocalDate().atTime(20, 0).atZone(now.zone)
        if (eve.toInstant().toEpochMilli() - ms > 30 * 60_000) add(SnoozeChoice("This evening", "20:00", eve.toInstant().toEpochMilli()))
        add(SnoozeChoice("Tomorrow morning", "08:00", now.toLocalDate().plusDays(1).atTime(8, 0).atZone(now.zone).toInstant().toEpochMilli()))
        if (now.dayOfWeek != java.time.DayOfWeek.SUNDAY) {
            val monday = now.toLocalDate().with(java.time.temporal.TemporalAdjusters.next(java.time.DayOfWeek.MONDAY))
            add(SnoozeChoice("Next week", "Mon 08:00", monday.atTime(8, 0).atZone(now.zone).toInstant().toEpochMilli()))
        }
    }
}
