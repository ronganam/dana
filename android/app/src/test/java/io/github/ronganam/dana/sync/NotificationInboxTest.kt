package io.github.ronganam.dana.sync

import io.github.ronganam.dana.data.network.ApiJson
import io.github.ronganam.dana.data.network.CapturedMessage
import io.github.ronganam.dana.data.network.CapturedNotification
import io.github.ronganam.dana.data.network.NotificationsApi
import io.github.ronganam.dana.data.network.PhoneNotificationWire
import io.github.ronganam.dana.data.notifications.NotificationExtractor
import io.github.ronganam.dana.data.notifications.Redactor
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class NotificationInboxTest {

    @Test
    fun oneTimeCodesAreHidden() {
        assertEquals("Your verification code is [code]", Redactor.redact("Your verification code is 482913"))
        assertEquals("קוד האימות שלך: [code]", Redactor.redact("קוד האימות שלך: 123456"))
        assertEquals("Code [code] expires soon", Redactor.redact("Code 12-34-56 expires soon"))
    }

    /** The names the server reads (server/addons/phone/notifications/messages.py). */
    @Test
    fun chatMessagesGoWithTheirTimes() {
        val sent = ApiJson.encodeToString(CapturedNotification.serializer(), CapturedNotification(
            key = "k", packageName = "com.example.chat", appName = "Chat", title = "Noa", text = "ok", chatKey = "ndid_42",
            messages = listOf(CapturedMessage(at = 1794300000000L, text = "ok", sender = "Noa"))))
        assertTrue(sent, sent.contains(""""chat_key":"ndid_42""""))
        assertTrue(sent, Regex(""""messages":\[\{"at":1794300000000,"text":"ok","sender":"Noa"""").containsMatchIn(sent))
    }

    @Test
    fun ordinaryNumbersStay() {
        assertEquals("Meet at 1930 near gate 4", Redactor.redact("Meet at 1930 near gate 4"))
        assertEquals("Your PIN is 12", Redactor.redact("Your PIN is 12"))
    }

    @Test
    fun removalReasonsMapToServerNames() {
        assertEquals("click", NotificationExtractor.reasonName(1))
        assertEquals("cancel", NotificationExtractor.reasonName(2))
        assertEquals("dana", NotificationExtractor.reasonName(10))
        assertEquals("app", NotificationExtractor.reasonName(8))
        assertEquals("cancel", NotificationExtractor.reasonName(24))
        assertEquals("other", NotificationExtractor.reasonName(999))
    }

    @Test
    fun offsetTimestampsAreShownInLocalTime() {
        val utc = java.time.Instant.parse("2026-11-09T23:50:39Z")
        val local = utc.atZone(java.time.ZoneId.systemDefault()).toLocalDateTime()
        assertEquals(local, io.github.ronganam.dana.ui.components.parseLocalDateTime("2026-11-09T23:50:39+00:00"))
        // Naive call timestamps are already local.
        assertEquals(
            java.time.LocalDateTime.parse("2026-11-08T11:41:29"),
            io.github.ronganam.dana.ui.components.parseLocalDateTime("2026-11-08T11:41:29.123")
        )
    }

    @Test
    fun snoozeOptionsFollowTheClock() {
        val zone = java.time.ZoneId.of("Asia/Jerusalem")
        val afternoon = java.time.ZonedDateTime.of(2026, 11, 10, 14, 0, 0, 0, zone)
        val labels = io.github.ronganam.dana.data.notifications.Snoozer.options(afternoon).map { it.label }
        assertEquals(listOf("15 min", "1 hour", "3 hours", "This evening", "Tomorrow 08:00"), labels)
        val evening = io.github.ronganam.dana.data.notifications.Snoozer.options(afternoon).first { it.label == "This evening" }
        assertEquals(afternoon.withHour(20).toInstant().toEpochMilli(), evening.untilMillis)
        // After 19:00 "This evening" is gone.
        val late = afternoon.withHour(19).withMinute(30)
        assertFalse(io.github.ronganam.dana.data.notifications.Snoozer.options(late).any { it.label == "This evening" })
        val tomorrow = io.github.ronganam.dana.data.notifications.Snoozer.options(late).last()
        assertEquals("until tomorrow 08:00", io.github.ronganam.dana.data.notifications.Snoozer.untilLabel(tomorrow.untilMillis, late))
        assertEquals("until 14:15", io.github.ronganam.dana.data.notifications.Snoozer.untilLabel(
            afternoon.plusMinutes(15).toInstant().toEpochMilli(), afternoon))
    }

    @Test
    fun snoozeKeysParse() {
        val keys = NotificationsApi.snoozeKeys(ApiJson.parseToJsonElement(
            """[{"key":"0|com.whatsapp|1","until_ms":1794300000000},{"key":"bad","until_ms":0},{"until_ms":5}]"""))
        assertEquals(mapOf("0|com.whatsapp|1" to 1794300000000L), keys)
        val n = notification(("""{"id":"x","package":"p","snoozed_until":"2026-11-10T20:00:00+02:00"}"""))
        assertEquals("2026-11-10T20:00:00+02:00", n.snoozedUntil)
    }
}

private fun notification(text: String) = ApiJson.decodeFromString(PhoneNotificationWire.serializer(), text).toModel()
