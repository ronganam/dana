package io.github.ronganam.dana.wear.live

import io.github.ronganam.dana.protocol.DanaSnapshot
import io.github.ronganam.dana.protocol.WatchAnswer
import io.github.ronganam.dana.protocol.WatchApproval
import io.github.ronganam.dana.protocol.WatchIdea
import io.github.ronganam.dana.protocol.WatchLive
import io.github.ronganam.dana.protocol.WatchLiveAction
import io.github.ronganam.dana.protocol.WatchNeed
import io.github.ronganam.dana.protocol.WatchNeedAct
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

/** Pure rules of the watch's Live and Needs you screens, Ongoing Activity, tile and complication. */
class WaitingModelTest {
    private val now = 10_000_000L

    private val train = WatchLive(
        id = "rail:watch-12",
        title = "Departs 17:46",
        subtitle = "Platform 3",
        countdownTo = now + 462_000L,
        countdownLabel = "Departs",
        endsAt = now + 3_000_000L,
        actions = listOf(WatchLiveAction("stop", "Stop", "stop")),
    )

    private val prompt = WatchLive(
        id = "phone:agent-claude-1",
        title = "Needs you · Fix parser",
        subtitle = "Bash: bin/test --changed",
        tone = "warn",
        needsYou = true,
        countdownTo = now + 120_000L,
        countdownLabel = "Time to answer",
        actions = listOf(
            WatchLiveAction("allow.r1", "Allow", "server"),
            WatchLiveAction("deny.r1", "Deny", "server"),
            WatchLiveAction("stop", "Stop", "stop"),
        ),
    )

    private val ended = WatchLive(
        id = "rail:old",
        title = "Ended train",
        endsAt = now - 1_000L,
    )

    private val approval = WatchApproval(
        id = "approval:main",
        sessionId = "main",
        callId = "call_7",
        title = "Send a message to Gal",
        detail = "Running late, 10 minutes",
        why = "You asked: “tell Gal I'm late”",
    )

    private val cutApproval = approval.copy(
        id = "approval:long",
        callId = "call_8",
        detail = "Very long body…",
        cut = true,
    )

    @Test
    fun runningFiltersEndedAndStoppedAndRanksSoonest() {
        val snap = DanaSnapshot(live = listOf(ended, train, prompt))
        val running = WaitingModel.running(snap, now)
        assertEquals(listOf(prompt.id, train.id), running.map { it.id })
        assertEquals(prompt, WaitingModel.soonest(snap, now))

        // Stopped activity hides for ANSWERED_HIDE_MS, then shows again if still in snapshot.
        val stopped = mapOf(WaitingModel.stopKey(train.id) to AnswerState.Done(now - 10_000L))
        assertEquals(listOf(prompt.id), WaitingModel.running(snap, now, stopped).map { it.id })
        val expiredStop = mapOf(WaitingModel.stopKey(train.id) to AnswerState.Done(now - WaitingModel.ANSWERED_HIDE_MS))
        assertEquals(listOf(prompt.id, train.id), WaitingModel.running(snap, now, expiredStop).map { it.id })

        // Nothing running -> soonest is null.
        assertNull(WaitingModel.soonest(DanaSnapshot(live = listOf(ended)), now))
        assertNull(WaitingModel.soonest(null, now))
    }

    @Test
    fun waitingListsApprovalsThenPromptsAndHidesAnswered() {
        val snap = DanaSnapshot(live = listOf(train, prompt), approvals = listOf(approval))
        val entries = WaitingModel.waiting(snap, now)
        assertEquals(listOf("approval:approval:main", "live:phone:agent-claude-1"), entries.map { it.key })
        assertEquals(2, WaitingModel.count(snap, now))
        assertEquals("Running late, 10 minutes", entries[0].detail)
        assertEquals("Bash: bin/test --changed", entries[1].detail)

        val answers = mapOf(
            "approval:approval:main" to AnswerState.Done(now - 5_000L),
            "live:phone:agent-claude-1" to AnswerState.Sending,
        )
        val remaining = WaitingModel.waiting(snap, now, answers)
        assertEquals(listOf("live:phone:agent-claude-1"), remaining.map { it.key })
        assertEquals(1, WaitingModel.count(snap, now, answers))

        val failed = mapOf("approval:approval:main" to AnswerState.Failed("Phone not reachable"))
        assertEquals(2, WaitingModel.count(snap, now, failed))
    }

