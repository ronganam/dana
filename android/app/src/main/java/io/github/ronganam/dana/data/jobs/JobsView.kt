package io.github.ronganam.dana.data.jobs

import io.github.ronganam.dana.data.chat.ApprovalView
import io.github.ronganam.dana.data.chat.approvalView
import io.github.ronganam.dana.data.models.ApprovalWords
import java.time.OffsetDateTime
import java.time.format.DateTimeFormatter
import java.util.Locale

/*
 * The words the Jobs screens and Now's "Dana is on it" show, from the
 * payloads (server docs/jobs.md, "Now" and "The Jobs page"). Pure, so the
 * unit tests pin them against the shared fixture.
 */

/** Now's "Dana is on it": at most five active jobs, without the ones whose card asks in the queue, then "All jobs · N" when there are more. */
data class NowJobs(val rows: List<JobCard>, val total: Int, val more: String?) {
    val isEmpty: Boolean get() = rows.isEmpty()
}

const val NOW_JOBS_MAX = 5

fun nowJobs(list: JobsList?, asked: Set<String> = emptySet(), max: Int = NOW_JOBS_MAX): NowJobs {
    val active = list?.jobs.orEmpty().filter { it.isActive && it.id !in asked }
    return NowJobs(active.take(max), active.size, if (active.size > max) "All jobs · ${active.size}" else null)
}

/** The Jobs page's supporting line: "4 active · 2 need you" (or what is closed when nothing is active). */
fun jobsKicker(list: JobsList): String {
    val active = list.counts.active.takeIf { it > 0 } ?: list.jobs.size
    val needs = list.counts.needsYou
    return when {
        active == 0 && list.closed.isEmpty() -> "Things Dana takes care of for you"
        active == 0 -> "Nothing going on · ${list.closed.size} closed"
        needs == 0 -> "$active active"
        else -> "$active active · $needs ${if (needs == 1) "needs" else "need"} you"
    }
}

/** A closed job's line in the list: what came of it, else its last state. */
fun closedLine(card: JobCard): String = card.outcome.ifBlank { card.state }

/** "By Fri 18 Dec" (the server's label); null without a due. */
fun dueWords(card: JobCard): String? = card.dueLabel.takeIf { it.isNotBlank() }?.let { "By $it" }

/** What the job needs from the user, if anything (its page's "Needs you"). */
sealed interface JobNeed {
    /** An approval: its card in the words every surface uses. */
    data class Approval(val callId: String, val view: ApprovalView) : JobNeed
    /** A choice among options (one, or several when [multiple]). */
    data class Choice(val callId: String, val question: String, val options: List<String>, val multiple: Boolean) : JobNeed
    /** Dana asks something: the box below answers it. */
    data class Ask(val question: String) : JobNeed
}

fun jobNeed(job: Job): JobNeed? {
    val p = job.pending
    return when {
        p != null && p.isApproval -> JobNeed.Approval(p.callId, approvalOf(p))
        p != null && p.isSelection && p.options.isNotEmpty() -> JobNeed.Choice(p.callId, p.question.ifBlank { "Which one?" }, p.options, p.multiple)
        job.card.isActive && job.card.waitingOn == "you" -> JobNeed.Ask(job.card.ask.ifBlank { "Dana needs you to go on." })
        else -> null
    }
}

/**
 * An open approval as the approval card: the question naming the target, the
 * exact words it would send (in full), "label · value" facts, the outcome verb
 * and the no. Reads both card shapes ([JobApprovalCard]).
 */
fun approvalOf(p: JobPending): ApprovalView {
    val c = p.card
    val question = p.question.trim().ifBlank { c?.question?.trim().orEmpty() }
    // A generic question ("Go ahead?") says less than the card's own sentence.
    val heading = when {
        c != null && c.title.isNotBlank() && (question.isBlank() || question == "Go ahead?") && c.body.isNotBlank() -> c.title.trim()
        question.isNotBlank() -> question
        else -> c?.title?.trim().orEmpty()
    }
    // The words it sends: the body; the short card puts them in its title.
    val words = c?.body?.trim()?.takeIf { it.isNotEmpty() }
        ?: c?.title?.trim()?.takeIf { it.isNotEmpty() && bare(it) != bare(heading) }
    val facts = c?.facts.orEmpty().map { (k, v) -> listOf(k, v) } + c?.lines.orEmpty().map { line ->
        val i = line.indexOf(": ")
        if (i in 1..24) listOf(line.substring(0, i), line.substring(i + 2)) else listOf("", line)
    }
    val words1 = ApprovalWords(title = heading, question = question, bodyLabel = c?.bodyLabel.orEmpty(), body = words.orEmpty(), facts = facts, yes = c?.yes.orEmpty(), no = c?.no.orEmpty())
    // The kind (and so the buttons' words when the server sent none) from the sentence's verb.
    val verb = heading.substringBefore(' ').lowercase()
    return approvalView(verb, "", words1, "")
}

