package io.github.ronganam.dana.notifications

import io.github.ronganam.dana.data.network.NotificationsApi
import io.github.ronganam.dana.ui.viewmodels.OverviewMath
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

/** Unit + wire tests for Inbox transcripts, conversation offers, alert choices and Your choices. */
class NotificationChoicesContractTest {

    @Test
    fun parsesOverviewOffersQuietConversationsAndAlertChoices() {
        val overview = NotificationsApi.parseOverview(
            """
            {
              "counts": {"total": 3, "noise": 1, "needs_you": 1, "snoozed": 0},
              "apps": [{"package": "com.whatsapp", "app": "WhatsApp", "rule": "normal", "count": 2, "needs_you": 1, "noise": 0, "summary": ["Dor asked about dinner"]}],
              "quiet_apps": [{"package": "com.promo", "app": "Promo", "rule": "quiet", "count": 1, "needs_you": 0, "noise": 1}],
              "quiet_conversations": [{"package": "com.whatsapp", "app": "WhatsApp", "sender": "Building", "since": "2026-12-01T08:00:00Z"}],
              "rule_suggestions": [{"package": "com.shop", "app": "Shop", "action": "quiet", "cleared": 15, "opened": 0, "reason": "You cleared 15 Shop notifications."}],
              "conversation_suggestions": [{"package": "com.whatsapp", "app": "WhatsApp", "sender": "Neighbors", "is_group": true, "action": "quiet", "count": 54, "opened": 0, "reason": "the Neighbors group on WhatsApp: 54 notifications this month, never opened from the notification."}],
              "alert_choices": [{"package": "com.shop", "app": "Shop", "category": "promotion", "state": "stopped", "ignored": 5, "message": "Dana stopped alerting for Shop (promotion): you didn't open the last 5"}],
              "summaries_refreshing": false
            }
            """.trimIndent()
        )
        assertEquals(1, overview.quietConversations.size)
        assertEquals("Building", overview.quietConversations.single().sender)
        assertEquals(1, overview.conversationSuggestions.size)
        val convOffer = overview.conversationSuggestions.single()
        assertEquals("Neighbors", convOffer.sender)
        assertTrue(convOffer.isGroup)
        assertEquals(54, convOffer.cleared)

        assertEquals(2, OverviewMath.offers(overview).size)
        assertEquals(5, OverviewMath.choiceCount(overview))
        val after = OverviewMath.withoutOffer(overview, convOffer)
        assertEquals(1, OverviewMath.offers(after).size)
    }

    @Test
    fun parsesChoicesAndVoiceTranscript() {
        val choices = NotificationsApi.parseChoices(
            """
            {
              "quiet": [{"package": "com.whatsapp", "app": "WhatsApp", "sender": "Building", "since": "2026-12-01T08:00:00Z"}],
              "alerts": [{"package": "com.shop", "app": "Shop", "category": "promotion", "state": "stopped", "ignored": 5, "message": "Dana stopped alerting for Shop (promotion)"}],
              "offers": [{"package": "com.whatsapp", "app": "WhatsApp", "sender": "Neighbors", "is_group": true, "count": 44, "opened": 0, "reason": "Busy group"}]
            }
            """.trimIndent()
        )
        assertEquals(1, choices.quiet.size)
        assertEquals(1, choices.alerts.size)
        assertEquals("stopped", choices.alerts.single().state)
        assertEquals(1, choices.offers.size)
        assertEquals("Neighbors", choices.offers.single().sender)

        val notif = NotificationsApi.parseNotification(
            """
            {
              "id": "n-1",
              "package": "com.whatsapp",
              "app_name": "WhatsApp",
              "sender": "Maya",
              "text": "Voice message (0:18)",
              "transcript": "Running ten minutes late, see you soon."
            }
            """.trimIndent()
        )
        assertEquals("Running ten minutes late, see you soon.", notif.transcript)
    }
}
