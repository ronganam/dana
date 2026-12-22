package io.github.ronganam.dana.ui.screens.now

import io.github.ronganam.dana.data.models.LiveAction
import io.github.ronganam.dana.data.models.LiveActivity
import io.github.ronganam.dana.data.models.isoMillis
import java.time.Instant
import java.time.ZoneId
import java.time.format.DateTimeFormatter

/*
 * Now's live part, from the live activities (server core/live.py, `GET /api/live`
 * and the `live` push): a run waiting for your OK goes to "Needs you" (first),
 * everything else running is "Going on". Pure rules, tested in NowLiveTest.
 */

/** What a live row shows at its end. */
sealed class LiveTrailing {
    /** A run's plan: [done] of [total] steps (a small step line and "3 of 4"). */
    data class Steps(val done: Int, val total: Int) : LiveTrailing()
    /** Counting up from [sinceMs] ("14 min"). */
    data class Since(val sinceMs: Long) : LiveTrailing()
    /** Counting down to [toMs]: shown as its clock time ("09:16"). */
    data class At(val toMs: Long, val label: String) : LiveTrailing()
    data object None : LiveTrailing()
}

/** The kind of thing a live activity is, for its glyph. */
enum class LiveGlyph { RUN, CODE, TRAIN, BUS, CAR, TIMER, OTHER }

/** One live activity as a Now row. */
data class NowLiveRow(
    val id: String,
    val title: String,
    /** What it does now ("Running the tests"), else its context. */
    val line: String,
    val glyph: LiveGlyph,
    val trailing: LiveTrailing,
    /** Waiting for the owner: it goes first, and is never folded away. */
    val waiting: Boolean,
    /** Its `server` buttons (Approve / Deny), at most two. */
    val actions: List<LiveAction>,
    /** Where tapping it goes (a "/chat/<id>", a screen, https), "" = nowhere special. */
    val open: String
)

object NowLive {

    /** More steps than this read as a plain bar on the shade; on Now they show as "N of M" only. */
    private const val MAX_STEP_DOTS = 8

    private const val WAITING_PREFIX = "Needs you · "

    /** "Needs you · Fix the build", and the grouped sessions' "6 running · 1 needs you". */
    private val ASKS = Regex("""\bneeds? you\b""", RegexOption.IGNORE_CASE)

    /** The rows: running activities only (ended ones and their finals stay on the shade), waiting first, else server order. */
    fun rows(activities: List<LiveActivity>): List<NowLiveRow> =
        activities.filter { !it.ended }.map(::row).sortedBy { !it.waiting }

    /**
     * The rows the Day shows before "N more going on" is opened, and how many
     * are behind it: two, never fewer than wait for the owner, and never one
     * alone behind the button (it takes the same place).
     */
    fun strip(rows: List<NowLiveRow>): Pair<List<NowLiveRow>, Int> {
        val max = maxOf(2, rows.count { it.waiting })
        return if (rows.size - max > 1) rows.take(max) to rows.size - max else rows to 0
    }

    fun row(a: LiveActivity): NowLiveRow {
        val look = a.look()
        // Warm and asking: a train running late is warm too, but nobody waits for the owner there.
        val waiting = look.tone == "warn" && (ASKS.containsMatchIn(look.title) || a.actions.any { it.kind == "server" })
        val title = look.title.removePrefix(WAITING_PREFIX).ifBlank { a.source.ifBlank { "Running" } }
        val line = look.text.ifBlank { look.context }
        return NowLiveRow(
            id = a.id,
            title = title,
            line = line,
            glyph = glyph(look.icon, look.context),
            trailing = trailing(a),
            waiting = waiting,
            actions = a.actions.filter { it.kind == "server" }.take(2),
            open = look.open
        )
    }

    fun glyph(icon: String, context: String): LiveGlyph = when {
        icon == "train-front" || icon == "tram-front" -> LiveGlyph.TRAIN
        icon == "bus" -> LiveGlyph.BUS
        icon == "car" -> LiveGlyph.CAR
        icon == "timer" || icon == "clock" -> LiveGlyph.TIMER
        // A coding agent's session (Claude Code, Codex) says so in its context; a watch's run is Dana working.
        icon == "bot" && (context.startsWith("Claude") || context.startsWith("Codex") || context.startsWith("T3")) -> LiveGlyph.CODE
        icon == "bot" -> LiveGlyph.RUN
        else -> LiveGlyph.OTHER
    }

    /** Steps when its progress is a few equal segments, else its countdown, else how long it has run. */
    fun trailing(a: LiveActivity): LiveTrailing {
        val look = a.look()
        val p = look.progress
        if (p != null && !p.indeterminate && p.segments.size in 2..MAX_STEP_DOTS && p.segments.all { it.length == 1 }) {
            return LiveTrailing.Steps(p.value.coerceIn(0, p.segments.size), p.segments.size)
        }
        look.countdown?.toMs?.let { return LiveTrailing.At(it, look.countdown.label) }
        isoMillis(look.since)?.let { return LiveTrailing.Since(it) }
        return LiveTrailing.None
    }

    /**
     * A live row's line in words: what the server says it does, unless that
     * is a raw command or a path ("Running cd /tmp/… && npm test") — then
     * the step name when the line has one before a colon ("Tests: npm test"
     * → "Tests"), else "Working". Never a path on screen.
     */
    fun friendlyLine(line: String): String {
        val t = line.trim()
        if (t.isEmpty()) return ""
        // Several sessions in one line ("A: Editing x · B: Running cd …"): each part on its own.
        return t.split(" · ").joinToString(" · ") { part ->
            val p = part.trim()
            if (!looksRaw(p)) return@joinToString p
            val step = p.substringBefore(": ", "").trim()
            val rest = p.substringAfter(": ", p)
            when {
                step.isNotEmpty() && step.length <= 40 && !looksRaw(step) && !looksRaw(rest) -> p
                step.isNotEmpty() && step.length <= 40 && !looksRaw(step) -> "$step: Working"
                else -> "Working"
            }
        }
    }

    private val SHELL_WORDS = setOf(
        "cd", "ls", "cat", "grep", "rg", "find", "git", "npm", "npx", "pnpm", "yarn", "node", "python", "python3", "pip", "bash", "sh",
        "make", "gradle", "./gradlew", "adb", "kubectl", "docker", "curl", "sed", "awk", "echo", "rm", "mv", "cp", "mkdir", "sudo", "uv", "cargo", "go"
    )

    /** A command line or a file path, not words for people. */
    fun looksRaw(s: String): Boolean {
        val body = s.removePrefix("Running ").removePrefix("Run ").trim()
        val first = body.substringBefore(' ').lowercase()
        return first in SHELL_WORDS || body.startsWith("/") || body.startsWith("./") || body.startsWith("~/") ||
            Regex("""(^|\s)(/|~/)[\w.\-]+/""").containsMatchIn(body) || "&&" in body || " | " in body || Regex("""\s--?\w""").containsMatchIn(body)
    }

    /** "now", "14 min", "2 h 5 min". */
    fun elapsed(sinceMs: Long, nowMs: Long): String {
        val min = ((nowMs - sinceMs).coerceAtLeast(0) / 60_000).toInt()
        return when {
            min < 1 -> "now"
            min < 60 -> "$min min"
            min % 60 == 0 -> "${min / 60} h"
            else -> "${min / 60} h ${min % 60} min"
        }
    }

    private val HM = DateTimeFormatter.ofPattern("HH:mm")

    fun clock(ms: Long, zone: ZoneId = ZoneId.systemDefault()): String = Instant.ofEpochMilli(ms).atZone(zone).format(HM)
}
