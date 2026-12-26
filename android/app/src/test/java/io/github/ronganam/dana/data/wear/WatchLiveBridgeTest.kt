package io.github.ronganam.dana.data.wear

import io.github.ronganam.dana.data.models.LiveAction
import io.github.ronganam.dana.data.models.LiveActivity
import io.github.ronganam.dana.data.models.LiveCountdown
import io.github.ronganam.dana.data.network.ApiException
import io.github.ronganam.dana.data.network.LiveApi
import io.github.ronganam.dana.data.network.NowApi
import io.github.ronganam.dana.data.network.ApiJson
import io.github.ronganam.dana.protocol.WatchApproval
import io.github.ronganam.dana.protocol.WatchLiveAction
import io.github.ronganam.dana.protocol.WatchLivePart
import io.github.ronganam.dana.protocol.WatchNeed
import io.github.ronganam.dana.protocol.WearApprovalPrompt
import io.github.ronganam.dana.push.ShadeState
import kotlinx.serialization.json.JsonObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test
import java.io.IOException
import java.time.OffsetDateTime

/** What the phone tells the watch is live and waiting, from the server's own payloads. */
class WatchLiveBridgeTest {
    private val fixture = LiveApi.parse(WatchLiveBridgeTest::class.java.classLoader!!.getResource("live_web.json")!!.readText())
    private fun ms(iso: String) = OffsetDateTime.parse(iso).toInstant().toEpochMilli()

    @Test fun aTrainFromTheFixture() {
        val train = WatchLiveBridge.toWatch(fixture.first { it.id == "rail:watch-12" })!!
        assertEquals("Departs 17:46 (+4)", train.title)
        assertEquals("Platform 3 · Arrives 18:35", train.subtitle)
        assertEquals("Central → Harbour · Train 404", train.context)
        assertEquals(ms("2026-11-25T17:46:00+02:00"), train.countdownTo)
        assertEquals("Departs", train.countdownLabel)
        assertEquals(ms("2026-11-25T18:40:00+02:00"), train.endsAt)
        // Earlier / Next switch choices on the phone; the watch gets Stop only.
        assertEquals(listOf(WatchLiveAction("stop", "Stop", "stop")), train.actions)
        assertFalse("a train asks nothing", train.needsYou)
    }

    @Test fun anEndedActivityIsNotLive() {
        assertNull(WatchLiveBridge.toWatch(fixture.first { it.id == "phone:agent-claude-abc" }))
        val now = ms("2026-11-25T17:30:00+02:00")
        assertEquals(listOf("rail:watch-12"), WatchLiveBridge.liveFor(fixture, now).map { it.id })
        assertTrue("past its end", WatchLiveBridge.liveFor(fixture, ms("2026-11-25T18:41:00+02:00")).isEmpty())
    }

    @Test fun aPermissionPromptNeedsYouAndComesFirst() {
        val prompt = LiveActivity(
            id = "phone:agent-claude-def", addon = "phone", title = "Needs you · Fix the parser", text = "Bash: bin/test --changed",
            tone = "warn", chip = "Allow?", countdown = LiveCountdown("2026-11-25T17:32:00+02:00", "Time to answer"),
            actions = listOf(LiveAction("allow.r1", "Allow"), LiveAction("always.r1", "Allow for session"), LiveAction("deny.r1", "Deny")),
        )
        val w = WatchLiveBridge.toWatch(prompt)!!
        assertTrue(w.needsYou)
        assertEquals("Bash: bin/test --changed", w.subtitle)
        assertEquals(listOf("allow.r1", "always.r1", "deny.r1"), w.actions.map { it.id })
        val ranked = WatchLiveBridge.liveFor(fixture + prompt, ms("2026-11-25T17:30:00+02:00"))
        assertEquals(listOf("phone:agent-claude-def", "rail:watch-12"), ranked.map { it.id })
        // A neutral activity with an action is not asking anything.
        assertFalse(WatchLiveBridge.needsYou("neutral", listOf(WatchLiveAction("add", "+5 min"))))
        assertFalse(WatchLiveBridge.needsYou("warn", listOf(WatchLiveAction("stop", "Stop", "stop"))))
    }

    private fun item(json: String) = NowApi.parse("""{"items":[$json]}""").items.single()