    @Test
    fun pruneDropsResolvedAndExpiredDoneEntriesOnly() {
        val snap = DanaSnapshot(live = listOf(train, prompt), approvals = listOf(approval))
        val answers = mapOf(
            "approval:approval:main" to AnswerState.Done(now - 5_000L),      // still in snapshot, recent -> keep
            "approval:approval:gone" to AnswerState.Done(now - 5_000L),      // dropped from snapshot -> prune
            "live:phone:agent-claude-1" to AnswerState.Done(now - 70_000L),  // older than ANSWERED_HIDE_MS -> prune
            WaitingModel.stopKey(train.id) to AnswerState.Done(now - 5_000L), // still running, recent -> keep
            WaitingModel.stopKey("rail:gone") to AnswerState.Done(now - 5_000L), // dropped -> prune
            "approval:approval:other" to AnswerState.Sending,                // in flight -> keep
            "live:other" to AnswerState.Failed("err"),                       // failed -> keep
        )
        val pruned = WaitingModel.prune(answers, snap, now)
        assertEquals(
            setOf("approval:approval:main", WaitingModel.stopKey(train.id), "approval:approval:other", "live:other"),
            pruned.keys
        )
    }

    @Test
    fun buttonsRespectCutApprovalsAndPromptActions() {
        val fullButtons = WaitingModel.buttons(WaitingEntry.Approval(approval), "Approve", "Deny")
        assertEquals(listOf("Approve", "Deny"), fullButtons.map { it.label })
        assertTrue(fullButtons[0].positive)
        assertFalse(fullButtons[1].positive)
        assertEquals(WatchAnswer(WatchAnswer.APPROVAL, "approval:main", "approve", "call_7"), fullButtons[0].answer)
        assertEquals(WatchAnswer(WatchAnswer.APPROVAL, "approval:main", "deny", "call_7"), fullButtons[1].answer)

        // The card's own words when the phone sends them: the outcome verb and the no.
        val worded = WaitingModel.buttons(WaitingEntry.Approval(approval.copy(yes = "Send", no = "Don't send")), "Approve", "Deny")
        assertEquals(listOf("Send", "Don't send"), worded.map { it.label })
        assertEquals(listOf("Keep it"), WaitingModel.buttons(WaitingEntry.Approval(cutApproval.copy(yes = "Delete", no = "Keep it")), "Approve", "Deny").map { it.label })

        // Cut approval: ONLY Deny is offered on the watch.
        val cutButtons = WaitingModel.buttons(WaitingEntry.Approval(cutApproval), "Approve", "Deny")
        assertEquals(listOf("Deny"), cutButtons.map { it.label })
        assertFalse(cutButtons[0].positive)
        assertEquals(WatchAnswer(WatchAnswer.APPROVAL, "approval:long", "deny", "call_8"), cutButtons[0].answer)

        // A connected app asks: only the no, however short (its yes is on its card on the phone).
        val appAsks = approval.copy(id = "held:h1", asker = "Claude", yes = "Send", no = "Don't send")
        assertEquals(listOf("Don't send"), WaitingModel.buttons(WaitingEntry.Approval(appAsks), "Approve", "Deny").map { it.label })
        assertTrue(WaitingModel.phoneOnly(appAsks))
        assertTrue(WaitingModel.phoneOnly(cutApproval))
        assertFalse(WaitingModel.phoneOnly(approval))

        // Prompt: only server actions (stop excluded), deny marked non-positive.
        val promptButtons = WaitingModel.buttons(WaitingEntry.Prompt(prompt), "Approve", "Deny")
        assertEquals(listOf("Allow", "Deny"), promptButtons.map { it.label })
        assertEquals(listOf(true, false), promptButtons.map { it.positive })
        assertEquals(WatchAnswer(WatchAnswer.LIVE, prompt.id, "allow.r1"), promptButtons[0].answer)
        assertEquals(WatchAnswer(WatchAnswer.LIVE, prompt.id, "deny.r1"), promptButtons[1].answer)
    }

