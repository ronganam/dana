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
    // --- A connected app's held call (server docs/live.md, "Follow-up push") ---

    private fun pushFixture(key: String): DanaReply {
        val root = io.github.ronganam.dana.data.network.ApiJson.parseToJsonElement(
            javaClass.classLoader!!.getResource("reply_push_web.json")!!.readText()
        ) as kotlinx.serialization.json.JsonObject
        return io.github.ronganam.dana.data.network.FollowupApi.parseReply(root.getValue(key))!!
    }

    @Test
    fun aHeldCallIsDeniedHereAndApprovedOnlyOnItsCard() {
        val ask = pushFixture("held")
        val conv = ConversationModel.onReply(null, ask, now = 1000L)!!
        assertTrue(conv.held)
        assertTrue(conv.approvalOpen)
        // Its card fits the notification, yet a connected app's request is approved only on its card.
        assertTrue(ConversationModel.fitsNotification(ask))
        assertFalse(ask.approveOffered)
        assertFalse(conv.approveHere)
        // The question names the app and the target, then the exact words and facts.
        assertEquals("Let Claude send a note to Maya? hello Api key: …", conv.messages.single().text.replace("\u2068", "").replace("\u2069", ""))
        // No reply, no Approve: Deny, Open (Now, where its card is) and the invisible Mark as read.
        assertEquals(listOf(ConvActionKind.DENY, ConvActionKind.OPEN, ConvActionKind.MARK_READ), ConversationModel.actions(conv).map { it.kind })
        assertEquals("Don't send", ConversationModel.buttonWords(conv, false, "Deny"))
        // A stray Approve (an intent naming it) is never sent.
        assertEquals(AnswerPlan.NotShown, ConversationModel.answerPlan(conv, conv.sessionId, "held_1", approve = true))
        // The token denies it in the held call's own session.
        val body = (ConversationModel.answerPlan(conv, conv.sessionId, "held_1", approve = false) as AnswerPlan.Send).body
        assertEquals("held-held_1", body.sessionId)
        assertEquals("held_1", body.callId)
        assertEquals("tok_example", body.token)
        assertEquals("deny", body.action)
        // No conversation to open: Now ("/").
        assertEquals("/", ConversationModel.openPath(conv))
        assertTrue(ConversationModel.alerts(ask))
        // Redelivered: shown once.
        assertNull(ConversationModel.onReply(conv, ask, now = 1500L))
    }

    @Test
    fun aHeldCallsOutcomeReplacesTheQuestionQuietly() {
        val answered = ConversationModel.onAnswered(ConversationModel.onReply(null, pushFixture("held"), now = 1000L)!!, "Don't send", now = 2000L)
        val outcome = pushFixture("held_outcome")
        val conv = ConversationModel.onReply(answered, outcome, now = 3000L)!!
        assertFalse(conv.approvalOpen)
        assertEquals("Claude asked to send a note to Maya: you said no, so I didn't.", conv.messages.last().text.replace("\u2068", "").replace("\u2069", ""))
        assertEquals(listOf(ConvActionKind.MARK_READ), ConversationModel.actions(conv).map { it.kind })
        // The user answered (here or elsewhere): how it ended updates the notification without a sound.
        assertFalse(ConversationModel.alerts(outcome))
        // Nobody answered in time: that is news.
        assertTrue(ConversationModel.alerts(outcome.copy(status = "expired")))
        assertEquals("/", ConversationModel.openPath(conv))
    }

    // --- A card the notification can't show whole: Deny and Open, never Approve ---

    private fun heldWith(card: io.github.ronganam.dana.data.models.ApprovalWords) =
        pushFixture("held").copy(card = card)

    @Test
    fun aCardTooLongForTheNotificationOffersDenyAndOpenOnly() {
        val sixFacts = io.github.ronganam.dana.data.models.ApprovalWords(
            title = "Update the contact Gal", question = "Update the contact Gal?",
            facts = listOf(listOf("Name", "Gal"), listOf("Email", "g@example.org"), listOf("City", "Haifa"),
                listOf("Note", "Friend"), listOf("Birthday", "1 May"), listOf("Phone", "+1 555 0100")),
            yes = "Update", no = "Keep it", asker = "Claude", action = "Update the contact Gal",
        )
        val conv = ConversationModel.onReply(null, heldWith(sixFacts), now = 1L)!!
        assertTrue(conv.approvalOpen)
        assertFalse(ConversationModel.fitsNotification(heldWith(sixFacts)))
        assertFalse(conv.approveHere)
        assertEquals(listOf(ConvActionKind.DENY, ConvActionKind.OPEN, ConvActionKind.MARK_READ), ConversationModel.actions(conv).map { it.kind })
        val open = ConversationModel.actions(conv).first { it.kind == ConvActionKind.OPEN }
        assertTrue(open.showsUserInterface)
        assertEquals("/", ConversationModel.openPath(conv))
        // A stray Approve for it is never sent.
        assertEquals(AnswerPlan.NotShown, ConversationModel.answerPlan(conv, conv.sessionId, conv.callId, approve = true))
        assertTrue(ConversationModel.answerPlan(conv, conv.sessionId, conv.callId, approve = false) is AnswerPlan.Send)

        // A long body: the same, for Dana's own approvals too (it keeps Reply).
        val long = io.github.ronganam.dana.data.models.ApprovalWords(title = "Send a WhatsApp to Maya", question = "Send it?",
            body = "word ".repeat(40), yes = "Send", no = "Don't send")
        val chat = ConversationModel.onReply(null, sampleReply(kind = "approval", callId = "call_3",
            actions = listOf("approve", "deny", "reply"), card = long), now = 1L)!!
        assertFalse(chat.approveHere)
        assertEquals(listOf(ConvActionKind.REPLY, ConvActionKind.DENY, ConvActionKind.OPEN, ConvActionKind.MARK_READ),
            ConversationModel.actions(chat).map { it.kind })
        // Many short lines count as lines.
        val lines = long.copy(body = "a\nb\nc\nd\ne")
        assertFalse(ConversationModel.fitsNotification(sampleReply(kind = "approval", callId = "c", actions = listOf("approve"), card = lines)))
        // Short with two facts: Approve stays.
        val short = long.copy(body = "On my way", facts = listOf(listOf("To", "Maya"), listOf("Chat", "Maya")))
        assertTrue(ConversationModel.fitsNotification(sampleReply(kind = "approval", callId = "c", actions = listOf("approve"), card = short)))
    }

    @Test
    fun approveNeverReachesTheWatch() {
        val conv = ConversationModel.onReply(null, sampleReply(kind = "approval", callId = "call_1",
            actions = listOf("approve", "deny", "reply")), now = 1000L)!!
        assertTrue(conv.approveHere)
        val onWatch = ConversationModel.actions(conv).filter { it.visible && it.onWatch }.map { it.kind }
        assertEquals(listOf(ConvActionKind.REPLY, ConvActionKind.DENY), onWatch)
    }

    // --- A connected app's request is approved only on its card ---

    @Test
    fun aConnectedAppsPromptOffersNoApproveHoweverShort() {
        val short = io.github.ronganam.dana.data.models.ApprovalWords(title = "Claude asks to send a WhatsApp to Maya",
            question = "Let Claude send a WhatsApp to Maya?", body = "On my way", yes = "Send", no = "Don't send",
            asker = "Claude", action = "Send a WhatsApp to Maya")
        // The server sends Deny only for it; the app's session takes no reply.
        val pushed = sampleReply(kind = "approval", callId = "call_9", actions = listOf("deny"), card = short)
        assertTrue(pushed.isApproval)
        assertFalse(pushed.approveOffered)
        val conv = ConversationModel.onReply(null, pushed, now = 1L)!!
        assertTrue(conv.approvalOpen)
        assertFalse(conv.approveHere)
        assertFalse(ConversationModel.actions(conv).any { it.kind == ConvActionKind.APPROVE })
        assertTrue(ConversationModel.actions(conv).any { it.kind == ConvActionKind.OPEN })
        assertEquals(AnswerPlan.NotShown, ConversationModel.answerPlan(conv, conv.sessionId, "call_9", approve = true))
        // Attack: a push that still lists approve for a card saying an app asks offers none either.
        val forged = ConversationModel.onReply(null, pushed.copy(actions = listOf("approve", "deny")), now = 1L)!!
        assertFalse(forged.approveHere)
        // Dana's own short approval keeps its Approve (unchanged).
        val own = ConversationModel.onReply(null, sampleReply(kind = "approval", callId = "call_8",
            actions = listOf("approve", "deny", "reply"), card = short.copy(asker = "", action = "")), now = 1L)!!
        assertTrue(own.approveHere)
    }

    @Test
    fun anOldServersHeldPushWithApproveStillOffersNone() {
        // A held call pushed by a server from before this rule (approve listed): no Approve on this build.
        val old = pushFixture("held").copy(actions = listOf("approve", "deny"))
        assertFalse(old.approveOffered)
        assertFalse(ConversationModel.onReply(null, old, now = 1L)!!.approveHere)
    }

    @Test
    fun aStaleApproveEndsAsAlreadyAnsweredNeverAnApproval() {
        val ask = ConversationModel.onReply(null, pushFixture("held"), now = 1000L)!!
        assertTrue(ConversationModel.answerPlan(ask, ask.sessionId, "held_1", approve = false) is AnswerPlan.Send)
        // The outcome push (answered elsewhere, or expired) replaced the question.
        val ended = ConversationModel.onReply(ask, pushFixture("held_outcome").copy(status = "expired"), now = 2000L)!!
        assertEquals(AnswerPlan.Gone(held = true), ConversationModel.answerPlan(ended, ended.sessionId, "held_1", approve = true))
        // Swiped away and forgotten: the same.
        assertEquals(AnswerPlan.Gone(held = true), ConversationModel.answerPlan(null, "held-held_1", "held_1", approve = true))
        // Answered here already.
        val answered = ConversationModel.onAnswered(ask, "Send", now = 1500L)
        assertEquals(AnswerPlan.Gone(held = true), ConversationModel.answerPlan(answered, answered.sessionId, "held_1", approve = true))
        // A newer approval took the notification's place: the old button never approves it.
        val first = ConversationModel.onReply(null, sampleReply(kind = "approval", callId = "call_1", messageId = "m1",
            actions = listOf("approve", "deny", "reply")), now = 1L)!!
        val second = ConversationModel.onReply(first, sampleReply(kind = "approval", callId = "call_2", messageId = "m2",
            actions = listOf("approve", "deny", "reply")), now = 2L)!!
        assertEquals(AnswerPlan.Gone(held = false), ConversationModel.answerPlan(second, "main", "call_1", approve = true))
        val send = ConversationModel.answerPlan(second, "main", "call_2", approve = true) as AnswerPlan.Send
        assertEquals("call_2", send.body.callId)
    }
}
