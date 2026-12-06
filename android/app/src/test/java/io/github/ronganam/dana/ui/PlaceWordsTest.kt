package io.github.ronganam.dana.ui

import io.github.ronganam.dana.data.models.AboutFact
import io.github.ronganam.dana.data.models.ActionLogEntry
import io.github.ronganam.dana.data.models.ActionWhy
import io.github.ronganam.dana.data.models.SearchResult
import io.github.ronganam.dana.data.models.SelfCheck
import io.github.ronganam.dana.data.signals.SignalSource
import io.github.ronganam.dana.data.watches.Circuit
import io.github.ronganam.dana.data.watches.SourceKind
import io.github.ronganam.dana.data.watches.circuitLine
import io.github.ronganam.dana.data.watches.rowEndWords
import io.github.ronganam.dana.ui.components.isolate
import io.github.ronganam.dana.ui.screens.about.factCaption
import io.github.ronganam.dana.ui.screens.about.setupWords
import io.github.ronganam.dana.ui.screens.notifications.inboxLine
import io.github.ronganam.dana.ui.screens.notifications.itemButtons
import io.github.ronganam.dana.ui.screens.notifications.noiseWords
import io.github.ronganam.dana.ui.screens.notifications.rowTime
import io.github.ronganam.dana.ui.screens.settings.PushTone
import io.github.ronganam.dana.ui.screens.settings.pushWords
import io.github.ronganam.dana.ui.screens.settings.ruleWords
import io.github.ronganam.dana.ui.screens.settings.shortVersion
import io.github.ronganam.dana.ui.screens.settings.updateWords
import io.github.ronganam.dana.ui.screens.signals.signalHelp
import io.github.ronganam.dana.ui.screens.signals.sourceLine
import io.github.ronganam.dana.ui.shell.SearchPhase
import io.github.ronganam.dana.ui.shell.searchPhase
import io.github.ronganam.dana.ui.viewmodels.ActionLogText
import io.github.ronganam.dana.ui.viewmodels.AppRule
import io.github.ronganam.dana.ui.viewmodels.SearchController
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Test
import java.time.LocalDateTime
import java.time.ZoneOffset
import java.time.ZonedDateTime

/** The places' words: plain sentences, one rule vocabulary, states in words. */
class PlaceWordsTest {
    @Test
    fun oneRuleVocabularyEverywhere() {
        assertEquals(listOf("Always tell me", "Let Dana decide", "Keep quiet"), AppRule.entries.map { it.label })
        assertEquals(AppRule.ALERT, AppRule.ofAction("alert"))
        assertEquals(AppRule.QUIET, AppRule.ofAction("mute"))
        assertEquals(AppRule.NORMAL, AppRule.ofAction("important"))
        assertEquals(AppRule.NORMAL, AppRule.ofAction(null))
        assertEquals("Keep quiet", ruleWords("mute"))
        assertEquals("Let Dana decide", ruleWords("none"))
        assertEquals("none", AppRule.NORMAL.serverAction)
    }

    @Test
    fun theInboxLines() {
        assertEquals("Nothing waiting on your phone", inboxLine(0, 0, 0))
        assertEquals("9 on your phone · 1 needs you", inboxLine(9, 1, 3))
        assertEquals("9 on your phone · 2 need you", inboxLine(9, 2, 3))
        assertEquals("9 on your phone · 3 noise", inboxLine(9, 0, 3))
        assertEquals("No noise" to "What's left is worth a look.", noiseWords(0, emptyList()))
        assertEquals("1 is noise" to "Mostly ${isolate("Instagram")}", noiseWords(1, listOf("Instagram")))
        assertEquals(
            "12 are noise" to "Mostly ${isolate("A")}, ${isolate("B")} and ${isolate("C")}",
            noiseWords(12, listOf("A", "B", "C"))
        )
    }

    @Test
    fun oneFilledActionPerWaitingItem() {
        val reply = itemButtons(canReply = true, appButtons = listOf("Mark as read"))
        assertEquals("Reply", reply.primary)
        assertEquals(listOf("Open", "In 1 h", "Clear"), reply.secondaries)
        assertEquals(listOf("Mark as read"), reply.overflow)
        assertEquals("Open", itemButtons(false, emptyList()).primary)
    }

    @Test
    fun rowTimesInWords() {
        val now = LocalDateTime.of(2026, 12, 4, 15, 0)
        assertEquals("09:12", rowTime(LocalDateTime.of(2026, 12, 4, 9, 12), now))
        assertEquals("Tue", rowTime(LocalDateTime.of(2026, 12, 1, 9, 12), now))
        assertEquals("20 Nov", rowTime(LocalDateTime.of(2026, 11, 20, 9, 12), now))
        assertNull(rowTime(null, now))
    }

