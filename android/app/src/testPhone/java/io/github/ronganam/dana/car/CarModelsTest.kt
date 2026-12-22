package io.github.ronganam.dana.car

import io.github.ronganam.dana.data.models.CalendarEvent
import io.github.ronganam.dana.data.models.LiveAction
import io.github.ronganam.dana.data.models.LiveActivity
import io.github.ronganam.dana.data.models.LiveCountdown
import io.github.ronganam.dana.data.models.LocationTrigger
import io.github.ronganam.dana.data.models.NowAction
import io.github.ronganam.dana.data.models.NowBlock
import io.github.ronganam.dana.data.models.NowItem
import io.github.ronganam.dana.data.models.NowNotificationCounts
import io.github.ronganam.dana.data.models.NowPayload
import io.github.ronganam.dana.data.models.OpenLoop
import io.github.ronganam.dana.data.models.Task
import io.github.ronganam.dana.data.models.Triggers
import io.github.ronganam.dana.data.network.RunEvent
import kotlinx.serialization.json.JsonObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test
import java.nio.ByteBuffer
import java.nio.ByteOrder
import java.time.Instant
import java.time.ZoneId

/** Unit tests for the car screens' pure models ([CarNow], [CarWay], [CarLive], [CarBriefRules], [Endpointer], [CarSpeaker]). */
class CarModelsTest {
    private val utc = ZoneId.of("UTC")

    private fun nowItem(
        id: String,
        kind: String,
        title: String,
        why: String = "",
        primary: NowAction? = null,
        secondary: List<NowAction> = emptyList(),
        blocks: List<NowBlock> = emptyList(),
    ) = NowItem(
        id = id,
        kind = kind,
        source = "Test",
        title = title,
        why = why,
        primary = primary,
        secondary = secondary,
        schedulable = false,
        ref = null,
        notification = null,
        blocks = blocks,
    )

    private fun nowPayload(items: List<NowItem> = emptyList()) = NowPayload(
        now = null,
        lede = null,
        items = items,
        quiet = emptyList(),
        quietTotal = 0,
        notifications = NowNotificationCounts(),
        daySlots = emptyList(),
        calendarOk = true,
    )

    @Test
    fun carNowPutsApprovalsFirstAndFiltersClientActions() {
        val approval = nowItem(
            id = "a1",
            kind = "approval",
            title = "Send message",
            why = "Needs OK",
            primary = NowAction("approve", "Approve", JsonObject(emptyMap()), client = false),
            secondary = listOf(
                NowAction("deny", "Deny", JsonObject(emptyMap()), client = false),
                NowAction("open", "Open", JsonObject(emptyMap()), client = true),
            ),
            blocks = listOf(NowBlock.Facts("Details", listOf("To: Noa", "Text: on my way"))),
        )
        val longApproval = nowItem(
            id = "a2",
            kind = "approval",
            title = "Send long email",
            primary = NowAction("approve", "Approve", JsonObject(emptyMap()), client = false),
            secondary = listOf(NowAction("deny", "Deny", JsonObject(emptyMap()), client = false)),
            blocks = listOf(NowBlock.Text("Body", "x".repeat(CarLive.MAX_COMMAND + 10))),
        )
        assertEquals(listOf("deny"), CarNow.row(longApproval).actions.map { it.action })
        val textApproval = nowItem(
            id = "a3",
            kind = "approval",
            title = "Send WhatsApp",
            primary = NowAction("approve", "Approve", JsonObject(emptyMap()), client = false),
            secondary = listOf(NowAction("deny", "Deny", JsonObject(emptyMap()), client = false)),
            blocks = listOf(NowBlock.Facts("To", listOf("To: Gal")), NowBlock.Text("Message", "See you at 8")),
        )
        assertTrue(CarNow.row(textApproval).fullDetail.contains("See you at 8"))
        val suggestion = nowItem(
            id = "s1",
            kind = "suggestion",
            title = "Call back Maya",
            why = "Missed call",
            primary = NowAction("accept", "Add reminder", JsonObject(emptyMap()), client = false),
            secondary = listOf(
                NowAction("schedule", "Schedule", JsonObject(emptyMap()), client = false),
                NowAction("dismiss", "Dismiss", JsonObject(emptyMap()), client = false),
            ),
        )
        val payload = nowPayload(listOf(suggestion, approval))
        assertEquals(2, CarNow.count(payload))

        val rows = CarNow.rows(payload)
        assertEquals(listOf("a1", "s1"), rows.map { it.id })
        assertEquals("To: Noa · Text: on my way", rows[0].detail)
        assertEquals(listOf("approve", "deny"), rows[0].actions.map { it.action })
        assertEquals(listOf("accept", "dismiss"), rows[1].actions.map { it.action })

        // A connected app's held call comes first, in the card's words, answered on its own route; expired, it goes.
        val held = io.github.ronganam.dana.data.connector.HeldCall(
            id = "h1", source = "Claude · just now", app = "Claude", answer = "/api/connector/held/h1",
            expiresAt = "2026-12-05T10:10:00Z",
            card = io.github.ronganam.dana.data.models.ApprovalWords(
                title = "Claude asks to send a note to Maya", question = "Let Claude send a note to Maya?", body = "hello",
                yes = "Send", no = "Don't send", asker = "Claude", action = "Send a note to Maya"
            )
        )
        val before = Instant.parse("2026-12-05T10:00:00Z").toEpochMilli()
        val withHeld = payload.copy(held = listOf(held))
        assertEquals(3, CarNow.count(withHeld, before))
        val first = CarNow.rows(withHeld, nowMs = before).first()
        assertEquals("held:h1", first.id)
        assertEquals("Let Claude send a note to Maya?", first.title)
        assertEquals("hello", first.fullDetail)
        // A connected app's request: only its no in the car; its yes on its card in the app.
        assertEquals(listOf("Don't send"), first.actions.map { it.label })
        assertTrue(first.cardOnly)
        assertEquals(2, CarNow.count(withHeld, Instant.parse("2026-12-05T10:10:00Z").toEpochMilli()))
    }

