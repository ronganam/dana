package io.github.ronganam.dana.watches

import io.github.ronganam.dana.data.models.ChatMessage
import io.github.ronganam.dana.data.models.LiveAction
import io.github.ronganam.dana.data.models.LiveActivity
import io.github.ronganam.dana.data.models.ToolCallEntry
import io.github.ronganam.dana.data.network.ApiJson
import io.github.ronganam.dana.data.watches.CheckGroup
import io.github.ronganam.dana.data.watches.MarkKind
import io.github.ronganam.dana.data.watches.RunStepState
import io.github.ronganam.dana.data.watches.SourceKind
import io.github.ronganam.dana.data.watches.TraceRow
import io.github.ronganam.dana.data.watches.Watch
import io.github.ronganam.dana.data.watches.WatchActionSpec
import io.github.ronganam.dana.data.watches.WatchApp
import io.github.ronganam.dana.data.watches.rowWords
import io.github.ronganam.dana.data.watches.saidLabel
import io.github.ronganam.dana.data.watches.takeOverWords
import io.github.ronganam.dana.data.watches.WatchCondition
import io.github.ronganam.dana.data.watches.WatchSpec
import io.github.ronganam.dana.data.watches.WatchTrace
import io.github.ronganam.dana.data.watches.WatchTrigger
import io.github.ronganam.dana.data.watches.circuitOf
import io.github.ronganam.dana.data.watches.conditionWords
import io.github.ronganam.dana.data.watches.countChecks
import io.github.ronganam.dana.data.watches.draftOf
import io.github.ronganam.dana.data.watches.groupChecks
import io.github.ronganam.dana.data.watches.groupCount
import io.github.ronganam.dana.data.watches.pausedWords
import io.github.ronganam.dana.data.watches.quietUntil
import io.github.ronganam.dana.data.watches.reasonWords
import io.github.ronganam.dana.data.watches.runSteps
import io.github.ronganam.dana.data.watches.standingRows
import io.github.ronganam.dana.data.watches.statusWords
import io.github.ronganam.dana.data.watches.summaryWords
import io.github.ronganam.dana.data.watches.todays
import io.github.ronganam.dana.data.watches.trackMarks
import io.github.ronganam.dana.data.watches.trackStart
import io.github.ronganam.dana.data.watches.watchRuns
import io.github.ronganam.dana.data.watches.StepKind
import io.github.ronganam.dana.data.watches.watchSteps
import io.github.ronganam.dana.data.watches.whenWords
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.jsonObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test
import java.time.LocalDate
import java.time.ZoneId
import java.time.ZonedDateTime

/** The Watching place's words and counts, from watches, traces and live activities. */
class WatchesViewTest {
    private val zone = ZoneId.of("Asia/Jerusalem")
    private val today = LocalDate.of(2026, 11, 27)
    private val now = ZonedDateTime.of(2026, 11, 27, 14, 0, 0, 0, zone)

    private fun fixture(): JsonObject =
        ApiJson.parseToJsonElement(javaClass.classLoader!!.getResource("watches_web.json")!!.readText()).jsonObject

    private fun row(outcome: String, at: String = "2026-11-27T13:43:00+02:00", reason: String = "", summary: String = "") =
        TraceRow(at = at, outcome = outcome, reason = reason, summary = summary)

    @Test fun readsTheServersWatchesAndDrawsTheirCircuits() {
        val f = fixture()
        val list = ApiJson.decodeFromJsonElement(io.github.ronganam.dana.data.watches.WatchDetail.serializer(), f.getValue("detail_agent"))
        val dish = circuitOf(list.watch.parsed)
        assertEquals(SourceKind.Home, dish.sourceKind) // a Home Assistant notification reads as Home
        assertEquals("Home Assistant notification", dish.source)
        assertEquals("Says “\u2068dishwasher\u2069” or “\u2068מדיח\u2069”", dish.rule)
        assertEquals("Ask Gal on WhatsApp to empty the dishwasher", dish.action)
        assertNull(dish.ai)

        val trace = ApiJson.decodeFromJsonElement(WatchTrace.serializer(), f.getValue("trace"))
        assertEquals(listOf("fired"), trace.trace.map { it.outcome })
    }

