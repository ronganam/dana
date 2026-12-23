package io.github.ronganam.dana.connector

import io.github.ronganam.dana.data.chat.ApprovalReading
import io.github.ronganam.dana.data.chat.ApprovalReading.Drawn
import io.github.ronganam.dana.data.chat.approvalView
import io.github.ronganam.dana.data.models.ApprovalWords
import io.github.ronganam.dana.data.models.SelectionOption
import io.github.ronganam.dana.data.models.SelectionRequest
import io.github.ronganam.dana.data.network.AnswerRefusedException
import io.github.ronganam.dana.data.network.ChatApi
import io.github.ronganam.dana.data.network.RunAction
import io.github.ronganam.dana.data.wear.WearMessageListenerService
import kotlinx.serialization.json.boolean
import kotlinx.serialization.json.jsonPrimitive
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test
import java.io.File

/**
 * An approve says the card was read (`"read": true`) only with the card's proof
 * ([ApprovalReading.Read]), and only the card makes one: a screen that is not the card (the car,
 * the watch bridge, a notification) cannot approve a connected app's request.
 */
class ReadProofTest {
    @Test fun aChatSessionsApprovalAConnectedAppAsksForOffersNoYesOnTheWatch() {
        // The server's session state (sessions_api._with_card → scope.pending_card) and the run's approval_required
        // event name the app on the card: the watch bridge marks it so the watch shows who asks, its no and Open on
        // phone, never its yes (the server refuses that approve from the watch too: card_only).
        val card = """{"title": "\u2068Helper\u2069 asks to send a note", "question": "Let \u2068Helper\u2069 send a note?",
            "body": "hi", "yes": "Send", "no": "Don't send", "asker": "Helper", "action": "Send a note"}"""
        val state = ChatApi.parseState("""{"status": "waiting_approval", "pending_approval": {"status": "pending_approval",
            "tool_name": "send_note", "tool_args": {"text": "hi"}, "tool_call_id": "c1", "card": $card}}""")
        val pending = state.pendingApproval!!
        assertTrue(pending.card!!.byApp)
        val prompt = WearMessageListenerService.approvalFor(pending.toolName.orEmpty(), pending.toolCallId, pending.card)
        assertEquals("Helper", prompt.asker)
        assertTrue("an older watch, which knows no asker, still offers only the no", prompt.cut)
        val event = ChatApi.parseEvent("""{"type": "approval_required", "id": "c1", "name": "send_note", "args": {"text": "hi"}, "card": $card}""")!!
        assertEquals("Helper", WearMessageListenerService.approvalFor(event.name, event.id, event.card).asker)
        // Dana's own short card: the watch offers its yes, as before.
        val own = WearMessageListenerService.approvalFor("send_note", "c2", ApprovalWords(title = "Send a note", body = "hi", yes = "Send"))
        assertEquals("", own.asker)
        assertFalse(own.cut)
    }

    private val long = approvalView("", "", ApprovalWords(
        title = "Claude asks to send an email to Robin", question = "Let Claude send an email to Robin?",
        body = (1..14).joinToString("\n") { "Line $it" }, facts = (1..6).map { listOf("Field $it", "Value $it") },
        yes = "Send", no = "Don't send", asker = "Claude",
    ), "")

    @Test fun theProofFollowsTheCardsRule() {
        // Six facts, five drawn closed: no proof until the card is opened.
        assertNull(ApprovalReading.Read.of(long, Drawn(), measured = true, opened = false))
        assertNull(ApprovalReading.Read.of(long, Drawn(), measured = false, opened = false))
        val read = ApprovalReading.Read.of(long, Drawn(), measured = true, opened = true)
        assertNotNull(read)
        assertEquals(long, read!!.view)
    }

    @Test fun onlyAnApproveWithTheProofSaysRead() {
        val read = ApprovalReading.Read.of(long, Drawn(), measured = true, opened = true)!!
        val approve = RunAction("connector-1", "approve", device = "phone", toolCallId = "c1")
        assertTrue(ChatApi.actBody(approve, read).getValue("read").jsonPrimitive.boolean)
        assertEquals("approve", ChatApi.actBody(approve, read).getValue("action").jsonPrimitive.content)
        assertFalse("read" in ChatApi.actBody(approve, null))
        assertFalse("read" in ChatApi.actBody(approve.copy(action = "deny"), read))
    }

    private val pick = SelectionRequest("Which list?", listOf(SelectionOption("Groceries", "g"), SelectionOption("Hardware", "h")), asker = "Claude")

