package io.github.ronganam.dana.connector

import io.github.ronganam.dana.data.chat.ApprovalReading
import io.github.ronganam.dana.data.chat.ApprovalReading.Drawn
import io.github.ronganam.dana.data.chat.approvalView
import io.github.ronganam.dana.data.models.ApprovalWords
import io.github.ronganam.dana.data.network.ChatApi
import io.github.ronganam.dana.data.network.RunAction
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
        // Nothing writes the field by hand: only Read.into does.
        val byHand = files.filter { f -> Regex("""put\(\s*"read"""").containsMatchIn(f.readText()) }.map { it.name }
        assertEquals(emptyList<String>(), byHand)
        // The screens that are not the card answer a held call with its no only.
        val notTheCard = files.filter { it.name in setOf("WatchLiveBridge.kt", "CarNowScreen.kt", "ConversationReceiver.kt", "WearMessageListenerService.kt", "CarAskEngine.kt") }
        assertEquals(5, notTheCard.size)
        notTheCard.forEach { f -> assertFalse("${f.name} approves a held call", f.readText().contains("held.approve(")) }
    }
}
