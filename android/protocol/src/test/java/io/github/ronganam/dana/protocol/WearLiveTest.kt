package io.github.ronganam.dana.protocol

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

/** The live part of the snapshot and the watch's answers: what one side writes, the other reads back. */
class WearLiveTest {
    private val train = WatchLive(
        id = "rail:watch-12", title = "Departs 17:46 (+4)", subtitle = "Platform 3", context = "Central → Harbour",
        source = "Rail", icon = "train-front", tone = "warn", countdownTo = 1_000_000, countdownLabel = "Departs",
        endsAt = 2_000_000, actions = listOf(WatchLiveAction("stop", "Stop", "stop")),
    )
    private val prompt = WatchLive(
        id = "phone:agent-claude-abc", title = "Needs you · Fix the parser", subtitle = "Bash: bin/test --changed",
        tone = "warn", needsYou = true, countdownTo = 1_500_000, countdownLabel = "Time to answer",
        actions = listOf(WatchLiveAction("allow.r1", "Allow"), WatchLiveAction("deny.r1", "Deny")),
    )
    private val approval = WatchApproval(
        id = "approval:main", sessionId = "main", callId = "call_7", title = "Send a WhatsApp message to Gal",
        detail = "Running late, 10 minutes", why = "You asked: “tell Gal I'm late”",
    )

    @Test fun snapshotCarriesTheLivePartBothWays() {
        val part = WatchLivePart(listOf(prompt, train), listOf(approval), listOf(WatchPoint("Planning", "until 17:30", "event", until = 5)))
        val snapshot = DanaSnapshot(suggestionCount = 1).withLive(part)
        assertEquals(part.rev, snapshot.liveRev)
        val read = DanaSnapshot.decode(snapshot.forWatch().encode())!!
        assertEquals(snapshot, read)
        assertEquals(listOf(prompt, train), read.live)
        assertEquals(listOf(approval), read.approvals)
        assertEquals("Planning", read.day!!.single().title)
        assertNull("the phone knows no list yet", read.needs)
        val listed = part.copy(needs = listOf(WatchNeed("task:1", "Water the plants", "", listOf(WatchNeedAct("task:1", "done", "Done")))))
        assertNotEquals("a new list is sent", part.rev, listed.rev)
        assertNotEquals("also an empty one", part.rev, part.copy(needs = emptyList()).rev)
        assertEquals(listed.needs, DanaSnapshot.decode(snapshot.withLive(listed).forWatch().encode())!!.needs)
        assertTrue(snapshot.encode().contains("\"needs_you\":true"))
        assertTrue(snapshot.encode().contains("\"call_id\":\"call_7\""))
    }

    @Test fun anOlderPhoneSnapshotHasNoLivePart() {
        val read = DanaSnapshot.decode("""{"suggestion_count": 2}""")!!
        assertTrue(read.live.isEmpty())
        assertTrue(read.approvals.isEmpty())
        assertEquals("", read.liveRev)
        // No points of the day: the watch shows the events and tasks the older phone sends.
        assertNull(read.day)
        val bare = WatchLive.serializer().decodeOrNull("""{"id": "a:b", "from_a_newer_phone": [1]}""")!!
        assertEquals(0L, bare.countdownTo)
        assertFalse(bare.needsYou)
        assertEquals("neutral", bare.tone)
    }

    @Test fun forWatchKeepsAFewOfEach() {
        val many = DanaSnapshot(
            live = List(7) { WatchLive(id = "a:$it") },
            approvals = List(5) { WatchApproval(id = "approval:$it") },
            day = List(9) { WatchPoint("Point $it") },
        ).forWatch()
        assertEquals(WatchLivePart.MAX_DAY, many.day!!.size)
        assertEquals(WatchLivePart.MAX_LIVE, many.live.size)
        assertEquals(WatchLivePart.MAX_APPROVALS, many.approvals.size)
    }

    @Test fun revFollowsWhatTheWatchShows() {
        val a = WatchLivePart(listOf(train), listOf(approval))
        assertEquals(a.rev, WatchLivePart(listOf(train.copy()), listOf(approval.copy())).rev)
        assertNotEquals(a.rev, WatchLivePart(listOf(train.copy(title = "Departs 17:52")), listOf(approval)).rev)
        assertNotEquals(a.rev, WatchLivePart(listOf(train), emptyList()).rev)
        assertNotEquals(a.rev, a.copy(day = listOf(WatchPoint("Call the garage", "18:00"))).rev)
        assertNotEquals(WatchLivePart().rev, a.rev)
        assertEquals(a, WatchLivePart.decode(a.encode()))
        assertEquals(WatchLivePart(), WatchLivePart.decode(null))
        assertEquals(WatchLivePart(), WatchLivePart.decode("not json"))
    }

    @Test fun rankPutsWhatNeedsYouFirstThenTheNearestCountdown() {
        val now = 500_000L
        val later = WatchLive(id = "later", countdownTo = 900_000)
        val past = WatchLive(id = "past", countdownTo = 100_000)
        val plain = WatchLive(id = "plain")
        val ranked = WatchLive.rank(listOf(plain, past, train, later, prompt), now)
        assertEquals(listOf("phone:agent-claude-abc", "later", "rail:watch-12", "plain", "past"), ranked.map { it.id })
        assertTrue(train.runningAt(1_999_999))
        assertFalse(train.runningAt(2_000_000))
        assertTrue(plain.runningAt(Long.MAX_VALUE))
    }

    @Test fun answerAndReply() {
        val live = WatchAnswer(WatchAnswer.LIVE, "phone:agent-claude-abc", "allow.r1", ref = "w1")
        assertEquals(live, WatchAnswer.decode(live.encode()))
        val ok = WatchAnswer(WatchAnswer.APPROVAL, "approval:main", "approve", "call_7", "w2")
        assertTrue(ok.encode().contains("\"call_id\":\"call_7\""))
        assertEquals(ok, WatchAnswer.decode(ok.encode()))
        val refused = WatchAnswerReply(ok = false, error = "Answered elsewhere.", ref = "w2")
        assertEquals(refused, WatchAnswerReply.decode(refused.encode()))
        assertNull(WatchAnswerReply(ok = true).error)
        assertFalse(WatchAnswerReply(ok = true).encode().contains("error"))
        assertNull(WatchAnswer.decode("nope"))
    }

    @Test fun pathsAndSpokenMessages() {
        assertEquals("/response/waiting_action", WearPaths.response(WearPaths.WAITING_ACTION))
        assertEquals("typed", WearSendMessage.decode("""{"message": "hi"}""")!!.input)
        val spoken = WearSendMessage("main", "lights off", "spoken")
        assertEquals(spoken, WearSendMessage.decode(spoken.encode()))
    }

    @Test fun anApprovalAskedOnTheWatchTravelsByItself() {
        assertEquals(approval, WatchApproval.decode(approval.encode()))
        assertNull(WatchApproval.decode("not json"))
        assertTrue("the watch's card service hears it", WearPaths.APPROVAL_ASKED.startsWith("/wear/dana_"))
    }
}
