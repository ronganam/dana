package io.github.ronganam.dana.ideas

import io.github.ronganam.dana.data.models.Idea
import io.github.ronganam.dana.data.models.IdeaStep
import io.github.ronganam.dana.data.models.NowPayload
import io.github.ronganam.dana.data.network.ApiJson
import io.github.ronganam.dana.data.network.ApiService
import io.github.ronganam.dana.data.network.IdeasApi
import io.github.ronganam.dana.data.network.NowApi
import io.github.ronganam.dana.data.wear.WatchLiveBridge
import io.github.ronganam.dana.data.wear.WearMoments
import io.github.ronganam.dana.push.IdeasPush
import io.github.ronganam.dana.push.IdeasShade
import io.github.ronganam.dana.push.LiveActivities
import io.github.ronganam.dana.testing.ResourceTexts
import io.github.ronganam.dana.ui.screens.day.DayModel
import io.github.ronganam.dana.ui.screens.ideas.IdeaEdit
import io.github.ronganam.dana.ui.screens.ideas.IdeaModel
import io.github.ronganam.dana.ui.viewmodels.ControllerContext
import io.github.ronganam.dana.ui.viewmodels.IdeasController
import io.github.ronganam.dana.ui.viewmodels.UserMessages
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.runBlocking
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.jsonObject
import okhttp3.mockwebserver.Dispatcher
import okhttp3.mockwebserver.MockResponse
import okhttp3.mockwebserver.MockWebServer
import okhttp3.mockwebserver.RecordedRequest
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test
import java.time.LocalDateTime
import java.time.ZoneId
import java.util.concurrent.CopyOnWriteArrayList
import java.util.concurrent.CountDownLatch
import java.util.concurrent.TimeUnit

/** What Dana suggests, as the server writes it (`server/tests/fixtures/ideas_web.json`; server docs/looks.md), and what the app does with it. */
class IdeasTest {
    private val raw = javaClass.classLoader!!.getResource("ideas_web.json")!!.readText()
    private val day: NowPayload = NowApi.parse("""{"items": [], "line": {"ideas": $raw}}""")
    private val ideas = day.line!!.ideas!!

    @Test
    fun `the day's ideas read with every word of their steps`() {
        assertEquals(listOf(3, 3), listOf(ideas.count, ideas.new))
        val (reply, money, remind) = ideas.items
        assertEquals("Tell Riley Friday works at 19:30", reply.title)
        assertEquals("WhatsApp, Google Calendar · By tonight 18:05", IdeaModel.quietLine(reply).filterNot { it in '\u2066'..'\u2069' || it == '\u200e' })
        assertEquals(listOf("Yes", "Another day"), reply.steps.map { it.label })
        assertTrue(reply.steps.all { it.sends && it.button == "Send" && it.text == it.calls.single().body })
        assertTrue(money.steps.isEmpty() && money.page.startsWith("**Bright Lamps"))
        assertNull("nothing to edit", remind.steps.single().text)
        assertEquals("Thu", IdeaModel.fact(remind.steps.single().calls.single().facts.single().second))
        assertEquals("Thursday 31 December", IdeaModel.fact("2026-12-31"))
        assertEquals(listOf("In 2 hours", "This evening", "Tomorrow morning", "Next week"), ideas.later.map { it.label })
        assertEquals(listOf("done", "known", "wrong", "never"), ideas.reasons.map { it.reason })
        assertNull("without ideas there is nothing", NowApi.parse("""{"line": {}}""").line!!.ideas?.items?.firstOrNull())
    }

    @Test
    fun `the page's list has what was put off and what became of the last ones`() {
        val a = IdeasApi.parse("""{"items": [], "put_off": [{"id": "a", "title": "Later", "state": "later", "later_text": "Back tomorrow 08:00"}],
            "before": [{"id": "b", "title": "Gone", "state": "expired"}, {"id": "c", "title": "Did", "state": "done"}], "running": true, "last": "2026-12-28T10:00:00+00:00"}""")
        assertTrue(a.running && a.shown.items.isEmpty())
        assertEquals("Back tomorrow 08:00", IdeaModel.pastWords(a.putOff.single()))
        assertEquals(listOf(true, false), a.before.map(IdeaModel::canReopen))
        assertEquals("Looked at 12:00", IdeaModel.lookedWords(a.last, LocalDateTime.of(2026, 12, 28, 15, 0), ZoneId.of("Asia/Jerusalem")))
    }

