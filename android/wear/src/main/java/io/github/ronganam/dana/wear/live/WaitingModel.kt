package io.github.ronganam.dana.wear.live

import io.github.ronganam.dana.protocol.DanaSnapshot
import io.github.ronganam.dana.protocol.WatchAnswer
import io.github.ronganam.dana.protocol.WatchApproval
import io.github.ronganam.dana.protocol.WatchIdea
import io.github.ronganam.dana.protocol.WatchLive
import io.github.ronganam.dana.protocol.WatchMoment
import io.github.ronganam.dana.protocol.WatchNeed

/**
 * What waits for the owner on the watch: a run's approval (from Now) or a
 * live activity that asks (a coding agent's permission prompt). [key] is
 * stable across snapshots; [title] says what, [detail] exactly what will run.
 */
sealed interface WaitingEntry {
    val key: String
    val title: String
    val detail: String

    data class Approval(val approval: WatchApproval) : WaitingEntry {
        override val key get() = "approval:" + approval.id
        override val title get() = approval.title
        override val detail get() = approval.detail
    }

    data class Prompt(val live: WatchLive) : WaitingEntry {
        override val key get() = "live:" + live.id
        override val title get() = live.title
        override val detail get() = live.subtitle
    }

    /** Anything else on the server's list (a reminder that went off, an answer someone waits for). */
    data class Need(val need: WatchNeed) : WaitingEntry {
        override val key get() = "need:" + need.key
        override val title get() = need.title
        override val detail get() = need.text
    }

    /** Something Dana suggests: it waits for nobody, so it is not in [WaitingModel.waiting]. */
    data class Idea(val idea: WatchIdea) : WaitingEntry {
        override val key get() = "idea:" + idea.id
        override val title get() = idea.title
        override val detail get() = idea.words
    }
}

/** One answer button: [label] shown, [answer] sent; [positive] draws it as going ahead; [words]: everything it sends, shown on it. */
data class AnswerButton(val label: String, val answer: WatchAnswer, val positive: Boolean, val words: String = "")

/** How an answer the owner gave on the watch is doing. */
sealed interface AnswerState {
    data object Sending : AnswerState
    /** Done: hidden until a snapshot without it arrives (or [at] + [WaitingModel.ANSWERED_HIDE_MS]). */
    data class Done(val at: Long) : AnswerState
    data class Failed(val error: String) : AnswerState
}

/** The pure rules of the watch's Live and Needs you (tested by `WaitingModelTest`). */
object WaitingModel {
    /** An answered entry stays hidden at most this long while the phone's next snapshot still lists it. */
    const val ANSWERED_HIDE_MS = 60_000L

    /** The running live activities, in the phone's order (most pressing first), without those past their end or stopped. */
    fun running(snapshot: DanaSnapshot?, nowMs: Long, answers: Map<String, AnswerState> = emptyMap()): List<WatchLive> =
        WatchLive.rank(
            snapshot?.live.orEmpty().filter { live ->
                if (!live.runningAt(nowMs)) return@filter false
                val stopped = answers[stopKey(live.id)]
                !(stopped is AnswerState.Done && nowMs - stopped.at < ANSWERED_HIDE_MS)
            },
            nowMs
        )

    /** The key in [answers] for stopping live activity [id] (kept apart from a prompt's answer). */
    fun stopKey(id: String): String = "stop:$id"

    /** The key in the answers for a card's button; a newer card of the same id has its own. */
    fun momentKey(m: WatchMoment): String = "moment:${m.id}@${m.at}"

    /** The one the Ongoing Activity shows: what needs the owner, else the nearest countdown, else the newest. */
    fun soonest(snapshot: DanaSnapshot?, nowMs: Long, answers: Map<String, AnswerState> = emptyMap()): WatchLive? =
        running(snapshot, nowMs, answers).firstOrNull()

    /**
     * What needs the owner, the same list as on the phone: approvals first, then live activities that ask, then the rest
     * in the server's order; answered ones left out.
     */
    fun waiting(snapshot: DanaSnapshot?, nowMs: Long, answers: Map<String, AnswerState> = emptyMap()): List<WaitingEntry> {
        val approvals = snapshot?.approvals.orEmpty()
        val prompts = running(snapshot, nowMs, answers).filter { it.needsYou }
        val told = approvals.map { it.id }.toSet() + snapshot?.live.orEmpty().filter { it.needsYou }.map { "live:" + it.id }
        val all = approvals.map { WaitingEntry.Approval(it) } + prompts.map { WaitingEntry.Prompt(it) } +
            snapshot?.needs.orEmpty().filter { it.key !in told }.map { WaitingEntry.Need(it) }
        return all.filter { e ->
            val a = answers[e.key]
            !(a is AnswerState.Done && nowMs - a.at < ANSWERED_HIDE_MS)
        }
    }