private fun bare(s: String) = s.trim().trimEnd('?', '.', '!').trim().lowercase()

/** One line of the job's "Next": what it is, and its time when it has one. */
data class NextLine(val text: String, val time: String?, val waitId: String? = null)

/**
 * "Next": the next step with its time, "Dana looks again Wed 19:00: See if
 * Noam confirmed" (unless the next step is at that time), then each open wait ("Waiting for Noam replies on
 * WhatsApp · until Wed 19:00", removable). A next step the server made of a
 * check or a wait (it has none of its own) is not said twice.
 */
fun nextLines(job: Job): List<NextLine> {
    if (job.card.isClosed) return emptyList()
    val out = mutableListOf<NextLine>()
    val check = job.check
    val open = job.waits.filter { it.isOpen }
    val next = job.card.next
    val fromCheck = next != null && check != null && next.text.trim() == check.why.trim()
    val fromWait = next != null && next.text.startsWith("Waiting:")
    val own = next?.takeIf { !fromCheck && !fromWait }
    if (own != null) out += NextLine(own.text, own.whenLabel.ifBlank { null })
    // The next step at the check's time already says when Dana looks again.
    val sameTime = own?.whenIso != null && own.whenIso == check?.at
    if (check != null && !sameTime) {
        val at = check.atLabel.ifBlank { "later" }
        out += NextLine(if (check.why.isNotBlank()) "Dana looks again $at: ${check.why.trim()}" else "Dana looks again $at", null)
    }
    open.forEach { w ->
        out += NextLine("Waiting for ${w.condition}" + (w.untilLabel.takeIf { it.isNotBlank() }?.let { " · until $it" } ?: ""), null, w.id)
    }
    return out
}

/** The timeline's heading: what is done so far, or what happened once the job is closed. */
fun timelineTitle(card: JobCard): String = if (card.isActive) "Done so far" else "What happened"

/** A timeline line's look: [who] reads it (Dana's words, the user's, Dana's own), [outcome] the result in words. */
data class StepView(val title: String, val detail: String?, val outcome: String?, val failed: Boolean, val kind: StepLook)

enum class StepLook { DANA_SAID, YOU, NOTE, EVENT, MILESTONE, STUCK, ACTION, APPROVAL }

fun stepView(s: JobStep): StepView {
    val look = when (s.kind) {
        "reply" -> StepLook.DANA_SAID
        "you" -> StepLook.YOU
        "event" -> StepLook.EVENT
        "start", "done", "stopped", "reopened" -> StepLook.MILESTONE
        "stuck" -> StepLook.STUCK
        "action" -> StepLook.ACTION
        "approval" -> StepLook.APPROVAL
        else -> StepLook.NOTE
    }
    val outcome = when (s.outcome) {
        "" -> null
        "done" -> null
        "failed" -> "Didn't work"
        "asked" -> "Waiting for your OK"
        "approved" -> "Approved"
        "denied" -> "Denied"
        "no_answer" -> "Not answered"
        else -> s.outcome.replace('_', ' ').replaceFirstChar { it.uppercase() }
    }
    return StepView(s.text, s.detail.trim().ifBlank { null }, outcome, s.outcome == "failed" || s.kind == "stuck", look)
}

/** The page's state line, large: where it stands; a closed job says what came of it. */
fun stateLine(card: JobCard): String = if (card.isClosed) card.outcome.ifBlank { card.state } else card.state

/** The id a Dana path (`/jobs/12`) or a route (`jobs/12`) names; null for the list. */
fun jobIdOf(path: String): String? {
    val parts = path.trim().trim('/').substringBefore('?').substringBefore('#').split('/')
    return if (parts.size == 2 && parts[0] == "jobs" && parts[1].isNotBlank()) parts[1] else null
}

/** The page's quiet part about Dana's offers to take a task: [pauseNote] while they are paused, the [declined] ones. */
data class OffersView(val pauseNote: String?, val declined: List<DeclinedOffer>)

private val OFFER_DAY = DateTimeFormatter.ofPattern("d MMMM", Locale.ENGLISH)

/** Null when the offers are off, or there is nothing to change. */
fun offersView(o: JobOffers): OffersView? {
    val note = o.pausedUntil?.let { iso ->
        val day = runCatching { OffsetDateTime.parse(iso).format(OFFER_DAY) }.getOrNull()
        "You said no three times in a row, so she won't offer any" + (day?.let { " until $it." } ?: " for now.")
    }
    return OffersView(note, o.declined).takeIf { o.on && (note != null || o.declined.isNotEmpty()) }
}
