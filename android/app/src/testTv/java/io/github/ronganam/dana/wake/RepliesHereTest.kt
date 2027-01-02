package io.github.ronganam.dana.wake

import io.github.ronganam.dana.data.models.ChatMessage
import org.junit.Assert.assertEquals
import org.junit.Test

/** What the TV and the tablet read out loud. */
class RepliesHereTest {
    private fun said(text: String, device: String) = ChatMessage(sender = "You", message = text, isUser = true, device = device)
    private fun reply(text: String) = ChatMessage(sender = "Assistant", message = text, isUser = false)
    private val before = listOf(said("Lights on", "tv"), reply("Done."))

    private fun spoken(messages: List<ChatMessage>) = RepliesHere("tv", before).of(messages).map { it.message }

    @Test fun whatThePhoneAskedIsNotReadOut() {
        val phone = before + said("What did the doctor write?", "phone") + reply("The results are in.")
        assertEquals(emptyList<String>(), spoken(phone))
        // Nor when it arrives before or after the turn made here.
        assertEquals(listOf("It is nine."), spoken(phone + said("What time is it?", "tv") + reply("It is nine.")))
        assertEquals(listOf("It is nine."), spoken(before + said("What time is it?", "tv") + reply("It is nine.") +
            said("And the doctor?", "phone") + reply("The results are in.")))
    }

    @Test fun theSameWordsSaidAgainAreAnswered() =
        assertEquals(listOf("Done."), spoken(before + said("Lights on", "tv") + reply("Done.")))

    @Test fun afterTheConversationIsClearedRepliesAreReadAgain() {
        val here = RepliesHere("tv", before)
        assertEquals(emptyList<ChatMessage>(), here.of(emptyList()))
        assertEquals(listOf("Done."), here.of(listOf(said("Lights off", "tv"), reply("Done."))).map { it.message })
    }

    @Test fun everyReplyOfTheTurnIsRead() =
        assertEquals(listOf("Looking.", "Found it."), spoken(before + said("Find it", "tv") + reply("Looking.") + reply("Found it.")))
}
