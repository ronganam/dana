package io.github.ronganam.dana.connector

import io.github.ronganam.dana.data.chat.ApprovalKind
import io.github.ronganam.dana.data.connector.HeldApi
import io.github.ronganam.dana.data.connector.HeldCalls
import io.github.ronganam.dana.data.connector.HeldOutcome
import io.github.ronganam.dana.data.network.ApiJson
import io.github.ronganam.dana.data.network.ApiService
import io.github.ronganam.dana.data.network.FollowupApi
import io.github.ronganam.dana.data.network.NowApi
import io.github.ronganam.dana.data.wear.WatchLiveBridge
import kotlinx.coroutines.runBlocking
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
import okhttp3.mockwebserver.MockResponse
import okhttp3.mockwebserver.MockWebServer
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test
import java.time.OffsetDateTime
import java.util.concurrent.TimeUnit

/**
 * A connected app's held calls against the server's own captures: Now's `held`
 * (`now_web.json`), the follow-up push asking and telling how it ended (`reply_push_web.json`
 * `held`, `held_outcome`) and the answer route (`connector_web.json` `answered`, `decided`).
 */
class HeldContractTest {
    private fun fixture(name: String): JsonObject = ApiJson.parseToJsonElement(javaClass.classLoader!!.getResource(name)!!.readText()).jsonObject

    /** The server isolates names in its sentences (FSI…PDI); the words are what is compared. */
    private fun bare(s: String) = s.replace("\u2068", "").replace("\u2069", "")

    @Test fun nowHeldItemsDecode() {
        val now = NowApi.parse(fixture("now_web.json").toString())
        val call = now.held.single()
        assertEquals("held-1", call.id)
        assertEquals("Claude", call.app)
        assertEquals("Claude · just now", call.source)
        assertEquals("/api/connector/held/held-1", call.answer)
        assertEquals("2026-12-17T09:40:00+02:00", call.expiresAt)
        assertEquals("Claude", call.card.asker)
        assertEquals("Delete the reminder ‘Renew the parking permit’", bare(call.card.action))
        // Held calls are not Now's ordinary items (those are answered through /api/now/act).
        assertTrue(now.items.none { it.id.startsWith("held:") })

        // The chat's approval card: the question naming the app and the target, the card's own buttons.
        val view = call.view
        assertEquals("Let Claude delete the reminder ‘Renew the parking permit’?", bare(view.title))
        assertEquals(ApprovalKind.Delete, view.kind)
        assertEquals("Delete", view.yes)
        assertEquals("Keep it", view.no)
        assertEquals("Nothing is deleted until you say so.", view.note)
    }

    @Test fun anExpiredHeldCallIsNotOffered() {
        val call = NowApi.parse(fixture("now_web.json").toString()).held.single()
        val expires = OffsetDateTime.parse("2026-12-17T09:40:00+02:00").toInstant().toEpochMilli()
        assertEquals(listOf(call), HeldCalls.waiting(listOf(call), expires - 1))
        assertTrue(HeldCalls.waiting(listOf(call), expires).isEmpty())
        assertEquals(expires, HeldCalls.nextExpiry(listOf(call), expires - 1_000))
        assertNull(HeldCalls.nextExpiry(listOf(call), expires))
    }

    @Test fun thePushAsksAndTellsHowItEnded() {
        val root = fixture("reply_push_web.json")
        val ask = FollowupApi.parseReply(root.getValue("held"))!!
        assertTrue(ask.isHeld)
        assertTrue(ask.isApproval)
        assertEquals("held_1", ask.heldId)
        assertEquals("held_1", ask.callId)
        assertEquals("held-held_1", ask.sessionId)
        assertTrue(HeldCalls.isSession(ask.sessionId))
        // A connected app's request is approved only on its card: its push offers Deny only.
        assertEquals(listOf("deny"), ask.actions)
        assertFalse(ask.approveOffered)
        assertTrue(ask.card!!.byApp)
        assertEquals("tok_example", ask.actionToken)
        assertEquals("/", ask.open)
        // No thread message: the held id and the kind tell a redelivered push apart.
        assertEquals("held_held_1_approval", ask.messageId)
        assertNotNull(ask.card)
        val card = ask.card!!
        assertEquals("Claude", card.asker)
        assertEquals("Send", card.yes)
        assertEquals("Don't send", card.no)
        assertEquals("Let Claude send a note to Maya?", bare(io.github.ronganam.dana.data.chat.approvalView("", "", card, "").title))

        val ended = FollowupApi.parseReply(root.getValue("held_outcome"))!!
        assertTrue(ended.isHeld)
        assertFalse(ended.isApproval)
        assertEquals("answer", ended.kind)
        assertEquals("denied", ended.status)
        assertEquals("held-held_1", ended.sessionId)
        assertEquals("held_held_1_answer", ended.messageId)
        assertEquals("/", ended.open)
        // The phone's outcome line says it as the server does.
        assertEquals(bare(ended.text), HeldCalls.outcome(card, "denied"))
    }

