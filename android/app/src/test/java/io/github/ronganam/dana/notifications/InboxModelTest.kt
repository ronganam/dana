package io.github.ronganam.dana.notifications

import io.github.ronganam.dana.data.models.CallSuggestion
import io.github.ronganam.dana.data.models.PhoneNotification
import io.github.ronganam.dana.data.models.SuggestionSource
import io.github.ronganam.dana.data.network.ApiJson
import io.github.ronganam.dana.data.network.NotificationAroundWire
import io.github.ronganam.dana.ui.screens.notifications.InboxModel
import io.github.ronganam.dana.ui.theme.Hue
import kotlinx.serialization.json.JsonObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test
import java.time.ZoneId
import java.time.ZonedDateTime

/**
 * Messages' pure part is the web's (`server/addons/phone/web/inbox-core.js`):
 * these cases mirror `server/addons/phone/tests/test_web_inbox.mjs`.
 */
class InboxModelTest {
    private fun n(
        id: String = "x", bucket: String = "normal", sender: String? = null, conversation: String? = null, isGroup: Boolean = false,
        title: String? = null, text: String? = null, app: String = "App", pkg: String = "org.example.app"
    ) = PhoneNotification(
        id = id, key = null, packageName = pkg, appName = app, title = title, text = text, sender = sender, conversation = conversation,
        isGroup = isGroup, postedAt = null, status = "active", removedReason = null, triageStatus = "done", category = null,
        categoryEmoji = "", priority = "normal", bucket = bucket, escalated = false, suggestions = emptyList()
    )

    private fun sugg(kind: String, payload: String, source: SuggestionSource? = null, sourceType: String = "call") =
        CallSuggestion(
            id = "s1", callId = "c1", kind = kind, status = "pending", payload = ApiJson.parseToJsonElement(payload) as JsonObject,
            source = source, sourceType = sourceType
        )

    /** `GET /api/notifications/{id}` as the server writes it (`server/tests/fixtures/notification_web.json`). */
    @Test
    fun whatThePageShowsAround() {
        val page = (ApiJson.parseToJsonElement(javaClass.classLoader!!.getResource("notification_web.json")!!.readText()) as JsonObject).getValue("notification")
        val around = ApiJson.decodeFromJsonElement(NotificationAroundWire.serializer(), page).toModel()
        assertEquals("Maya is waiting for an answer", around.why)
        assertEquals("auto", around.suggest)
        assertEquals(listOf("Yes", "No"), around.draft!!.options.map { it.label })
        assertEquals("n1", around.draft!!.notificationId)
        val shown = n(bucket = "needs_you", sender = "Maya", text = "Are you coming tonight?")
        assertEquals(listOf("I have two tickets"), InboxModel.earlier(shown, around.chat).map { it.text })
        assertEquals("Needs you · Maya is waiting for an answer", InboxModel.statusLine(shown, 0L, around.why))
    }

    @Test
    fun views() {
        assertEquals("inbox", InboxModel.View.entries.first().id)
        assertEquals(InboxModel.View.INBOX, InboxModel.viewOf("needs"))
        assertEquals(InboxModel.View.INBOX, InboxModel.viewOf("all"))
        assertEquals(InboxModel.View.INBOX, InboxModel.viewOf("bogus"))
        assertEquals(InboxModel.View.INBOX, InboxModel.viewOf(null))
        assertEquals(InboxModel.View.SNOOZED, InboxModel.viewOf("snoozed"))
        assertEquals(listOf("Messages", "To clear", "Snoozed", "Dismissed", "Your choices"), InboxModel.View.entries.map { it.label })
    }

