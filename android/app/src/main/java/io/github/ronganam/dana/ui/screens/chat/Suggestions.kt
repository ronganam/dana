package io.github.ronganam.dana.ui.screens.chat

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.heightIn
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.ui.Modifier
import androidx.compose.ui.unit.dp
import io.github.ronganam.dana.ui.theme.circuitColors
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

/**
 * The suggestions as full-width outlined buttons (one tap each; the ask bar
 * keeps the one filled action). [onPick] sends or drafts.
 */
@Composable
fun SuggestionButtons(items: List<Suggestion>, onPick: (Suggestion) -> Unit, modifier: Modifier = Modifier) {
    val c = circuitColors
    Column(modifier.fillMaxWidth(), verticalArrangement = Arrangement.spacedBy(8.dp)) {
        items.forEach { s ->
            OutlinedButton(onClick = { onPick(s) }, modifier = Modifier.fillMaxWidth().heightIn(min = 48.dp)) {
                Text(s.label, style = MaterialTheme.typography.labelLarge, color = c.ink, modifier = Modifier.fillMaxWidth())
            }
        }
    }
}
