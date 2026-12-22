package io.github.ronganam.dana.chat

import io.github.ronganam.dana.data.answerui.AnswerSurface
import io.github.ronganam.dana.data.chat.ApprovalKind
import io.github.ronganam.dana.data.chat.ThreadItem
import io.github.ronganam.dana.data.chat.ThreadModel
import io.github.ronganam.dana.data.chat.ToolStep
import io.github.ronganam.dana.data.chat.approvalView
import io.github.ronganam.dana.data.chat.resultWords
import io.github.ronganam.dana.data.chat.toolStepWords
import io.github.ronganam.dana.data.chat.failureWords
import io.github.ronganam.dana.data.chat.outcomeVerb
import io.github.ronganam.dana.data.models.ApprovalWords
import io.github.ronganam.dana.data.models.ChatMessage
import io.github.ronganam.dana.data.models.ToolCallEntry
import io.github.ronganam.dana.data.network.ApiJson
import kotlinx.serialization.json.jsonObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class ThreadItemsTest {
    private fun user(id: String, text: String) = ThreadModel.Row.Message(ChatMessage(id = id, sender = "You", message = text, isUser = true))
    private fun dana(id: String, text: String) = ThreadModel.Row.Message(ChatMessage(id = id, sender = "Assistant", message = text, isUser = false))
    private fun tool(id: String, name: String, response: String = "ok", ok: Boolean? = true, asks: Boolean = false) = ThreadModel.Row.Message(
        ChatMessage(
            id = id, sender = "Tool", message = "", isUser = false,
            toolCall = ToolCallEntry(name, name, "{}", response = response, succeeded = ok, requiresApproval = asks)
        )
    )

    @Test
    fun `a turn's tool calls join one card with the reply after them`() {
        val items = ThreadItem.of(listOf(user("u1", "Remind me"), tool("t1", "get_zones"), tool("t2", "add_task"), dana("a1", "Done."), user("u2", "Thanks")))
        assertEquals(3, items.size)
        val tools = items[1] as ThreadItem.Tools
        assertEquals("t1", tools.key)
        assertEquals(listOf("Read your places", "Added a reminder"), tools.steps.map { it.label })
        assertEquals("a1", tools.reply?.id)
        assertTrue(items[2] is ThreadItem.Plain)
    }

    @Test
    fun `loading an add-on's tools is no step`() {
        val items = ThreadItem.of(listOf(user("u1", "Trains?"), tool("t1", "use_tools"), tool("t2", "get_zones"), dana("a1", "At 18:10.")))
        assertEquals(listOf("Read your places"), (items[1] as ThreadItem.Tools).steps.map { it.label })
        // Nothing else ran: the reply stands as it is.
        assertTrue(ThreadItem.of(listOf(tool("t1", "use_tools"), dana("a1", "At 18:10."))).single() is ThreadItem.Plain)
    }

    @Test
    fun `a call that asks first stands alone and splits the steps`() {
        val items = ThreadItem.of(listOf(tool("t1", "list_tasks"), tool("t2", "delete_task", response = "", ok = null, asks = true), tool("t3", "get_weather")))
        assertEquals(listOf("t1", "t2", "t3"), items.map { it.key })
        assertTrue(items[1] is ThreadItem.Approval)
        assertTrue(items[0] is ThreadItem.Tools && items[2] is ThreadItem.Tools)
    }

    @Test
    fun `a step's state`() {
        val running = ToolStep.of("x", ToolCallEntry("web_search", "web_search", "{}", isRunning = true))
        val failed = ToolStep.of("x", ToolCallEntry("add_task", "add_task", "{}", response = "Error executing tool: nope", succeeded = true))
        assertEquals(ToolStep.State.Running, running.state)
        assertEquals(ToolStep.State.Failed, failed.state)
        val dropped = "Not done: the user sent a new message instead of answering."
        val skipped = ToolStep.of("x", ToolCallEntry("delete_task", "Deleted a reminder", "{}", response = dropped, succeeded = true))
        assertEquals(ToolStep.State.Skipped, skipped.state)
        // Never a past-tense success verb on what didn't happen.
        assertEquals("Didn't delete the reminder", skipped.label)
        assertNull(resultWords(dropped))
    }

    @Test
    fun `tool names in words`() {
        assertEquals("Searched calls", toolStepWords("search_calls"))
        assertEquals("Read recent calls", toolStepWords("list_recent_calls"))
        assertEquals("Checked the weather", toolStepWords("get_weather"))
        assertEquals("Money insights", toolStepWords("money_insights"))
    }

    @Test
    fun `only short plain answers show on the card`() {
        assertEquals("Your zones:\n- Home (Home)", resultWords("Your zones:\n- Home (Home)"))
        assertNull(resultWords("{\"a\": 1}"))
        assertNull(resultWords("Error executing tool: x"))
        assertNull(resultWords("Your open tasks:\n- Milk (ID: e9942fe4-7bfd-4e50-bd38-8933f69d5637)"))
    }

    @Test
    fun `the approval card uses the server's words and the kind's buttons`() {
        val card = ApiJson.decodeFromString(
            ApprovalWords.serializer(),
            """{"title": "Send a WhatsApp message to Noa", "question": "Send this WhatsApp message?", "body_label": "Message", "body": "On my way", "facts": [["When", "now"], ["Empty", ""]]}"""
        )
        val v = approvalView("send_whatsapp_message", "{}", card, "")
        assertEquals(ApprovalKind.Send, v.kind)
        assertEquals("Send a WhatsApp message to Noa?", v.title)
        assertEquals("On my way", v.body)
        assertEquals(listOf("When" to "now"), v.details)
        assertEquals("Send" to "Don't send", v.yes to v.no)
        assertEquals("Nothing goes out until you say so.", v.note)
    }

    @Test
    fun `without the server's words the card falls back to the name and the draft`() {
        val v = approvalView("delete_task", "{\"item\": \"x\"}", null, "device_screen")
        assertEquals("Delete task?", v.title)
        assertEquals("Delete" to "Keep it", v.yes to v.no)
        assertEquals("Asking because the screen was shared.", v.note)
        assertEquals("Hi", approvalView("send_telegram_message", "{\"text\": \"Hi\"}", null, "").body)
    }

    @Test
    fun `steps read in their state's tense`() {
        assertEquals("Sending the WhatsApp message…", toolStepWords("send_whatsapp_message", ToolStep.State.Running))
        assertEquals("Sent the WhatsApp message", toolStepWords("send_whatsapp_message"))
        assertEquals("Couldn't send the WhatsApp message", toolStepWords("send_whatsapp_message", ToolStep.State.Failed))
        assertEquals("Couldn't add the reminder", toolStepWords("add_task", ToolStep.State.Failed))
        assertEquals("Checking the weather…", toolStepWords("get_weather", ToolStep.State.Running))
        assertEquals("Searching calls…", toolStepWords("search_calls", ToolStep.State.Running))
    }

    @Test
    fun `a failed step says couldn't and why, never a past-tense success`() {
        val failed = ToolStep.of(
            "x",
            ToolCallEntry(
                "send_whatsapp_message", "send_whatsapp_message", "{}",
                response = "Error executing tool send_whatsapp_message: WhatsApp isn't connected", succeeded = false
            )
        )
        assertEquals(ToolStep.State.Failed, failed.state)
        assertEquals("Couldn't send the WhatsApp message", failed.label)
        assertEquals("WhatsApp isn't connected.", failed.reason)
        assertEquals("WhatsApp isn't connected.", failureWords("Error executing tool send_whatsapp_message: WhatsApp isn't connected"))
        assertEquals("Not connected.", failureWords("{\"error\": \"not connected\"}"))
        assertNull(failureWords("Traceback (most recent call last): ..."))
        // A server summary is a past-tense success: it never labels a failure.
        val summarized = ToolCallEntry("send_whatsapp_message", "Sent to Noa", "{}", response = "Error executing tool: no", succeeded = false)
        assertEquals("Couldn't send the WhatsApp message", ToolStep.of("y", summarized).label)
    }

    @Test
    fun `the approval's yes is the outcome verb and Hebrew targets are isolated`() {
        assertEquals("Turn on", outcomeVerb("Turn on the living room light"))
        assertEquals("Pay", outcomeVerb("Pay the electricity bill"))
        assertNull(outcomeVerb("Something else"))
        val v = approvalView("ha_call_service", "{}", ApprovalWords(title = "Turn on the light in הסלון"), "")
        assertEquals("Turn on" to "Don't", v.yes to v.no)
        assertEquals("Turn on the light in ⁨הסלון⁩?", v.title)
        // No title: the server's question, never a generic line.
        assertEquals("Delete this reminder?", approvalView("delete_task", "{}", ApprovalWords(question = "Delete this reminder?"), "").title)
    }

    @Test
    fun `the server's button words and failure sentence win`() {
        val v = approvalView("set_light", "{}", ApprovalWords(title = "Dim the light", yes = "Dim it", no = "Leave it"), "")
        assertEquals("Dim it" to "Leave it", v.yes to v.no)
        // Already isolated by the server: left as it is.
        val named = "Delete the reminder \u2018\u2068\u05d7\u05dc\u05d1\u2069\u2019"
        assertEquals("$named?", approvalView("delete_task", "{}", ApprovalWords(title = named), "").title)
        val failed = ToolStep.of("x", ToolCallEntry("send_whatsapp_message", "send_whatsapp_message", "{}", response = "Error: boom", succeeded = false, error = "WhatsApp didn't answer."))
        assertEquals("Couldn't send the WhatsApp message", failed.label)
        assertEquals("WhatsApp didn't answer.", failed.reason)
    }

    @Test
    fun `a reply with UI after the steps goes into their card with its UI`() {
        val ui = AnswerSurface.from(
            ApiJson.parseToJsonElement(javaClass.classLoader!!.getResource("answer_ui_web.json")!!.readText()).jsonObject["ui"]
        )!!
        val answer = ThreadModel.Row.Message(ChatMessage(id = "a1", sender = "Assistant", message = "Groceries came to ₪2,960.", isUser = false, ui = ui))
        val items = ThreadItem.of(listOf(user("u1", "Groceries?"), tool("t1", "spending_by_month"), answer))
        val tools = items[1] as ThreadItem.Tools
        assertEquals(ui, tools.reply?.ui)
        // Without steps it stands alone as a plain message, UI and all.
        val plain = ThreadItem.of(listOf(user("u1", "Groceries?"), answer)).last() as ThreadItem.Plain
        assertEquals(ui, ((plain.row as ThreadModel.Row.Message).msg).ui)
    }
}

