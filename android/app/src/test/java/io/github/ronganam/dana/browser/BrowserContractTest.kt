package io.github.ronganam.dana.browser

import io.github.ronganam.dana.data.browser.AskMode
import io.github.ronganam.dana.data.browser.BrowserApi
import io.github.ronganam.dana.data.browser.BrowserControl
import io.github.ronganam.dana.data.browser.BrowserInput
import io.github.ronganam.dana.data.browser.BrowserPending
import io.github.ronganam.dana.data.browser.BrowserTaskStatus
import io.github.ronganam.dana.data.browser.BrowserViewMessage
import io.github.ronganam.dana.data.network.ApiJson
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.jsonArray
import kotlinx.serialization.json.jsonObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

/** The browser add-on's wire contract: the server's own fixture (`server/tests/fixtures/browser_web.json`). */
class BrowserContractTest {

    private val fixture: JsonObject by lazy {
        val text = BrowserContractTest::class.java.classLoader!!.getResource("browser_web.json")!!.readText()
        ApiJson.parseToJsonElement(text).jsonObject
    }

    private val overview by lazy { BrowserApi.overview(fixture.getValue("overview")) }

    @Test
    fun readsTheSettingsAndProfiles() {
        assertEquals(AskMode.AUTO, overview.settings.ask)
        assertTrue(overview.settings.lan)
        assertEquals("", overview.settings.defaultSession)
        val (first, second) = overview.profiles
        assertEquals("p1a2b3c4d5e6", first.id)
        assertEquals("Default", first.name)
        assertEquals("2026-12-08T09:30:00+02:00", first.lastUsedAt)
        assertTrue(first.open)
        assertEquals("Shopping", second.name)
        assertNull(second.lastUsedAt)
        assertFalse(second.open)
    }

    @Test
    fun readsThePersistentAndTheFreshSession() {
        val (persistent, fresh) = overview.sessions
        assertEquals("s0123456789abcdef", persistent.id)
        assertFalse(persistent.fresh)
        assertEquals("p1a2b3c4d5e6", persistent.profile!!.id)
        assertEquals("Default", persistent.name)
        assertEquals(BrowserControl.AGENT, persistent.control)
        assertEquals("https://shop.example/cart", persistent.page.url)
        assertEquals("Your cart", persistent.page.label)
        assertFalse(persistent.page.loading)
        assertEquals(listOf("t1", "t2"), persistent.page.tabs.map { it.id })
        assertEquals(listOf(true, false), persistent.page.tabs.map { it.active })
        assertEquals(1280 to 800, persistent.width to persistent.height)
        assertEquals("k0123456789ab", persistent.taskId)

        assertTrue(fresh.fresh)
        assertNull(fresh.profile)
        assertEquals("Sandbox", fresh.name)
        assertEquals(BrowserControl.USER, fresh.control)
        assertNull(fresh.taskId)
        assertEquals("about:blank", fresh.page.label)
    }

    @Test
    fun readsTasksInEveryState() {
        val (asks, needsYou, done) = overview.tasks
        assertEquals(BrowserTaskStatus.NEEDS_APPROVAL, asks.status)
        assertEquals(AskMode.AUTO, asks.ask)
        assertEquals(5, asks.steps.size)
        assertEquals(listOf("action", "action", "action", "look", "ask"), asks.steps.map { it.kind })
        assertTrue(asks.steps.all { it.ok })
        val approval = asks.pending as BrowserPending.Approval
        assertEquals("a01234567", approval.id)
        assertEquals("Click “Place order”", approval.action)
        assertEquals("Your cart · shop.example · total 42.00", approval.detail)

        assertEquals(BrowserTaskStatus.NEEDS_USER, needsYou.status)
        assertEquals(AskMode.ALWAYS, needsYou.ask)
        assertEquals("Sign in to the library", (needsYou.pending as BrowserPending.User).reason)

        assertEquals(BrowserTaskStatus.DONE, done.status)
        assertNull(done.pending)
        assertTrue(done.result.startsWith("The pool is open"))
        assertFalse(done.status.open)
    }

    @Test
    fun theSessionToShowIsTheOneThatWaits() {
        // Both tasks wait; the newest (the library sign-in) comes first.
        assertEquals("sfedcba9876543210", overview.active()!!.id)
        assertEquals("k0123456789ab", overview.taskOf(overview.sessions[0])!!.id)
        assertEquals("k9876543210fe", overview.taskOf(overview.sessions[1])!!.id)
    }

    @Test
    fun readsEveryViewMessage() {
        val messages = fixture.getValue("view_messages").jsonArray.map { BrowserApi.viewMessage(it.toString()) }
        assertEquals(BrowserViewMessage.Viewport(1280, 800), messages[0])
        val page = (messages[1] as BrowserViewMessage.Page).page
        assertEquals("Your cart", page.title)
        assertEquals(1, page.tabs.size)
        assertEquals(BrowserViewMessage.Closed("Closed by the user"), messages[2])
    }

    @Test
    fun readsDanasOwnViewMessages() {
        val session = fixture.getValue("overview").jsonObject.getValue("sessions").jsonArray[0]
        val task = fixture.getValue("overview").jsonObject.getValue("tasks").jsonArray[0]
        val s = BrowserApi.viewMessage("""{"type":"session","session":$session}""") as BrowserViewMessage.Session
        assertEquals("s0123456789abcdef", s.session.id)
        val t = BrowserApi.viewMessage("""{"type":"task","task":$task}""") as BrowserViewMessage.Task
        assertEquals("k0123456789ab", t.task.id)
        assertNull(BrowserApi.viewMessage("""{"type":"something_new"}"""))
        assertNull(BrowserApi.viewMessage("not json"))
    }

    @Test
    fun aFingerDragSidewaysHoldsTheButton() {
        assertEquals(listOf(true, true, false, false), listOf(20f to 5f, -20f to -5f, 5f to 20f, 10f to 10f).map { (x, y) -> BrowserInput.isDrag(x, y) })
    }

    @Test
    fun writesTheInputMessagesAsTheFixture() {
        val wire = fixture.getValue("input_messages").jsonArray.map { it.jsonObject }
        val ours = listOf(
            BrowserInput.click(640, 400).first(),
            BrowserInput.wheel(640, 400, 0, 240),
            BrowserInput.key("down", BrowserInput.ENTER),
            BrowserInput.text("שלום"),
            BrowserInput.navigate("https://example.com"),
            BrowserInput.resize(412, 800)
        )
        assertEquals(wire, ours)
    }

    @Test
    fun aClickIsDownThenUp() {
        val (down, up) = BrowserInput.click(10, 20, "right")
        assertEquals("down", down["action"].toString().trim('"'))
        assertEquals("up", up["action"].toString().trim('"'))
        assertEquals("\"right\"", up["button"].toString())
        assertEquals("1", up["clicks"].toString())
    }
}
