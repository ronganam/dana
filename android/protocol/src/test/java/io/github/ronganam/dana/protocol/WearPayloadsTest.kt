package io.github.ronganam.dana.protocol

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

/** The JSON payloads both apps exchange: what one side writes, the other reads back unchanged. */
class WearPayloadsTest {
    @Test fun reminderAlarmRoundTrip() {
        val alarm = ReminderAlarm("t-1", "Call the bank", "high", "location", listOf("Home", "Gym"))
        assertEquals(alarm, ReminderAlarm.decode(alarm.encode()))
        assertTrue(alarm.encode().contains("\"task_title\":\"Call the bank\""))
    }

    @Test fun reminderAlarmWithoutZonesKeepsThemUnset() {
        val read = ReminderAlarm.decode("""{"task_id": "t-2", "from_a_newer_phone": 1}""")!!
        assertNull(read.zones)
        assertEquals("Reminder", read.title)
        assertEquals("medium", read.priority)
        assertEquals("time", read.triggerType)
        assertFalse(ReminderAlarm("t-2").encode().contains("zones"))
    }

    @Test fun snoozeRequestCarriesOnlyItsKind() {
        val place = SnoozeRequest("t-3", "location", location = "Home", event = "arrive")
        val json = place.encode()
        assertFalse(json.contains("minutes"))
        assertEquals(place, SnoozeRequest.decode(json))
        assertEquals(SnoozeRequest("t-5"), SnoozeRequest.decode("""{"task_id": "t-5"}"""))
    }

    @Test fun taskStatusAndReply() {
        val req = TaskStatusRequest("t-4", "completed")
        assertEquals(req, TaskStatusRequest.decode(req.encode()))
        val reply = TaskActionReply(success = true, queued = true)
        assertEquals(reply, TaskActionReply.decode(reply.encode()))
        assertEquals(TaskActionReply(success = false, queued = false), TaskActionReply.decode("{}"))
    }

    @Test fun requiredFieldsMissingReadAsNothing() {
        assertNull(TaskStatusRequest.decode("""{"status": "completed"}"""))
        assertNull(SnoozeRequest.decode("""{"type": "time", "minutes": 10}"""))
        assertNull(ReminderHandled.decode("not json"))
        assertEquals("", ReminderHandled.decode("{}")!!.taskId)
    }

    @Test fun responsePaths() {
        assertEquals("/response/get_tasks", WearPaths.response(WearPaths.GET_TASKS))
        assertEquals("/response/voice_stream", WearPaths.RESPONSE_VOICE_STREAM)
    }

    @Test fun snapshotKeepsWhatTheWatchShowsAndToleratesMissingParts() {
        val full = DanaSnapshot(
            briefingPoints = List(6) { "p$it" },
            tasks = List(6) { SnapshotTask(id = "t$it", title = "Task $it") },
            people = listOf(SnapshotPerson()),
            shopping = List(50) { ShopItem(id = "i$it", name = "item $it") },
            shoppingCount = 50,
        ).forWatch()
        assertEquals(4, full.briefingPoints.size)
        assertEquals(4, full.tasks.size)
        assertTrue(full.people.isEmpty())
        assertEquals(40, full.shopping!!.size)
        assertEquals(full, DanaSnapshot.decode(full.encode()))

        val bare = DanaSnapshot.decode("""{"suggestion_count": 2, "unknown": {"x": 1}}""")!!
        assertEquals(2, bare.suggestionCount)
        assertNull("not counted yet", bare.inboxNeeds)
        assertNull("no shopping part", bare.shopping)
        assertTrue(bare.shoppingCanEdit)
        assertNull(DanaSnapshot.decode(null))
        assertNull(DanaSnapshot.decode("not json"))
    }

    @Test fun shoppingRequestAndAnswer() {
        val request = ShopRequest(action = "check", id = "i1", listId = "l1", ref = "r1")
        assertFalse("no text on a tick", request.encode().contains("text"))
        assertEquals(request, ShopRequest.decode(request.encode()))
        val answer = ShopAnswer.decode("""{"ok": false, "error": "This list is view only.", "ref": "r1"}""")!!
        assertFalse(answer.ok || answer.queued)
        assertEquals("This list is view only.", answer.error)
        assertEquals(ShopAnswer(), ShopAnswer.decode("{}"))
    }