    @Test
    fun sections() {
        val items = listOf(
            n("a", "needs_you", sender = "Gal"), n("b"), n("c", "dismiss"), n("d", "needs_you", conversation = "ועד הבית"),
            n("n", "needs_you", title = "New sign-in"), n("e", sender = "Maya")
        )
        val out = InboxModel.sections(items, listOf(sugg("task", """{"title":"Call the plumber"}""")))
        assertEquals(listOf("Waiting for you", "Worth knowing", "Everything else"), out.sections.map { it.title })
        assertEquals(listOf("a", "d"), out.sections[0].items.map { it.id })
        // After a day a message no longer waits: it is worth knowing.
        val now = java.time.Instant.parse("2026-12-15T12:00:00Z").toEpochMilli()
        val aged = listOf(
            n("new", "needs_you", sender = "Gal").copy(postedAt = "2026-12-15T09:00:00+02:00"),
            n("old", "needs_you", sender = "Maya").copy(postedAt = "2026-12-14T11:00:00+02:00")
        )
        assertEquals(listOf("needs" to listOf("new"), "know" to listOf("old")), InboxModel.sections(aged, null, now).sections.map { s -> s.key to s.items.map { it.id } })
        assertEquals(1, InboxModel.waiting(aged, now))
        // An app's notice and what Dana suggests are worth knowing: nobody waits.
        assertEquals(listOf("n"), out.sections[1].items.map { it.id })
        assertEquals(1, out.sections[1].suggestions.size)
        assertEquals(listOf("b", "e"), out.sections[2].items.map { it.id })
        assertEquals(1, out.clear)
        assertEquals(listOf("rest"), InboxModel.sections(listOf(n("x")), emptyList()).sections.map { it.key })
        assertTrue(InboxModel.sections(emptyList(), emptyList()).sections.isEmpty())
        assertEquals(0, InboxModel.sections(null, null).clear)
        assertEquals(listOf("a", "d", "n", "b", "e"), InboxModel.order(out.sections).map { it.id })
    }

    @Test
    fun rowText() {
        assertEquals(InboxModel.RowText("Riley Brooks", "On my way"), InboxModel.rowText(n(sender = "Riley Brooks", title = "Riley Brooks", text = "On my way")))
        assertEquals(
            InboxModel.RowText("ועד הבית", "מאיה: אסיפה ביום חמישי"),
            InboxModel.rowText(n(sender = "מאיה", conversation = "ועד הבית", isGroup = true, title = "ועד הבית", text = "אסיפה ביום חמישי"))
        )
        assertEquals(InboxModel.RowText("Out for delivery", "Arrives today"), InboxModel.rowText(n(title = "Out for delivery", text = "Arrives today", app = "Parcel")))
        assertEquals(InboxModel.RowText("Northwind", "Your invoice · Due Dec 15"), InboxModel.rowText(n(sender = "Northwind", title = "Your invoice", text = "Due Dec 15")))
        // The wire puts the package in app_name when it has none.
        assertEquals(InboxModel.RowText("app", "app"), InboxModel.rowText(n(app = "org.example.app")))
        assertEquals("a b", InboxModel.rowText(n(title = "T", text = "a\n\n b")).line)
    }

    // 15:00 at +02:00, a Sunday, whatever zone runs the test.
    private val now = ZonedDateTime.of(2026, 12, 6, 13, 0, 0, 0, ZoneId.of("UTC")).toInstant().toEpochMilli()

    @Test
    fun timesOnTheWritersClock() {
        assertEquals("Now", InboxModel.timeLabel("2026-12-06T14:59:40+02:00", now))
        assertEquals("15 min", InboxModel.timeLabel("2026-12-06T14:45:00+02:00", now))
        assertEquals("09:05", InboxModel.timeLabel("2026-12-06T09:05:00+02:00", now))
        assertEquals("Yesterday", InboxModel.timeLabel("2026-12-05T23:30:00+02:00", now))
        assertEquals("Thu", InboxModel.timeLabel("2026-12-03T10:00:00+02:00", now))
        assertEquals("20 Nov", InboxModel.timeLabel("2026-11-20T10:00:00+02:00", now))
        assertEquals("", InboxModel.timeLabel("soon", now))
        assertEquals("", InboxModel.timeLabel(null, now))
        assertEquals("30 min", InboxModel.timeLabel("2026-12-06T12:30:00Z", now))
        assertEquals("Today 20:00", InboxModel.whenLabel("2026-12-06T20:00:00+02:00", now))
        assertEquals("Tomorrow 08:00", InboxModel.whenLabel("2026-12-07T08:00:00+02:00", now))
        assertEquals("Thu 08:00", InboxModel.whenLabel("2026-12-10T08:00:00+02:00", now))
        assertEquals("24 Dec 08:00", InboxModel.whenLabel("2026-12-24T08:00:00+02:00", now))
    }

