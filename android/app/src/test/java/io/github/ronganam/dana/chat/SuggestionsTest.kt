package io.github.ronganam.dana.chat

import io.github.ronganam.dana.ui.screens.chat.Suggestion
import io.github.ronganam.dana.ui.screens.chat.Suggestions
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test
import java.time.LocalTime

class SuggestionsTest {
    @Test
    fun theDaysQuestionFollowsTheHour() {
        assertEquals("What's on today?", Suggestions.of(LocalTime.of(7, 30), emptySet()).first().label)
        assertEquals("What's next today?", Suggestions.of(LocalTime.of(14, 0), emptySet()).first().label)
        assertEquals("What's on tomorrow?", Suggestions.of(LocalTime.of(20, 0), emptySet()).first().label)
        assertEquals("What's on tomorrow?", Suggestions.of(LocalTime.of(1, 0), emptySet()).first().label)
    }

    @Test
    fun theLightsOnlyWithHomeAssistant() {
        assertEquals(listOf("What's next today?", "Remind me…"), Suggestions.of(LocalTime.NOON, setOf("money")).map { it.label })
        val withHa = Suggestions.of(LocalTime.NOON, setOf("homeassistant"))
        assertEquals(listOf("What's next today?", "Turn off the lights", "Remind me…"), withHa.map { it.label })
        // A reminder needs the rest of the sentence: it fills the ask bar, it does not send.
        val draft = withHa.last()
        assertTrue(draft is Suggestion.Draft)
        assertEquals("Remind me ", (draft as Suggestion.Draft).prefix)
    }
}
