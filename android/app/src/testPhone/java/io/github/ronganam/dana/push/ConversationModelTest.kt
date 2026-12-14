package io.github.ronganam.dana.push

import androidx.core.app.NotificationCompat
import io.github.ronganam.dana.data.models.DanaReply
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

/** Unit tests for the "Dana" conversation notification rules ([ConversationModel]). */
class ConversationModelTest {

    private fun sampleReply(
        kind: String = "answer",
        title: String = "Dana",
        text: String = "The pharmacy closes at 20:00.",
        asked: String = "when does the pharmacy close?",
        messageId: String = "msg_1",
        callId: String = "",
        actions: List<String> = listOf("reply"),
        options: List<String> = emptyList(),
        card: io.github.ronganam.dana.data.models.ApprovalWords? = null,
        open: String = "/chat/main",
        sessionId: String = "main",
    ) = DanaReply(
        kind = kind,
        runId = "run_1",
        sessionId = sessionId,
        sessionTitle = "Dana",
        messageId = messageId,
        title = title,
        text = text,
        asked = asked,
        callId = callId,
        card = card,
        options = options,
        actions = actions,
        actionToken = "tok_123",
        tokenExpiresAt = "2026-12-05T20:00:00+00:00",
        open = open,
        createdAt = "2026-12-05T08:00:00+00:00",
    )

    @Test
    fun answerReplyAppendsAskedAndDeduplicatesByMessageId() {
        val r = sampleReply()
        val c1 = ConversationModel.onReply(null, r, now = 1000L)
        assertNotNull(c1)
        assertEquals(2, c1!!.messages.size)
        assertTrue(c1.messages[0].fromUser)
        assertEquals("when does the pharmacy close?", c1.messages[0].text)
        assertFalse(c1.messages[1].fromUser)
        assertEquals("The pharmacy closes at 20:00.", c1.messages[1].text)
        assertFalse(c1.approvalOpen)

        // Redelivered event with the same messageId is ignored.
        assertNull(ConversationModel.onReply(c1, r, now = 2000L))
    }

    @Test
    fun actionsExposeAutoReplyMarkReadAndGuardedApprove() {
        val normal = ConversationModel.onReply(null, sampleReply(), now = 1000L)!!
        val normalActions = ConversationModel.actions(normal)
        assertEquals(listOf(ConvActionKind.REPLY, ConvActionKind.MARK_READ), normalActions.map { it.kind })

        val reply = normalActions[0]
        assertEquals(NotificationCompat.Action.SEMANTIC_ACTION_REPLY, reply.semantic)
        assertEquals(ConversationModel.REPLY_KEY, reply.remoteInputKey)
        assertFalse(reply.showsUserInterface)
        assertTrue(reply.visible)

        val markRead = normalActions[1]
        assertEquals(NotificationCompat.Action.SEMANTIC_ACTION_MARK_AS_READ, markRead.semantic)
        assertFalse(markRead.showsUserInterface)
        assertFalse(markRead.visible)

        // Approval adds Approve (requiresAuth, no semantic action) and Deny.
        val approvalPush = sampleReply(
            kind = "approval",
            title = "Go ahead?",
            text = "Send WhatsApp — Text: on my way",
            callId = "call_1",
            actions = listOf("approve", "deny", "reply"),
        )
        val approvalConv = ConversationModel.onReply(null, approvalPush, now = 1000L)!!
        assertTrue(approvalConv.approvalOpen)
        assertEquals("Go ahead? Send WhatsApp — Text: on my way", approvalConv.messages.last().text)

        val approvalActions = ConversationModel.actions(approvalConv)
        assertEquals(
            listOf(ConvActionKind.REPLY, ConvActionKind.APPROVE, ConvActionKind.DENY, ConvActionKind.MARK_READ),
            approvalActions.map { it.kind },
        )
        val approve = approvalActions.first { it.kind == ConvActionKind.APPROVE }
        assertEquals(NotificationCompat.Action.SEMANTIC_ACTION_NONE, approve.semantic)
        assertNull(approve.remoteInputKey)
        assertTrue(approve.requiresAuth)
        assertFalse(approve.showsUserInterface)
    }