    @Test fun aPicksProofComesOnlyFromACardThatDrewItWhole() {
        assertNotNull(ApprovalReading.Picked.of(pick, listOf(1)))
        // An empty pick is a cancel: no proof (it needs none). An option not there, twice, or two in a single pick: none.
        assertNull(ApprovalReading.Picked.of(pick, emptyList()))
        assertNull(ApprovalReading.Picked.of(pick, listOf(2)))
        assertNull(ApprovalReading.Picked.of(pick, listOf(-1)))
        assertNull(ApprovalReading.Picked.of(pick, listOf(0, 1)))
        assertNotNull(ApprovalReading.Picked.of(pick.copy(multiple = true), listOf(0, 1)))
        assertNull(ApprovalReading.Picked.of(pick.copy(multiple = true), listOf(1, 1)))
        // A card that drew fewer options than the pick has (the TV's panel) makes none, whatever was picked.
        assertNull(ApprovalReading.Picked.of(pick, listOf(0), drawn = 1))
    }

    @Test fun onlyAPickWithItsOwnProofSaysRead() {
        val picked = ApprovalReading.Picked.of(pick, listOf(1))!!
        val select = RunAction("watch-1", "select", device = "phone", selection = listOf(1))
        val body = ChatApi.actBody(select, picked)
        assertTrue(body.getValue("read").jsonPrimitive.boolean)
        assertEquals("select", body.getValue("action").jsonPrimitive.content)
        assertFalse("read" in ChatApi.actBody(select, null))
        // The proof of one pick says nothing of another, of a cancel, or of an approve; an approve's says nothing of a pick.
        assertFalse("read" in ChatApi.actBody(select.copy(selection = listOf(0)), picked))
        assertFalse("read" in ChatApi.actBody(select.copy(selection = emptyList()), picked))
        assertFalse("read" in ChatApi.actBody(select.copy(action = "approve", selection = null), picked))
        assertFalse("read" in ChatApi.actBody(select.copy(action = "extend_iterations", selection = null), picked))
        val read = ApprovalReading.Read.of(long, Drawn(), measured = true, opened = true)!!
        assertFalse("read" in ChatApi.actBody(select, read))
    }

    @Test fun theServersRefusalsAreSaidInItsWords() {
        val readFirst = AnswerRefusedException.of(409, """{"error": "read_first", "message": "Open this request in Dana and read all of it before you approve it.", "detail": "x"}""")
        assertEquals(AnswerRefusedException.READ_FIRST, readFirst?.reason)
        assertEquals("Open this request in Dana and read all of it before you approve it.", readFirst?.sentence)
        assertEquals(AnswerRefusedException.CARD_ONLY, AnswerRefusedException.of(403, """{"error": "card_only", "message": "A connected app asks for this."}""")?.reason)
        assertEquals(AnswerRefusedException.NOT_OFFERED, AnswerRefusedException.of(403, """{"error": "not_offered", "message": "No more steps."}""")?.reason)
        // A busy session's 409 and other errors stay what they were.
        assertEquals(AnswerRefusedException.ANSWERED, AnswerRefusedException.of(409, """{"error": "answered", "message": "That was already answered."}""")?.reason)
        assertNull(AnswerRefusedException.of(409, """{"error": "session_busy", "active_run": {"run_id": "r1"}}"""))
        assertNull(AnswerRefusedException.of(500, """{"error": "card_only"}"""))
    }

    /** The app's own sources (every flavor), tests left out. */
    private fun sources(): List<File> = File("src").listFiles().orEmpty()
        .filter { it.isDirectory && !it.name.startsWith("test") }
        .flatMap { dir -> dir.walkTopDown().filter { it.isFile && it.extension == "kt" }.toList() }

    @Test fun onlyTheCardMakesTheProof() {
        val files = sources()
        assertTrue("the app's sources were found", files.size > 100)
        // Read's constructor is private to it; its one maker is called by the phone's card (ToolCards'
        // ApprovalCardView) and the TV's (TvApprovalReading, under the TV's ApprovalRow), nowhere else.
        val allowed = setOf("ToolCards.kt", "TvApprovalReading.kt")
        val makers = files.filter { f -> Regex("""Read\.of\(""").containsMatchIn(f.readText()) }.map { it.name }.toSet()
        assertEquals(allowed, makers)
        // A pick's proof: made by the pick cards only (the chat's, the overlay's and the incoming-call card's
        // SelectionCard, the TV's SelectionRows), nowhere else (not the watch bridge, the car, a notification).
        val pickMakers = files.filter { f -> Regex("""Picked\.of\(""").containsMatchIn(f.readText()) }.map { it.name }.toSet()
        assertEquals(setOf("SelectionCard.kt", "TvAssistantOverlay.kt"), pickMakers)
        // Nothing writes the field by hand: only Proof.into does.
        val byHand = files.filter { f -> Regex("""put\(\s*"read"""").containsMatchIn(f.readText()) }.map { it.name }
        assertEquals(emptyList<String>(), byHand)
        // The screens that are not the card answer a held call with its no only.
        val notTheCard = files.filter { it.name in setOf("WatchLiveBridge.kt", "CarRootScreen.kt", "ConversationReceiver.kt", "WearMessageListenerService.kt", "CarTalk.kt") }
        assertEquals(5, notTheCard.size)
        notTheCard.forEach { f -> assertFalse("${f.name} approves a held call", f.readText().contains("held.approve(")) }
    }
}