    @Test fun theAnswerRouteSaysHowItEnded() {
        val root = fixture("connector_web.json")
        assertEquals(HeldOutcome("approved", "Sent to Gal.", already = false), HeldApi.parseAnswer(root.getValue("answered").jsonObject, already = false))
        assertEquals("decided", root.getValue("decided").jsonObject.getValue("error").jsonPrimitive.content)
        val decided = HeldApi.parseAnswer(root.getValue("decided").jsonObject, already = true)!!
        assertTrue(decided.already)
        assertEquals("approved", decided.status)
        assertEquals("It was already answered.", HeldCalls.outcomeNote(decided))
        assertEquals("Sent to Gal.", HeldCalls.outcomeNote(HeldOutcome("approved", "Sent to Gal.\nmore")))
        assertEquals("It expired before you answered.", HeldCalls.outcomeNote(HeldOutcome("expired", already = true)))
        assertEquals("No task matches 't3'. Use list_tasks to find it.", HeldCalls.outcomeNote(HeldOutcome("failed", "Error: no task matches 't3'. Use list_tasks to find it.")))
    }

    @Test fun answeringPostsTheActionToTheItemsRoute() = runBlocking {
        val answered = fixture("connector_web.json").getValue("answered").toString()
        val decided = fixture("connector_web.json").getValue("decided").toString()
        MockWebServer().use { server ->
            server.enqueue(MockResponse().setResponseCode(200).setBody(answered))
            server.enqueue(MockResponse().setResponseCode(409).setBody(decided))
            server.start()
            val api = ApiService(server.url("").toString().trimEnd('/'), "tok")

            val first = api.held.answer("/api/connector/held/held-1", approve = true)
            val req = server.takeRequest(5, TimeUnit.SECONDS)!!
            assertEquals("POST", req.method)
            assertEquals("/api/connector/held/held-1", req.path)
            assertEquals("approve", ApiJson.parseToJsonElement(req.body.readUtf8()).jsonObject.getValue("action").jsonPrimitive.content)
            assertEquals("approved", first.status)
            assertFalse(first.already)

            val again = api.held.answer(HeldCalls.answerPath("held-1"), approve = false)
            assertEquals("deny", ApiJson.parseToJsonElement(server.takeRequest(5, TimeUnit.SECONDS)!!.body.readUtf8()).jsonObject.getValue("action").jsonPrimitive.content)
            assertTrue("409 is an outcome, not an error", again.already)
        }
    }

    @Test fun theWatchGetsHeldCallsFirst() {
        val now = NowApi.parse(fixture("now_web.json").toString())
        val before = OffsetDateTime.parse("2026-12-17T09:30:00+02:00").toInstant().toEpochMilli()
        val w = WatchLiveBridge.approvalsOf(now, before).single()
        assertEquals("held:held-1", w.id)
        assertEquals("held-1", w.callId)
        // "Open on phone" opens dana://thread/held-held-1, which the phone takes to Now.
        assertEquals("held-held-1", w.sessionId)
        assertEquals("Let Claude delete the reminder ‘Renew the parking permit’?", bare(w.title))
        assertEquals("Delete", w.yes)
        assertEquals("Keep it", w.no)
        // A connected app's request: only its no on the watch (cut, for a watch from before `asker`), its yes on the phone.
        assertTrue(w.cut)
        assertEquals("Claude", w.asker)
        // Expired: not offered.
        assertTrue(WatchLiveBridge.approvalsOf(now, before + 3_600_000).isEmpty())
    }
}