    @Test
    fun `what was typed stays with its step and is what is sent`() {
        val reply = ideas.items.first()
        val typed = IdeaModel.typed(reply, null, "Friday, 20:00?")
        assertEquals("Friday, 20:00?", IdeaModel.text(reply, typed))
        val other = typed.copy(step = 1)
        assertEquals("Friday is hard for me. Saturday evening?", IdeaModel.text(reply, other))
        assertEquals("Friday, 20:00?", IdeaModel.text(reply, other.copy(step = 0)))
        assertFalse("nothing to send", IdeaModel.canDo(reply, IdeaModel.typed(reply, null, "  ")))
        assertFalse("on its way", IdeaModel.canDo(reply, IdeaEdit(busy = true)))
        assertFalse("nothing to do", IdeaModel.canDo(ideas.items[1], null))
    }

    @Test
    fun `the assistant sheet and the watch have the ideas`() {
        assertEquals("Tell Riley Friday works at 19:30", DayModel.sheet(day.line!!, emptyList()).idea?.title)
        assertNull("what needs the user goes first", DayModel.sheet(day.line!!, listOf("Allow it?")).idea)
        val (reply, money, remind) = WatchLiveBridge.ideasOf(day)
        assertTrue(reply.words.contains("Friday works, 19:30 at yours?") && reply.button == "Send" && !reply.cut)
        assertEquals("nothing to do on the watch", "", money.button)
        assertTrue(remind.words.endsWith("Due: Thu"))
        val long = day.copy(line = day.line!!.copy(ideas = ideas.copy(items = listOf(ideas.items[0].let { i -> i.copy(steps = listOf(IdeaStep("Yes", "Send", true, "x".repeat(900), i.steps[0].calls))) }))))
        assertTrue("not all of it: done on the phone", WatchLiveBridge.ideasOf(long).single().cut)
    }

    // --- The notification ---------------------------------------------------------------------

    private fun push(json: String) = IdeasPush.from(ApiJson.parseToJsonElement(json).jsonObject)

    private fun one(body: String, why: String = "Gal asked this morning.") = push(
        """{"title": "Tell Gal", "text": "$why", "tag": "ideas", "channel": "ideas", "open": "/ideas/i1", "ideas": [{"id": "i1", "title": "Tell Gal", "why": "$why",
            "step": {"n": 0, "button": "Send", "title": "Send a WhatsApp message to Gal", "body": "$body", "sends": true}}]}"""
    )!!

    @Test
    fun `the notification does only what stands on it`() {
        val p = one("Friday works")
        assertEquals("Send", p.step?.button)
        assertEquals("Gal asked this morning.\n\nSend a WhatsApp message to Gal\nFriday works", p.expanded)
        assertEquals("why makes room for the words", "Send a WhatsApp message to Gal\n" + "y".repeat(200), one("y".repeat(200), "w".repeat(200)).expanded)
        val long = one("y".repeat(500))
        assertNull("not all of it fits: no button", long.step)
        assertEquals("Gal asked this morning.", long.expanded)
        val several = push("""{"channel": "ideas", "title": "Dana suggests 2 things", "open": "/ideas", "ideas": [{"id": "a", "title": "A"}, {"id": "b", "title": "B"}, {"title": "no id"}]}""")!!
        assertTrue(several.one == null && several.step == null && several.ideas.size == 2)
        assertNull(push("""{"title": "Something else", "text": "x"}"""))
    }

    @Test
    fun `one that can't wait lights the screen, unless the user is busy`() {
        val raw = javaClass.classLoader!!.getResource("idea_full_push_web.json")!!.readText()
        val event = ApiJson.parseToJsonElement(raw).jsonObject
        val push = push(raw)!!
        assertEquals("the second of two", push.ideas[1], push.loud)
        assertTrue("every word of its step is there", push.loud!!.step!!.body.isNotBlank())
        val (card, other) = WearMoments.cardsOf(event)
        assertEquals("the one that can't wait comes first", WearMoments.IDEA + push.full, WearMoments.toWatch(card, 1, true).id)
        assertTrue(WearMoments.toWatch(card, 1, true).full && !WearMoments.toWatch(other, 1, true).full)
        val calm = WearMoments.toWatch(WearMoments.cardsOf(WearMoments.calm(event)).first(), 1, true)
        assertEquals(WearMoments.toWatch(card, 1, true).copy(full = false), calm)
        assertNull("most light nothing", IdeasPush("t", "", "", push.ideas).loud)
    }

    @Test
    fun `the notification goes when none of its ideas is left`() {
        assertFalse(IdeasShade.settled(listOf("a", "b"), at = 10, open = listOf("b", "c"), askedAt = 20))
        assertTrue(IdeasShade.settled(listOf("a", "b"), at = 10, open = listOf("c"), askedAt = 20))
        assertFalse("a day asked for before it came does not know it", IdeasShade.settled(listOf("a"), at = 30, open = emptyList(), askedAt = 20))
    }

    @Test
    fun `the links open the page`() {
        assertEquals(LiveActivities.Open.Screen("ideas"), LiveActivities.inApp("/ideas"))
        assertEquals(LiveActivities.Open.Screen("ideas/a1b2c3d4"), LiveActivities.inApp("/ideas/a1b2c3d4"))
    }