    @Test
    fun settingsWithoutJargon() {
        assertEquals("10.10", shortVersion("10.10.0"))
        assertEquals("10.10.3", shortVersion("10.10.3"))
        assertEquals("10.0", shortVersion("10.0"))
        assertEquals("Version 10.10" to "Up to date", updateWords("10.10.0", null, checked = true, failed = false, progress = null))
        assertEquals("Version 10.10" to "Checking for updates…", updateWords("10.10.0", null, checked = false, failed = false, progress = null))
        assertEquals("Version 10.10" to "Couldn't check: your server didn't answer.", updateWords("10.10.0", null, checked = true, failed = true, progress = null))
        assertEquals("Version 10.10" to "10.11 is ready to install", updateWords("10.10.0", "10.11.0", checked = true, failed = false, progress = null))
        assertEquals("Version 10.10" to "Downloading 10.11… 40%", updateWords("10.10.0", "10.11.0", checked = true, failed = false, progress = 40))
    }

    @Test
    fun pushInOneRowPerState() {
        assertEquals(PushTone.FAILED, pushWords(false, null, true, "Token rejected", "09:00").tone)
        val app = pushWords(true, null, false, null, "")
        assertEquals("Push needs an app" to PushTone.NEEDS_YOU, app.title to app.tone)
        assertEquals("Setting up push…", pushWords(false, null, false, null, "").title)
        val on = pushWords(true, "ntfy", true, null, "2 min ago")
        assertEquals("Push is on", on.title)
        assertEquals("Through ntfy · last ping 2 min ago", on.line)
        assertEquals(PushTone.OK, on.tone)
    }

    @Test
    fun watchRowsSayWhatTheyDo() {
        assertEquals("Gal on WhatsApp · Tell me", circuitLine(Circuit(SourceKind.Message, "Gal on WhatsApp", "Every time", null, "Tell me")))
        assertEquals(
            "Your bank · Over ₪500 · AI check · Tell me",
            circuitLine(Circuit(SourceKind.Money, "Your bank", "Over ₪500", "Looks unusual", "Tell me"))
        )
        assertEquals("Needs you", rowEndWords(paused = true, closed = false, waiting = true, running = false, lastFired = "14:02", quietUntil = null))
        assertEquals("Paused", rowEndWords(paused = true, closed = false, waiting = false, running = false, lastFired = "14:02", quietUntil = null))
        assertEquals("Fired 14:02", rowEndWords(false, false, false, false, "14:02", null))
        assertEquals("From 08:00", rowEndWords(false, false, false, false, null, "From 08:00"))
        assertNull(rowEndWords(false, false, false, false, null, null))
    }

    @Test
    fun searchStates() {
        assertEquals(SearchPhase.LOOKING, searchPhase("milk", SearchController.State(query = "mil")))
        assertEquals(SearchPhase.LOOKING, searchPhase("milk", SearchController.State(query = "milk", searching = true)))
        assertEquals(SearchPhase.FAILED, searchPhase("milk", SearchController.State(query = "milk", failed = true)))
        assertEquals(SearchPhase.NOTHING, searchPhase(" milk ", SearchController.State(query = "milk")))
        val one = SearchResult(kind = "task", id = "1", title = "Buy milk", subtitle = "")
        assertEquals(SearchPhase.FOUND, searchPhase("milk", SearchController.State(query = "milk", results = listOf(one))))
    }

    @Test
    fun aboutYouAndSetup() {
        assertNull(factCaption(AboutFact("1", "Likes tea", "you added this", "owner")))
        assertEquals("learned from a call with Gal", factCaption(AboutFact("2", "Has a dog", "a call with Gal", "call")))
        assertEquals("Checking…" to false, setupWords(emptyList(), loading = true))
        assertEquals("No checks from your server" to false, setupWords(emptyList(), loading = false))
        val ok = SelfCheck("a", "Push", true, "", null)
        val bad = SelfCheck("b", "Calendar", false, "Sign in again", null)
        val ignored = SelfCheck("c", "Maps", false, "", "2026-12-10T00:00")
        assertEquals("All set" to false, setupWords(listOf(ok, ignored), loading = false))
        assertEquals("1 needs you" to true, setupWords(listOf(ok, bad), loading = false))
        assertEquals("2 need you" to true, setupWords(listOf(bad, bad.copy(key = "d")), loading = false))
    }

    @Test
    fun signalStatesInWords() {
        val now = ZonedDateTime.of(2026, 11, 22, 12, 0, 0, 0, ZoneOffset.UTC)
        assertEquals("In use · last 07:12 · unlock", sourceLine(SignalSource("phone", "Dana's phone app", true, "2026-11-22T07:12:03Z", "unlock"), now))
        assertEquals("Nothing yet", sourceLine(SignalSource("open_meteo", "Open-Meteo", false, null, ""), now))
        assertEquals("Dana hears that you arrived or left, never where you are.", signalHelp("location"))
        assertNull(signalHelp("screen"))
    }

    @Test
    fun whatDanaDidOutcomes() {
        fun e(outcome: String) = ActionLogEntry("1", "2026-12-04T09:30:00", "action", "Turned on the lights", ActionWhy("watch", null, "Sunset"),
            outcome, "ha.turn_on", null, null, null, null, null)
        assertEquals("Done", ActionLogText.outcomeWord(e("done")))
        assertEquals("Didn't work", ActionLogText.outcomeWord(e("failed")))
        assertEquals("Not answered", ActionLogText.outcomeWord(e("no_answer")))
        assertEquals("Watch “Sunset” · 09:30", ActionLogText.rowLine(e("done")))
    }
}