    /** What Dana suggests, without what was answered here. */
    fun ideas(snapshot: DanaSnapshot?, nowMs: Long, answers: Map<String, AnswerState> = emptyMap()): List<WaitingEntry.Idea> =
        snapshot?.ideas.orEmpty().map { WaitingEntry.Idea(it) }.filter { e ->
            val a = answers[e.key]
            !(a is AnswerState.Done && nowMs - a.at < ANSWERED_HIDE_MS)
        }

    /** An idea's: its step's own word, only when all it does is on the watch; then [later] and [no]. */
    fun ideaButtons(idea: WatchIdea, later: String, no: String): List<AnswerButton> = listOfNotNull(
        AnswerButton(idea.button, WatchAnswer(WatchAnswer.IDEA, idea.id, "do", step = idea.step), positive = true).takeIf { idea.button.isNotBlank() && !idea.cut },
        AnswerButton(later, WatchAnswer(WatchAnswer.IDEA, idea.id, "later"), positive = false),
        AnswerButton(no, WatchAnswer(WatchAnswer.IDEA, idea.id, "no"), positive = false),
    )

    /** How many things wait (the complication, the tile, the side menu). */
    fun count(snapshot: DanaSnapshot?, nowMs: Long, answers: Map<String, AnswerState> = emptyMap()): Int =
        waiting(snapshot, nowMs, answers).size

    /** Answers that no longer matter: done ones the snapshot dropped, or older than [ANSWERED_HIDE_MS]. */
    fun prune(answers: Map<String, AnswerState>, snapshot: DanaSnapshot?, nowMs: Long): Map<String, AnswerState> {
        val listed = waiting(snapshot, nowMs).map { it.key }.toSet() +
            running(snapshot, nowMs).map { stopKey(it.id) } + ideas(snapshot, nowMs).map { it.key }
        return answers.filter { (key, a) -> a !is AnswerState.Done || (key in listed && nowMs - a.at < ANSWERED_HIDE_MS) }
    }

    /**
     * The answers an entry takes, in the order to show them. An approval:
     * its yes and no in the card's words ("Send" / "Don't send"; Approve / Deny from an older phone), only the no when its content was cut (it can't be read
     * in full here) or a connected app asks ([WatchApproval.asker]: approved only on its card on the
     * phone). A prompt: the activity's own answers (the server already offers only Deny for what it
     * couldn't show in full, and for a connected app's request).
     */
    fun buttons(entry: WaitingEntry, approve: String, deny: String): List<AnswerButton> = when (entry) {
        is WaitingEntry.Approval -> {
            val a = entry.approval
            fun answer(action: String) = WatchAnswer(WatchAnswer.APPROVAL, a.id, action, a.callId)
            listOfNotNull(
                AnswerButton(a.yes.ifBlank { approve }, answer("approve"), positive = true).takeIf { !a.cut && a.asker.isBlank() },
                AnswerButton(a.no.ifBlank { deny }, answer("deny"), positive = false),
            )
        }
        is WaitingEntry.Prompt -> entry.live.actions.filter { it.kind == "server" }.map {
            AnswerButton(it.label, WatchAnswer(WatchAnswer.LIVE, entry.live.id, it.id), positive = !it.id.startsWith("deny"))
        }
        is WaitingEntry.Idea -> emptyList()
        is WaitingEntry.Need -> entry.need.replies.mapIndexed { i, r ->
            AnswerButton(r.label, WatchAnswer(WatchAnswer.NEED, entry.need.key, WatchAnswer.SEND, entry.need.madeAt, step = i), positive = false, words = r.text)
        } + entry.need.acts.map { AnswerButton(it.label, WatchAnswer(WatchAnswer.NEED, it.id, it.action), positive = false) }
    }

    /** An approval answered on the phone only: too long to read here, or a connected app asks. */
    fun phoneOnly(a: WatchApproval): Boolean = a.cut || a.asker.isNotBlank()

    /** A countdown to [toMs] at [nowMs]: "7:42", "1 h 05"; null once it passed. */
    fun countdown(toMs: Long, nowMs: Long): String? {
        if (toMs <= 0 || toMs <= nowMs) return null
        val s = (toMs - nowMs + 999) / 1000
        return formatDuration(s)
    }

    /** Elapsed time since [sinceMs] at [nowMs]: "0:00", "7:42", "1 h 05"; null when unset or ahead. */
    fun elapsed(sinceMs: Long, nowMs: Long): String? {
        if (sinceMs <= 0 || sinceMs > nowMs) return null
        return formatDuration((nowMs - sinceMs) / 1000)
    }

    private fun formatDuration(s: Long): String =
        if (s >= 3600) "%d h %02d".format(s / 3600, (s % 3600) / 60) else "%d:%02d".format(s / 60, s % 60)
}