    @Test
    fun theDayInTheCarIsWhatCanBeAnsweredThenWhatIsAhead() {
        val fixture = javaClass.classLoader!!.getResource("day_web.json")!!.readText().trimEnd().dropLast(1)
        val p = io.github.ronganam.dana.data.network.NowApi.parse(fixture + """,
            "items":[{"id":"notif:n-gal","kind":"notification","title":"Are you coming?","primary":{"action":"reply","label":"Reply","client":true}},
                     {"id":"task:t-fired","kind":"reminder","title":"Send the form","primary":{"action":"done","label":"Done"}},
                     {"id":"notif:n-ha","kind":"notification","title":"Update ready","primary":{"action":"dismiss","label":"Clear"}}]}""")
        // A message that takes a keyboard and what can wait stay on the phone.
        assertEquals(1, CarNow.count(p))
        val rows = CarNow.rows(p, max = 4)
        assertEquals(listOf("Send the form", "1:1 with Noa", "Call the garage", "Take the parcel from the desk"), rows.map { it.title })
        assertEquals(listOf("17:30", "18:00", "When you leave Work · about 18:30"), rows.drop(1).map { it.detail })
        assertTrue(rows.drop(1).all { it.actions.isEmpty() })
    }

    @Test
    fun carWayOrdersEventRemindersAndWaitingLoops() {
        val now = Instant.parse("2026-12-05T10:00:00Z").toEpochMilli()
        val events = listOf(
            CalendarEvent("e1", "Dentist", "2026-12-05T11:30:00Z", "2026-12-05T12:00:00Z", false, "12 Main St"),
            CalendarEvent("e2", "All day", "2026-12-05", "2026-12-06", true, null),
        )
        val tasks = listOf(
            Task(id = "t1", title = "Drop off package", status = "needs_action", triggers = Triggers(car = "enter")),
            Task(id = "t2", title = "Buy milk", status = "needs_action", triggers = Triggers(location = LocationTrigger("Supermarket", "arrive"))),
            Task(id = "t3", title = "Done one", status = "completed", triggers = Triggers(car = "enter")),
        )
        val loops = listOf(
            OpenLoop("l1", waitingOnMe = true, who = "Noa", title = "Call back about dinner", deadline = "2026-12-05", count = 1, nudged = false),
            OpenLoop("l2", waitingOnMe = false, who = "Gal", title = "Waiting on Gal", deadline = "", count = 1, nudged = true),
        )

        val items = CarWay.items(tasks, events, loops, now, utc)
        assertEquals(listOf(WayKind.EVENT, WayKind.CAR, WayKind.PLACE, WayKind.LOOP), items.map { it.kind })
        assertEquals("12 Main St", items[0].navigateTo)
        assertEquals("Drop off package", items[1].title)
        assertEquals("Supermarket", items[2].detail)
        assertEquals("Noa", items[3].title)
    }