    private val approvalJson = """{"id":"approval:main","kind":"approval","source":"Chat · Dana","title":"Send a WhatsApp message to Gal",
        "why":"You asked: “tell Gal I'm late”","primary":{"action":"open","label":"Review","client":true},
        "secondary":[{"action":"approve","label":"Approve","args":{"call_id":"call_7"}},{"action":"deny","label":"Deny","args":{"call_id":"call_7"}}],
        "ref":{"type":"thread","id":"main"},
        "blocks":[{"type":"text","label":"Message","text":"Running late, 10 minutes"},{"type":"facts","label":"Details","items":["To: Gal"]}]}"""

    @Test fun aNowApprovalForTheWatch() {
        val a = WatchLiveBridge.approvalOf(item(approvalJson))!!
        assertEquals("approval:main", a.id)
        assertEquals("main", a.sessionId)
        assertEquals("call_7", a.callId)
        assertEquals("Send a WhatsApp message to Gal", a.title)
        assertEquals("Running late, 10 minutes\nTo: Gal", a.detail)
        assertEquals("You asked: “tell Gal I'm late”", a.why)
        assertFalse(a.cut)
        assertEquals("", a.asker)
    }

    @Test fun aConnectedAppsApprovalReachesTheWatchWithItsNoOnly() {
        val asked = WatchLiveBridge.approvalOf(item(approvalJson.replace("\"ref\":", "\"card\":{\"asker\":\"Claude\",\"title\":\"x\"},\"ref\":")))!!
        assertEquals("Claude", asked.asker)
        // Short as it is: cut, so even a watch from before `asker` offers only the no and "Open on phone".
        assertTrue(asked.cut)
        assertEquals("Running late, 10 minutes\nTo: Gal", asked.detail)
    }

    @Test fun theBridgeNeverApprovesAHeldCallFromTheWatch() {
        val refused = WatchLiveBridge.refusal(WatchLiveBridge.CardOnly())
        assertTrue(refused.startsWith("Not approved"))
        assertTrue(WatchLiveBridge.refusal(io.github.ronganam.dana.data.network.ApiException(403, "card_only")).startsWith("Not approved"))
    }

    @Test fun aLongApprovalIsCutAndAPickIsNotOffered() {
        val long = "x".repeat(WatchLiveBridge.MAX_DETAIL + 50)
        val cut = WatchLiveBridge.approvalOf(item(approvalJson.replace("Running late, 10 minutes", long)))!!
        assertTrue(cut.cut)
        assertEquals(WatchLiveBridge.MAX_DETAIL, cut.detail.length)
        assertTrue(WatchLiveBridge.approvalOf(item(approvalJson.replace("Running late, 10 minutes", "Cut by the server…")))!!.cut)
        val pick = item("""{"id":"approval:s2","kind":"approval","title":"Which one?","primary":{"action":"open","label":"Pick","client":true},"secondary":[],
            "blocks":[{"type":"facts","label":"Options","items":["A","B"]}]}""")
        assertNull(WatchLiveBridge.approvalOf(pick))
        assertNull(WatchLiveBridge.approvalOf(item("""{"id":"task:1","kind":"reminder","title":"Call the bank"}""")))
    }

    private val dayNow = java.time.ZonedDateTime.parse("2026-12-15T17:00:00+02:00")
    private fun dayPayload(items: String = "") =
        NowApi.parse(WatchLiveBridgeTest::class.java.classLoader!!.getResource("day_web.json")!!.readText().trimEnd().dropLast(1) + ""","items":[$items]}""")

    @Test fun theDaysPointsWhatIsOnFirstThenWhatAsksThenAhead() {
        val task = """{"id":"task:t-fired","kind":"reminder","title":"Send the form","ref":{"type":"task","id":"t-fired"},"primary":{"action":"done","label":"Done"}}"""
        val chat = """{"id":"notif:n-gal","kind":"notification","title":"Are you coming?","ref":{"type":"notification","id":"n-gal"}}"""
        val day = WatchLiveBridge.dayOf(dayPayload("$chat,$task"), dayNow)
        // Somebody's message is a count on the watch (its people waiting), never a line of the day.
        assertEquals(
            listOf("Planning" to "until 17:30", "Send the form" to "", "1:1 with Noa" to "17:30", "Call the garage" to "18:00",
                "Take the parcel from the desk" to "about 18:30", "Trains home" to "about 18:30"),
            day.map { it.title to it.at }
        )
        assertEquals(listOf("Send the form"), day.filter { it.asks }.map { it.title })
        // A meeting that ended and a point whose time passed go by themselves; a moment stays until the day turns.
        val at1750 = ms("2026-12-15T17:50:00+02:00")
        assertEquals(listOf("Send the form", "Call the garage", "Take the parcel from the desk", "Trains home"), day.filter { it.shownAt(at1750) }.map { it.title })
        assertTrue(day.none { it.shownAt(ms("2026-12-16T04:00:00+02:00")) })
    }