    @Test
    fun tiles() {
        assertEquals("RB", InboxModel.initials("Riley Brooks"))
        assertEquals("ג", InboxModel.initials("גל"))
        assertEquals("?", InboxModel.initials("  "))
        assertEquals("NL", InboxModel.initials("(Noa) Levi"))
        assertEquals(Hue.TEAL, InboxModel.hue("com.whatsapp"))
        assertEquals(InboxModel.hue("org.x.thing"), InboxModel.hue("org.x.thing"))
        assertEquals(Hue.SKY, InboxModel.hue("com.google.android.calendar"))
    }

    @Test
    fun kicker() {
        assertEquals("2 waiting for you · 1 suggestion · 9 in all", InboxModel.kicker(2, 1, 9))
        assertEquals("4 in all", InboxModel.kicker(0, 0, 4))
        assertEquals("Nothing waiting", InboxModel.kicker(0, 0, 0))
    }

    @Test
    fun suggestionsInWords() {
        val call = SuggestionSource(callId = "c1", title = null, contact = "Dr. Hale", callTimestamp = null, labels = emptyList())
        val st = InboxModel.suggText(sugg("task", """{"title":"Book the dentist","triggers":{"time":"2026-12-07T09:00:00+02:00"}}""", call), now)
        assertEquals(InboxModel.SuggText("Book the dentist", "Reminder · from a call with Dr. Hale · Tomorrow 09:00", "Add reminder"), st)
        assertEquals("Add to calendar", InboxModel.suggText(sugg("event", """{"title":"Dinner"}"""), now).action)
        val fromWa = SuggestionSource(callId = "", title = null, contact = null, callTimestamp = null, labels = emptyList(), sender = "גל", packageName = "com.whatsapp")
        val line = InboxModel.suggText(sugg("task", """{"title":"x","triggers":{"wake":true}}""", fromWa, sourceType = "notification"), now) { "WhatsApp" }.line
        assertEquals("Reminder · from WhatsApp · גל · on waking", line)
        val up = InboxModel.suggText(sugg("task_update", """{"title":"x","task_title":"Cancel the gym"}"""), now)
        assertEquals("Add to the reminder", up.action)
        assertTrue(up.line.startsWith("Already on your list: Cancel the gym"))
        // ⋯ "A new task instead": the accept route gets {as_new: true}.
        assertEquals("""{"as_new":true}""", io.github.ronganam.dana.data.network.SuggestionEdits.AsNew.toJson().toString())
    }

    @Test
    fun snoozePresets() {
        val sat = ZonedDateTime.of(2026, 12, 5, 15, 0, 0, 0, ZoneId.of("UTC"))
        assertEquals(listOf("In 1 hour", "In 3 hours", "This evening", "Tomorrow morning", "Next week"), InboxModel.snoozeChoices(sat).map { it.label })
        val sunNight = ZonedDateTime.of(2026, 12, 6, 19, 45, 0, 0, ZoneId.of("UTC"))
        assertEquals(listOf("In 1 hour", "In 3 hours", "Tomorrow morning"), InboxModel.snoozeChoices(sunNight).map { it.label })
    }

    @Test
    fun rulesInTheWebsWords() {
        assertEquals(listOf("none", "important", "alert", "mute"), InboxModel.RULES.map { it.action })
        assertEquals("Dana decides", InboxModel.ruleOf(null).label)
        assertEquals("Suggest clearing", InboxModel.ruleOf("mute").label)
    }
}