    // --- Acting -------------------------------------------------------------------------------

    /** A server that keeps what it was asked, and answers an act only once [gate] opens. */
    private class Server(val gate: CountDownLatch = CountDownLatch(0), val answer: MockResponse) : Dispatcher() {
        val acts = CopyOnWriteArrayList<JsonObject>()
        val seen = CopyOnWriteArrayList<String>()
        override fun dispatch(request: RecordedRequest): MockResponse = when (request.path) {
            "/api/now/act" -> { acts += ApiJson.parseToJsonElement(request.body.readUtf8()).jsonObject; gate.await(5, TimeUnit.SECONDS); answer }
            "/api/ideas/seen" -> { seen += request.body.readUtf8(); MockResponse().setBody("{}") }
            else -> MockResponse().setResponseCode(503)
        }
    }

    private fun with(server: Server, test: (IdeasController, UserMessages) -> Unit) = MockWebServer().use { web ->
        web.dispatcher = server
        web.start()
        val api = ApiService(web.url("").toString().trimEnd('/'), "tok")
        val messages = UserMessages()
        val c = IdeasController(ControllerContext(CoroutineScope(Dispatchers.Default), messages, ResourceTexts) { api }, onSeen = {}) {}
        c.arrived(ideas)
        test(c, messages)
    }

    private fun until(what: String, ok: () -> Boolean) {
        val end = System.nanoTime() + 5_000_000_000
        while (!ok()) { assertTrue(what, System.nanoTime() < end); Thread.sleep(5) }
    }

    @Test
    fun `two taps do it once, and the next idea opens`() {
        val server = Server(CountDownLatch(1), MockResponse().setBody("""{"ok": true, "message": "Sent"}"""))
        with(server) { c, _ ->
            val reply = ideas.items.first()
            c.type(reply, "Friday, 20:00?")
            c.doStep(reply)
            c.doStep(reply)
            c.later(reply, "2026-12-29T08:00:00+00:00")
            until("asked") { server.acts.isNotEmpty() }
            c.arrived(ideas) // a refresh while it runs
            assertEquals("Friday, 20:00?", IdeaModel.text(reply, c.edit(reply.id)))
            server.gate.countDown()
            until("gone") { c.line.value.items.none { it.id == reply.id } }
            assertEquals(1, server.acts.size)
            assertEquals("""{"id":"idea:idea1","action":"do","args":{"step":0,"text":"Friday, 20:00?","surface":"app"}}""", server.acts.single().toString())
            assertEquals("idea2", IdeaModel.openOne(c.line.value.items, c.open.value))
        }
    }

    @Test
    fun `a failure stays at the step with its words`() {
        val server = Server(answer = MockResponse().setResponseCode(502).setBody("""{"error": "WhatsApp is not connected"}"""))
        with(server) { c, _ ->
            val reply = ideas.items.first()
            c.doStep(reply)
            until("failed") { c.edit(reply.id)?.failed?.isNotEmpty() == true }
            assertEquals("WhatsApp is not connected", c.edit(reply.id)?.failed)
            assertTrue(c.line.value.items.any { it.id == reply.id })
            assertTrue("it can be tried again", IdeaModel.canDo(reply, c.edit(reply.id)))
        }
    }

    @Test
    fun `seen is told once`() = runBlocking {
        val server = Server(answer = MockResponse())
        with(server) { c, _ ->
            c.seen(listOf("idea1", "idea2"))
            c.seen(listOf("idea1", "idea2"))
            assertEquals(1, c.line.value.new)
            until("told") { server.seen.isNotEmpty() }
            c.arrived(ideas) // read before the server heard of it
            assertEquals(1, c.line.value.new)
            assertEquals(listOf("""{"ids":["idea1","idea2"]}"""), server.seen.toList())
        }
    }

    @Test
    fun `a no keeps its place with the way back and why`() {
        val server = Server(answer = MockResponse().setBody("""{"ok": true, "message": "Gone", "undo_id": "u1"}"""))
        with(server) { c, _ ->
            c.no(ideas.items[1])
            until("no") { c.after.value != null }
            val after = c.after.value!!
            assertEquals(listOf<Any?>("idea2", 1, "u1", false), listOf(after.idea.id, after.at, after.undoId, after.answered))
            until("free") { c.edit("idea2")?.busy != true }
            c.no(ideas.items[1], ideas.reasons.first())
            until("why") { c.after.value?.answered == true }
            assertEquals("""{"reason":"done"}""", server.acts.last()["args"].toString())
            assertEquals(Idea.PREFIX + "idea2", server.acts.last()["id"].toString().trim('"'))
        }
    }
}
