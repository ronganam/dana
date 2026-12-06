package io.github.ronganam.dana.ui.screens.chat

import java.time.LocalTime

/**
 * What to try in an empty conversation (the thread, the power-button sheet
 * when idle). A [Send] goes as is; a [Draft] fills the ask bar for the rest
 * ("Remind me …").
 */
sealed class Suggestion(val label: String) {
    class Send(label: String, val text: String = label) : Suggestion(label)
    class Draft(label: String, val prefix: String) : Suggestion(label)
}

object Suggestions {
    /**
     * Contextual, never more than three: the day's question for the hour
     * (today's plan in the morning, what's next in the day, tomorrow in the
     * evening), the lights only when Home Assistant is connected, a reminder.
     */
    fun of(now: LocalTime, addons: Set<String>): List<Suggestion> = buildList {
        val h = now.hour
        add(
            when {
                h in 5..10 -> Suggestion.Send("What's on today?")
                h in 11..17 -> Suggestion.Send("What's next today?")
                else -> Suggestion.Send("What's on tomorrow?")
            }
        )
        if ("homeassistant" in addons) add(Suggestion.Send("Turn off the lights"))
        add(Suggestion.Draft("Remind me…", "Remind me "))
    }
}