    @Test fun aWatchWhoseConnectedAppCannotActStaysPausedWithNoSwitch() {
        // The server's payload (`app` {id, name, usable}): a watch an app made stays that app's for good, and while
        // the app cannot act the server refuses to turn it on (400 service.ORPHAN), so the page offers no switch.
        val list = ApiJson.decodeFromJsonElement(io.github.ronganam.dana.data.watches.WatchList.serializer(), fixture().getValue("list")).watches
        val stuck = list.single { it.app != null }
        assertEquals("Notes app", stuck.app!!.name)
        assertFalse(stuck.app!!.usable)
        assertTrue(stuck.isPaused && stuck.cannotResume && !stuck.switchable)
        assertEquals("“\u2068Notes app\u2069” made this watch and can no longer act for you, so it stays paused: what it does was " +
            "written by that app. Delete it, or ask for a watch of your own.", takeOverWords(stuck))
        assertEquals("Asked by \u2068Notes app\u2069, a connected app", saidLabel(stuck))
        assertEquals("Stays paused · \u2068Notes app\u2069 can no longer act for you", rowWords(stuck, now))
        // Removed: no name. Still running when the app stopped (until its next fire pauses it): it can be paused.
        val gone = stuck.copy(app = WatchApp(id = "x", name = "", usable = false))
        assertTrue(takeOverWords(gone)!!.startsWith("A connected app that was removed made this watch"))
        assertEquals("Asked by a connected app that was removed", saidLabel(gone))
        assertTrue(stuck.copy(status = "active").switchable)
        // The app can act again (resumed): the watch is resumed as before, still the app's.
        val back = stuck.copy(app = stuck.app!!.copy(usable = true))
        assertTrue(back.switchable && !back.cannotResume)
        assertNull(takeOverWords(back))
        assertEquals("Asked by \u2068Notes app\u2069, a connected app", saidLabel(back))
        // The user's own watches: unchanged.
        list.filter { it.app == null }.forEach { w ->
            assertNull(takeOverWords(w)); assertEquals("You said", saidLabel(w)); assertEquals(!w.isClosed, w.switchable)
        }
    }

    @Test fun aWatchSaysWhatItDoesWithoutAskingAndWhenDanaLooked() {
        val list = ApiJson.decodeFromJsonElement(io.github.ronganam.dana.data.watches.WatchList.serializer(), fixture().getValue("list")).watches
        // Two calls it was offered to do by itself: each is the user's to turn round.
        val rows = standingRows(list.single { it.title == "Evening chores" })
        assertEquals(listOf("Done without asking" to "Ask me again", "Asks you first" to "Don't ask again"), rows.map { it.note to it.button })
        assertEquals(listOf(false, true), rows.map { it.turnOn })
        assertTrue(rows[0].title.contains("Take the bins out"))

        // A web page: Dana goes to look, so the watch says when; the trigger reads as words.
        val hall = list.single { it.title == "Winter concert tickets" }
        val later = java.time.Instant.ofEpochMilli(hall.lookedMs!!).atZone(zone).plusMinutes(20)
        assertTrue(statusWords(hall, later).endsWith(" · looked 20 min ago"))
        assertEquals("Web page · tells you · looked 20 min ago", rowWords(hall, later))
        assertEquals(SourceKind.Page, circuitOf(hall.parsed).sourceKind)
        val steps = watchSteps(hall.parsed, later)
        // The page's address once, in When; its message, only places the page fills in, as words.
        assertEquals(listOf("The page \u2068hall.example/winter\u2069 changes"), steps[0].lines)
        assertEquals(listOf(StepKind.When, StepKind.Then), steps.map { it.kind })
        assertEquals(listOf("Tells you what happened"), steps[1].lines)
        assertNull(pausedWords(hall))

        // Paused by Dana: why, until it is on again.
        val lamp = list.single { it.title == "The desk lamp gets cheaper" }
        assertEquals("The page is gone, so Dana can't look at it any more.", pausedWords(lamp))
        assertEquals("Web page · tells you · Dana paused it", rowWords(lamp, later))
        assertEquals(listOf("Price under 300"), watchSteps(lamp.parsed, later)[1].lines)
        assertNull(pausedWords(lamp.copy(status = "active")))
    }