    @Test
    fun carLiveHandlesCountdownsAndPermissionSafety() {
        val now = Instant.parse("2026-12-05T10:00:00Z").toEpochMilli()
        val train = LiveActivity(
            id = "rail:1",
            title = "Departs 10:07",
            text = "Platform 3",
            icon = "train-front",
            countdown = LiveCountdown("2026-12-05T10:07:00Z", "Departs"),
        )
        val shortPerm = LiveActivity(
            id = "phone:agent1",
            title = "Needs you · dana",
            text = "Bash: bin/test followup",
            icon = "terminal",
            actions = listOf(
                LiveAction("allow.abc", "Allow", "server"),
                LiveAction("deny.abc", "Deny", "server"),
            ),
        )
        val longPerm = shortPerm.copy(
            id = "phone:agent2",
            text = "Bash: " + "a".repeat(CarLive.MAX_COMMAND + 10),
        )
        val cutPerm = shortPerm.copy(
            id = "phone:agent3",
            text = "Bash: echo hello (cut: allow it at the computer)",
        )
        val ended = train.copy(id = "rail:old", ended = true)

        val rows = CarLive.rows(listOf(train, shortPerm, longPerm, cutPerm, ended), now)
        assertEquals(4, rows.size)
        assertEquals(7L, rows[0].endsInMinutes)

        val pShort = rows[1].permission!!
        assertTrue(pShort.checkable)
        assertEquals("Bash: bin/test followup", pShort.command)
        assertEquals("allow.abc", pShort.allow)
        assertEquals("deny.abc", pShort.deny)

        val pLong = rows[2].permission!!
        assertFalse(pLong.checkable)
        assertNull(pLong.allow)
        assertEquals("deny.abc", pLong.deny)

        val pCut = rows[3].permission!!
        assertFalse(pCut.checkable)
        assertNull(pCut.allow)
        assertEquals("deny.abc", pCut.deny)
    }

    @Test
    fun carBriefRulesRespectHourlyGateAndTwoHourWindow() {
        val now = Instant.parse("2026-12-05T10:00:00Z").toEpochMilli()
        assertTrue(CarBriefRules.due(0L, now))
        assertFalse(CarBriefRules.due(now - 30 * 60_000L, now))
        assertTrue(CarBriefRules.due(now - 60 * 60_000L, now))

        val empty = CarBriefRules.facts(
            now = nowPayload(),
            tasks = emptyList(),
            events = listOf(CalendarEvent("e1", "Far", "2026-12-05T15:00:00Z", null, false, null)),
            loops = listOf(OpenLoop("l1", true, "Noa", "Not due", "2026-12-10", 1, nudged = false)),
            nowMs = now,
            zone = utc,
        )
        assertTrue(empty.isEmpty)

        val full = CarBriefRules.facts(
            now = nowPayload(listOf(nowItem("a1", "approval", "Send?"))),
            tasks = listOf(Task(id = "t1", title = "Fuel up", status = "needs_action", triggers = Triggers(car = "enter"))),
            events = listOf(CalendarEvent("e1", "Sync", "2026-12-05T11:00:00Z", null, false, null)),
            loops = listOf(OpenLoop("l1", true, "Noa", "Call back", "2026-12-05", 1, nudged = false)),
            nowMs = now,
            zone = utc,
        )
        assertFalse(full.isEmpty)
        assertEquals(1, full.approvals)
        assertEquals(listOf("Fuel up"), full.carReminders)
        assertNotNull(full.event)
        assertEquals("Sync", full.event!!.first)
        assertEquals(listOf("Noa"), full.waiting)
    }

    @Test
    fun endpointerDetectsSpeechThenSilenceAndNoSpeechTimeout() {
        fun pcmChunk(amplitude: Short, ms: Int): ByteArray {
            val samples = 16_000 * ms / 1000
            val buf = ByteBuffer.allocate(samples * 2).order(ByteOrder.LITTLE_ENDIAN)
            repeat(samples) { buf.putShort(amplitude) }
            return buf.array()
        }

        val ep1 = Endpointer(sampleRate = 16_000, speechRms = 500.0, speechMs = 100, silenceMs = 300, waitMs = 500, maxMs = 2000)
        assertEquals(Endpointer.State.WAITING, ep1.feed(pcmChunk(0, 50)))
        assertEquals(Endpointer.State.SPEAKING, ep1.feed(pcmChunk(2000, 150)))
        assertTrue(ep1.heardSpeech)
        assertEquals(Endpointer.State.DONE, ep1.feed(pcmChunk(0, 350)))

        val ep2 = Endpointer(sampleRate = 16_000, speechRms = 500.0, speechMs = 100, silenceMs = 300, waitMs = 400, maxMs = 2000)
        assertEquals(Endpointer.State.NO_SPEECH, ep2.feed(pcmChunk(0, 450)))
        assertFalse(ep2.heardSpeech)
    }