    @Test fun assistantFramesRoundTripAndMissingPartsStayUnset() {
        val folded = WearReply(
            status = "completed",
            response = "Done.",
            toolCalls = listOf(
                WearToolCall("add_task"),
                WearToolCall("send_whatsapp_message", "Couldn't send the WhatsApp message", failed = true, error = "WhatsApp isn't connected."),
            ),
            pendingApproval = WearApprovalPrompt(
                toolName = "send_whatsapp_message", toolCallId = "c1", title = "Send a WhatsApp to Gal",
                bodyLabel = "Message", body = "On my way", yes = "Send", no = "Don't send",
            ),
            selection = WearSelection(prompt = "Which?", options = listOf(WearOption("A", "a"))),
        )
        assertEquals(folded, WearReply.decode(folded.encode()))
        assertTrue(folded.byteSize() > 0)

        val partial = WearReply.decode("""{"partial_response": "Do", "extra": true}""")!!
        assertEquals("Do", partial.partialResponse)
        assertNull("a live frame is not final", partial.status ?: partial.response ?: partial.messages)
        val heard = WearReply.decode(WearReply(heard = "turn on the").encode())!!
        assertEquals("turn on the", heard.heard)
        assertNull("the words so far are neither the transcript nor an answer", heard.transcription ?: heard.status)
        val noPrompt = WearReply.decode("""{"status": "waiting_selection", "selection_request": {"options": [{"label": "A"}]}}""")!!
        assertNull(noPrompt.selection!!.prompt)
        assertEquals("Dana's own pick (or an older phone's) names no app", "", noPrompt.selection!!.asker)
        assertEquals("nor which call asks, from an older phone", "", noPrompt.selection!!.toolCallId)
        val named = WearReply(selection = WearSelection(toolCallId = "p1"), extension = WearExtension("Half done", "steps_1"))
        assertEquals(named, WearReply.decode(named.encode()))
        val appPick = WearReply(selection = WearSelection(prompt = "Which list?", options = listOf(WearOption("Groceries")), asker = "Claude"))
        assertEquals("a connected app's pick names it: the watch offers Cancel and Open on phone", "Claude", WearReply.decode(appPick.encode())!!.selection!!.asker)
        assertEquals("", noPrompt.selection!!.options.single().value)
        val appAsks = WearReply(pendingApproval = WearApprovalPrompt(toolName = "send_note", toolCallId = "c2", title = "Helper asks to send a note",
            no = "Don't send", cut = true, asker = "Helper"))
        assertEquals("a connected app's approval names it: the watch offers its no and Open on phone", "Helper",
            WearReply.decode(appAsks.encode())!!.pendingApproval!!.asker)
        assertNull(WearReply.decode("[]"))
        val older = WearReply.decode("""{"tool_calls": [{"tool_name": "add_task"}], "pending_approval": {"tool_name": "send_email", "tool_call_id": "c1"}}""")!!
        assertEquals("an older phone's approval names no app", "", older.pendingApproval!!.asker)
        assertEquals(WearToolCall("add_task"), older.toolCalls!!.single())
        assertEquals("an older phone sends no card", "", older.pendingApproval!!.title + older.pendingApproval!!.yes)

        val select = WearRunAction(sessionId = "main", action = "select", selection = listOf(0, 2))
        assertEquals("""{"session_id":"main","action":"select","selection":[0,2]}""", select.encode())
        assertEquals("hi", WearSendMessage.decode("""{"session_id": "x", "message": "hi"}""")!!.message)
        assertNull("the message is required", WearSendMessage.decode("""{"session_id": "x"}"""))
    }

    @Test fun conversationsPickedOnTheWatch() {
        // The thread goes as before (no field); a picked one is named.
        assertEquals("""{"session_id":"main","message":"hi","input":"typed"}""", WearSendMessage("main", "hi").encode())
        val picked = WearSendMessage("tg_1", "on my way", conversation = "tg_1")
        assertEquals(picked, WearSendMessage.decode(picked.encode()))
        assertNull(WearSendMessage.decode("""{"session_id": "watch_old", "message": "hi"}""")!!.conversation)
        assertEquals("tg_1", WearRunAction.decode(WearRunAction("tg_1", "approve", conversation = "tg_1").encode())!!.conversation)

        assertEquals(WearConversationRef("web_k3"), WearConversationRef.decode(WearConversationRef("web_k3").encode()))
        assertNull("an older watch's bare id is not a ref", WearConversationRef.decode("main"))
        assertNull(WearConversationRef.decode(""))

        val list = WearConversationList(listOf(
            WearConversation("main", "Dana", "Dentist at 9:30", "Shared", thread = true, updatedAt = 1796374900000L),
            WearConversation("tg_1", "Tell Gal", "Send a WhatsApp to Gal?", "Telegram", needsYou = true),
        ))
        val json = list.encode()
        assertTrue(json.contains("\"needs_you\":true") && json.contains("\"updated_at\":1796374900000"))
        assertEquals(list, WearConversationList.decode(json))
        assertEquals("Couldn't load", WearConversationList.decode("""{"error": "Couldn't load"}""")!!.error)
    }
}