    @Test fun messageAppsAndBooleanConditionsReadAsWords() {
        val spec = WatchSpec(
            title = "Courier wants a time",
            triggers = listOf(WatchTrigger(eventType = "phone.notification.received", where = listOf(
                WatchCondition("app", "eq", "WhatsApp"), WatchCondition("is_group", "eq", "false")),
                semantic = "A courier asks when to deliver")),
            onMatch = listOf(WatchActionSpec(type = "notify")),
        )
        val c = circuitOf(spec)
        assertEquals(SourceKind.Message, c.sourceKind)
        assertEquals("WhatsApp message", c.source)
        assertEquals("Not a group", c.rule)
        assertEquals("A courier asks when to deliver", c.ai)
        assertEquals("Tell you", c.action)
    }

    @Test fun chatKindsReadAsWords() {
        assertEquals("A private chat", conditionWords(WatchCondition("chat_kind", "eq", "person")))
        assertEquals("In a group", conditionWords(WatchCondition("chat_kind", "eq", "group")))
        assertEquals("A status update", conditionWords(WatchCondition("chat_kind", "eq", "broadcast")))
        assertEquals("Chat not “\u2068channel\u2069”", conditionWords(WatchCondition("chat_kind", "ne", "channel")))
    }

    @Test fun onlyRunsOfWatchesCountAndAWaitingOneComesFirst() {
        val runs = watchRuns(listOf(
            LiveActivity(id = "watches:run:watch-3c2cc3536851:r1", text = "Using list_notifications", updatedAt = "2026-11-27T13:40:00+02:00"),
            LiveActivity(id = "watches:run:watch-3c2cc3536851-2:r2", text = "Remember it", updatedAt = "2026-11-27T13:30:00+02:00",
                actions = listOf(LiveAction("approve", "Approve"), LiveAction("deny", "Deny"))),
            LiveActivity(id = "watches:run:watch-7082b1ffb838:r3", ended = true),
            LiveActivity(id = "trains:ride:1"),
        ))
        assertEquals(setOf("3c2cc3536851"), runs.keys)
        val run = runs.getValue("3c2cc3536851")
        assertTrue(run.waiting)
        assertTrue(run.approveHere)
        assertEquals("watch-3c2cc3536851-2", run.sessionId)
    }

    @Test fun aRunWhoseActivityOffersOnlyDenyStillWaitsForYou() {
        // A connected app's watch (or a card too long for the activity): Deny only, its yes on the card in the chat.
        val runs = watchRuns(listOf(
            LiveActivity(id = "watches:run:watch-abc:r1", text = "Claude asks to send a message · open it to read all and answer",
                actions = listOf(LiveAction("deny", "Deny"))),
            LiveActivity(id = "watches:run:watch-def:r2", text = "Using search", actions = listOf(LiveAction("stop", "Stop"))),
        ))
        val asked = runs.getValue("abc")
        assertTrue(asked.waiting)
        assertFalse(asked.approveHere)
        assertEquals("watch-abc", asked.sessionId)
        assertFalse(runs.getValue("def").waiting)
    }

    @Test fun aRunsStepsAreItsToolsAfterTheWatchsMessageThenYourOk() {
        val run = watchRuns(listOf(LiveActivity(id = "watches:run:watch-abc:r", actions = listOf(LiveAction("approve"))))).getValue("abc")
        val msgs = listOf(
            ChatMessage(sender = "you", message = "older", isUser = true),
            ChatMessage(sender = "dana", message = "", isUser = false, toolCall = ToolCallEntry("old_tool", "", "", succeeded = true)),
            ChatMessage(sender = "you", message = "The watch fired", isUser = true),
            ChatMessage(sender = "dana", message = "", isUser = false, toolCall = ToolCallEntry("list_notifications", "", "", succeeded = true)),
            ChatMessage(sender = "dana", message = "", isUser = false, toolCall = ToolCallEntry("remember_info", "", "", requiresApproval = true)),
        )
        val steps = runSteps(msgs, run)
        assertEquals(listOf("List notifications", "Your OK"), steps.map { it.label })
        assertEquals(listOf(RunStepState.Done, RunStepState.Waiting), steps.map { it.state })
    }