    @Test
    fun replyAndAnswerBodiesReflectCarVsPhoneSurface() {
        val conv = ConversationModel.onReply(
            null,
            sampleReply(kind = "approval", callId = "call_9", actions = listOf("approve", "deny", "reply")),
            now = 1000L,
        )!!

        val carReply = ConversationModel.replyBody(conv, "  yes, tell her 10 minutes  ", inCar = true)
        assertEquals("tok_123", carReply.token)
        assertEquals("main", carReply.sessionId)
        assertEquals("yes, tell her 10 minutes", carReply.text)
        assertEquals("spoken", carReply.input)
        assertEquals("car", carReply.surface)

        val phoneReply = ConversationModel.replyBody(conv, "ok", inCar = false)
        assertEquals("typed", phoneReply.input)
        assertEquals("app", phoneReply.surface)

        val approve = ConversationModel.answerBody(conv, approve = true)
        assertEquals("approve", approve.action)
        assertEquals("call_9", approve.callId)
        assertEquals("tok_123", approve.token)

        val deny = ConversationModel.answerBody(conv, approve = false)
        assertEquals("deny", deny.action)
    }

    @Test
    fun userReplyClosesOpenApprovalAndSelectionFormatsOptions() {
        val conv = ConversationModel.onReply(
            null,
            sampleReply(kind = "approval", callId = "call_1", actions = listOf("approve", "deny", "reply")),
            now = 1000L,
        )!!
        val afterReply = ConversationModel.onUserReply(conv, "actually never mind", now = 2000L)
        assertFalse(afterReply.approvalOpen)
        assertEquals("", afterReply.callId)
        assertEquals("actually never mind", afterReply.messages.last().text)

        val pick = sampleReply(
            kind = "selection",
            title = "Which one?",
            text = "Pick a train",
            options = listOf("17:46", "18:02"),
        )
        assertEquals("Which one? Pick a train\n1. 17:46\n2. 18:02", ConversationModel.danaText(pick))
    }

    @Test
    fun approvalWithCardUsesTheCardsWordsEverywhere() {
        val card = io.github.ronganam.dana.data.models.ApprovalWords(
            title = "Send a WhatsApp to Maya", question = "Go ahead?", body = "On my way",
            facts = listOf(listOf("To", "Maya")), yes = "Send", no = "Don't send",
        )
        val push = sampleReply(kind = "approval", title = "Go ahead?", text = "ignored", callId = "call_2",
            actions = listOf("approve", "deny", "reply"), card = card)
        // The question naming the target, then the exact words and the facts.
        assertEquals("Send a WhatsApp to Maya? On my way To: Maya", ConversationModel.danaText(push))
        val conv = ConversationModel.onReply(null, push, now = 1L)!!
        assertEquals("Send", ConversationModel.buttonWords(conv, approve = true, fallback = "Approve"))
        assertEquals("Don't send", ConversationModel.buttonWords(conv, approve = false, fallback = "Deny"))
        // An older server without button words: the fallback.
        assertEquals("Approve", ConversationModel.buttonWords(conv.copy(yes = ""), approve = true, fallback = "Approve"))
    }

    @Test
    fun aJobsReplyOpensTheJobAndAChatsOpensTheConversation() {
        // server docs/jobs.md, "Core pieces" 4: a push whose open is a Dana path that is not /chat/<id> opens that path.
        val job = ConversationModel.onReply(null, sampleReply(open = "/jobs/12", sessionId = "job-12"), now = 1000L)!!
        assertEquals("/jobs/12", job.open)
        assertEquals("/jobs/12", ConversationModel.openPath(job))
        val chat = ConversationModel.onReply(null, sampleReply(open = "/chat/watch-w1", sessionId = "watch-w1"), now = 1000L)!!
        assertNull("a conversation's push opens the conversation", ConversationModel.openPath(chat))
        assertNull(ConversationModel.openPath(ConversationModel.onReply(null, sampleReply(open = ""), now = 1L)!!))
        assertNull(ConversationModel.openPath(ConversationModel.onReply(null, sampleReply(open = "https://example.org/x"), now = 1L)!!))
        // A stored conversation from before `open` was kept reads as the conversation.
        assertNull(ConversationModel.openPath(Conversation("main")))
    }
}