    @Test fun refusalsInWords() {
        assertEquals("Dana isn't reachable.", WatchLiveBridge.refusal(IOException("down")))
        assertEquals("Already answered, or Dana is still working.", WatchLiveBridge.refusal(ApiException(409, "gone")))
        assertEquals("That isn't waiting any more.", WatchLiveBridge.refusal(ApiException(400, "unknown_action")))
        assertEquals("That didn't work.", WatchLiveBridge.refusal(IllegalStateException()))
    }

    @Test fun theWatchGetsTheServersListOfWhatNeedsTheOwner() {
        val state = ShadeState.from(ApiJson.parseToJsonElement(javaClass.classLoader!!.getResource("shade_web.json")!!.readText()) as JsonObject)!!
        val needs = WatchLiveBridge.needsOf(state)
        assertEquals(state.count, needs.size)
        assertEquals("done", needs[0].acts.single().action)
        val day = NowApi.parse(javaClass.classLoader!!.getResource("day_web.json")!!.readText())
        assertEquals(listOf("notif:n-gal", "task:t-fired"), WatchLiveBridge.needsOf(day)!!.map { it.key })
        assertNull("an older server", WatchLiveBridge.needsOf(NowApi.parse("""{"line": {}}""")))
    }

    @Test fun anApprovalOffTheListGoesAndANewOneIsReadForItsWords() {
        val part = WatchLivePart(approvals = listOf(WatchApproval("approval:a"), WatchApproval("held:b")))
        val kept = WatchLiveBridge.withNeeds(part, listOf(WatchNeed("held:b", "Add an event"), WatchNeed("task:1", "Water the plants")))
        assertEquals(listOf("held:b"), kept.approvals.map { it.id })
        assertFalse(WatchLiveBridge.lacksApproval(kept))
        assertTrue(WatchLiveBridge.lacksApproval(WatchLiveBridge.withNeeds(kept, listOf(WatchNeed("held:b"), WatchNeed("approval:c")))))
    }

    @Test fun aRequestMadeOnTheWatchAsksThereAndThePhonesCopyStaysOnThePhone() {
        val prompt = WearApprovalPrompt(toolName = "send_message", toolCallId = "c9", title = "Send a message to Gal", body = "Running late", yes = "Send", no = "Don't send")
        val asked = WatchLiveBridge.askedOnWatch("told", prompt, nowMs = 1_000)
        assertEquals(
            WatchApproval(id = "approval:told", sessionId = "told", callId = "c9", title = "Send a message to Gal", detail = "Running late", yes = "Send", no = "Don't send"),
            asked
        )
        assertTrue(WatchLiveBridge.toldOnWatch("approval:told"))
        WatchLiveBridge.withNeeds(WatchLivePart(), emptyList(), nowMs = 2_000)
        assertTrue("a list from before the question says nothing", WatchLiveBridge.toldOnWatch("approval:told"))
        WatchLiveBridge.withNeeds(WatchLivePart(), listOf(WatchNeed("approval:told")), nowMs = 60_000)
        assertTrue(WatchLiveBridge.toldOnWatch("approval:told"))
        WatchLiveBridge.withNeeds(WatchLivePart(), emptyList(), nowMs = 61_000)
        assertFalse("answered: the next one there is the phone's again", WatchLiveBridge.toldOnWatch("approval:told"))
    }

    @Test fun whatTheWatchMayNotApproveStaysSoWhenItAsks() {
        val asked = WatchLiveBridge.askedOnWatch("told2", WearApprovalPrompt(toolCallId = "c1", toolName = "run", cut = true, asker = "Claude"))
        assertTrue(asked.cut)
        assertEquals("Claude", asked.asker)
        assertEquals("run", asked.title)
    }
}