    @Test
    fun speakerStripsMarkdownAndCollectorCapturesRunOutcomes() {
        assertEquals("Check the pharmacy at 20:00.", CarSpeaker.spoken("Check [the pharmacy](https://example.com) **at 20:00**. https://foo.bar"))
        assertEquals("Hello world…", short("Hello world this is a much longer sentence", max = 15))

        val col = RunCollector()
        col.onEvent(RunEvent(type = "transcription", text = "open garage"), null)
        col.onEvent(RunEvent(type = "final", content = "**Garage** opening."), null)
        assertTrue(col.hasOutcome)
        assertEquals("open garage", col.heard)
    }

    @Test
    fun approvalsUseTheCardsWordsAndOfferOnlyNoWhenCut() {
        val card = io.github.ronganam.dana.data.models.ApprovalWords(
            title = "Send a WhatsApp to Gal", question = "Go ahead?", body = "On my way, 10 minutes",
            facts = listOf(listOf("To", "Gal")), yes = "Send", no = "Don't send",
        )
        val a = CarApprovals.from("send_whatsapp", "{}", card)
        assertEquals("Send a WhatsApp to Gal?", a.title)
        assertEquals("On my way, 10 minutes\nTo: Gal", a.message)
        assertEquals("Send" to "Don't send", a.yes to a.no)
        assertTrue(a.checkable)
        assertEquals("Send a WhatsApp to Gal? On my way, 10 minutes\nTo: Gal", a.spoken)

        // Words too long to read whole while driving (or cut by the server): no only.
        assertFalse(CarApprovals.from("send_whatsapp", "{}", card.copy(body = "x".repeat(300))).checkable)
        assertFalse(CarApprovals.from("send_whatsapp", "{}", card.copy(body = "See you at…")).checkable)

        // A connected app asks (the card's asker, also on a chat session's pending approval): no only, however short.
        val byApp = CarApprovals.from("send_whatsapp", "{}", card.copy(question = "Let Helper send a WhatsApp to Gal?", asker = "Helper"))
        assertTrue(byApp.byApp)
        assertFalse(byApp.checkable)
        assertFalse(a.byApp)

        // An older server without a card: words from the tool's name and arguments.
        val old = CarApprovals.from("delete_reminder", "{}", null)
        assertEquals("Delete" to "Keep it", old.yes to old.no)

        // Through the collector: the approval state carries the same words.
        val col = RunCollector()
        col.onEvent(RunEvent(type = "approval_required", id = "call_1", name = "send_whatsapp", card = card), null)
        val state = col.pendingApproval()
        assertTrue(state is CarAskState.Approval)
        assertEquals("Send", (state as CarAskState.Approval).words.yes)
        assertEquals("call_1", state.callId)
    }

    @Test
    fun failedStepsSayCouldntWithTheButtonsVerb() {
        assertEquals("send", CarWords.failedVerb("Send"))
        assertEquals("turn on", CarWords.failedVerb("Turn on"))
        assertEquals("answer", CarWords.failedVerb("Don't send"))
        assertEquals("answer", CarWords.failedVerb("Keep it"))
        assertEquals("answer", CarWords.failedVerb("Deny"))
        assertEquals("answer", CarWords.failedVerb(""))
    }

    @Test
    fun homeControlsArePinnedTilesWithToggleOnlyWhenTheyCanSwitch() {
        fun tile(id: String, name: String, state: String, on: Boolean?, toggle: Boolean) =
            io.github.ronganam.dana.data.models.HomeTile(id, name, id.substringBefore('.'), state, on, toggle)
        val home = io.github.ronganam.dana.data.models.HomeControls(
            listOf(
                tile("light.kitchen", "Kitchen", "on", true, true),
                tile("climate.ac", "AC", "cool", null, false),
                tile("cover.garage", "Garage", "closed", false, true),
            ),
            custom = true, reachable = true,
        )
        val rows = CarHome.controls(home, max = 2)
        assertEquals(listOf("Kitchen", "AC"), rows.map { it.name })
        assertTrue(rows[0].toggle && rows[0].on)
        assertFalse(rows[1].toggle)
        // Home Assistant not answering: the last states show, nothing toggles.
        assertTrue(CarHome.controls(home.copy(reachable = false)).none { it.toggle })
        assertTrue(CarHome.controls(null).isEmpty())
    }
}