    @Test fun todaysChecksAreCountedAlongTheCircuit() {
        val rows = listOf(
            row("fired"), row("semantic_no"), row("drop"), row("drop"),
            row("unstored", summary = "41 more checks not stored this hour"),
            row("fired", at = "2026-11-26T22:00:00+02:00"),
        )
        val c = countChecks(todays(rows, today, zone))
        assertEquals(45, c.checks)
        assertEquals(2, c.passedRule)
        assertEquals(1, c.aiNo)
        assertEquals(1, c.fired)
    }

    @Test fun checksGroupByOutcomeInOrder() {
        val g = groupChecks(listOf(row("drop"), row("fired"), row("cooldown"), row("unstored", summary = "3 more checks")))
        assertEquals(listOf(CheckGroup.Fired, CheckGroup.RuleNo, CheckGroup.Other), g.keys.toList())
        assertEquals(4, groupCount(g.getValue(CheckGroup.RuleNo)))
    }

    @Test fun reasonsReadAsPlainWords() {
        assertEquals("App was “\u2068Gmail\u2069”", reasonWords(row("drop", reason = "app eq \"WhatsApp\" ← \"Gmail\"")))
        assertEquals("At 13:43, outside 23:00–06:00", reasonWords(row("during", reason = "during 23:00-06:00 ← 13:43")))
        assertEquals("No “\u2068finished\u2069” or “\u2068done\u2069” in it", reasonWords(row("drop", reason = "keywords \"finished|done\" not in the text")))
        assertEquals("Amount was 120", reasonWords(row("drop", reason = "amount gt \"500\" ← \"120\"")))
        assertEquals("The AI check did not answer", reasonWords(row("semantic_failed")))
    }

    @Test fun aFireWaitingForYouIsHeldOnTheTrack() {
        val fired = row("fired", at = "2026-11-27T13:43:00+02:00")
        val held = trackMarks(listOf(fired, row("drop", at = "2026-11-27T09:00:00+02:00")), heldSince = fired.atMs)
        assertEquals(listOf(MarkKind.Dropped, MarkKind.Held), held.map { it.kind })
        assertEquals(MarkKind.Fired, trackMarks(listOf(fired)).single().kind)
        val six = today.atTime(6, 0).atZone(zone).toInstant().toEpochMilli()
        assertEquals(six, trackStart(held, today, zone))
        val early = trackMarks(listOf(row("drop", at = "2026-11-27T03:00:00+02:00")))
        assertEquals(today.atStartOfDay(zone).toInstant().toEpochMilli(), trackStart(early, today, zone))
    }

    @Test fun wordsForTheList() {
        val at = { s: String -> ZonedDateTime.parse(s).toInstant().toEpochMilli() }
        assertEquals("08:31", whenWords(at("2026-11-27T08:31:00+02:00"), now))
        assertEquals("Tue", whenWords(at("2026-11-24T08:31:00+02:00"), now))
        assertEquals("9 Nov", whenWords(at("2026-11-09T08:31:00+02:00"), now))
        val ws = listOf(Watch(id = "a"), Watch(id = "b"), Watch(id = "c", status = "paused"))
        assertEquals("2 on, 1 paused. One needs you.", summaryWords(ws, 1))
        assertEquals("2 on, 1 paused.", summaryWords(ws, 0))
    }

    @Test fun quietHoursShowTheirStartOnlyWhenNotNow() {
        val spec = WatchSpec(triggers = listOf(WatchTrigger(during = "23:00-06:00")))
        assertEquals("From 23:00", quietUntil(spec, now))
        assertNull(quietUntil(spec, now.withHour(2)))
        assertNull(quietUntil(WatchSpec(), now))
    }

    @Test fun aDraftIsTheWordsAToolWouldSend() {
        assertEquals("Tomorrow 10:00 works", draftOf("{\"chat\":\"x\",\"text\":\"Tomorrow 10:00 works\"}"))
        assertNull(draftOf("{\"entity\":\"light.x\"}"))
        assertNull(draftOf("not json"))
    }

    @Test
    fun aRefusalShowsOnlySentencesWrittenForPeople() {
        assertEquals(
            listOf("Watches can't read SMS yet."),
            io.github.ronganam.dana.data.watches.userFacingErrors(listOf("the answer was not a JSON spec", "Watches can't read SMS yet.", "KeyError: 'triggers'"))
        )
    }
}