    @Test
    fun countdownAndElapsedFormatClearly() {
        assertNull(WaitingModel.countdown(0L, now))
        assertNull(WaitingModel.countdown(now, now))
        assertNull(WaitingModel.countdown(now - 5_000L, now))
        assertEquals("0:01", WaitingModel.countdown(now + 1L, now))
        assertEquals("7:42", WaitingModel.countdown(now + 462_000L, now))
        assertEquals("1 h 05", WaitingModel.countdown(now + 3_900_000L, now))

        assertNull(WaitingModel.elapsed(0L, now))
        assertNull(WaitingModel.elapsed(now + 1_000L, now))
        assertEquals("0:00", WaitingModel.elapsed(now, now))
        assertEquals("3:15", WaitingModel.elapsed(now - 195_000L, now))
        assertEquals("2 h 10", WaitingModel.elapsed(now - 7_800_000L, now))
    }

    @Test
    fun theListIsThePhonesEachThingOnce() {
        val snap = DanaSnapshot(
            live = listOf(train, prompt), approvals = listOf(approval),
            needs = listOf(
                WatchNeed("task:1", "Water the plants", "Due 10:00", listOf(WatchNeedAct("task:1", "done", "Done"))),
                WatchNeed(approval.id, approval.title), WatchNeed("live:" + prompt.id, prompt.title), WatchNeed("loop:2", "Answer Maya"),
            )
        )
        assertEquals(listOf(approval.title, prompt.title, "Water the plants", "Answer Maya"), WaitingModel.waiting(snap, now).map { it.title })
        assertEquals("the server's own count", 4, WaitingModel.count(snap, now))
        val plants = WaitingModel.waiting(snap, now)[2]
        val done = WaitingModel.buttons(plants, "Approve", "Deny").single()
        assertEquals("Done" to WatchAnswer(WatchAnswer.NEED, "task:1", "done"), done.label to done.answer)
        // Answered here: it and its place in the count go at once, until the phone's next list.
        val answers = mapOf(plants.key to AnswerState.Done(now), "live:" + prompt.id to AnswerState.Done(now))
        assertEquals(2, WaitingModel.count(snap, now, answers))
        assertTrue(WaitingModel.buttons(WaitingModel.waiting(snap, now)[3], "Approve", "Deny").isEmpty())
    }

    @Test
    fun aQuestionIsSettledOnceTheListLeavesItOutButNotByAListMadeBeforeIt() {
        val asked = WatchApproval(id = "approval:main", callId = "c2", title = "Send a message to Gal")
        val without = DanaSnapshot()
        assertFalse("too soon to tell", ApprovalAlert.settled(asked, without, ApprovalAlert.GRACE_MS - 1))
        assertTrue(ApprovalAlert.settled(asked, without, ApprovalAlert.GRACE_MS))
        assertFalse("it still waits", ApprovalAlert.settled(asked, DanaSnapshot(approvals = listOf(asked.copy(title = "Other words"))), 60_000))
        assertTrue("another call waits in its place", ApprovalAlert.settled(asked, DanaSnapshot(approvals = listOf(asked.copy(callId = "c3"))), 60_000))
    }

    @Test
    fun ideasAreApartFromWhatWaitsAndDoOnlyWhatIsShownWhole() {
        val reply = WatchIdea("i1", "Tell Gal", "Gal asked", "Send a message to Gal\nFriday works", "Send")
        val snap = DanaSnapshot(ideas = listOf(reply, reply.copy(id = "i2", cut = true)))
        assertEquals(0, WaitingModel.count(snap, now))
        assertEquals(2, WaitingModel.ideas(snap, now).size)
        assertEquals(listOf("Send", "Later", "No"), WaitingModel.ideaButtons(reply, "Later", "No").map { it.label })
        assertEquals(WatchAnswer(WatchAnswer.IDEA, "i1", "do"), WaitingModel.ideaButtons(reply, "Later", "No").first().answer)
        assertEquals(listOf("Later", "No"), WaitingModel.ideaButtons(snap.ideas[1], "Later", "No").map { it.label })
        val answers = mapOf("idea:i1" to AnswerState.Done(now), "idea:gone" to AnswerState.Done(now))
        assertEquals(listOf("i2"), WaitingModel.ideas(snap, now, answers).map { it.idea.id })
        assertEquals("kept while the phone still lists it", setOf("idea:i1"), WaitingModel.prune(answers, snap, now).keys)
    }
}
