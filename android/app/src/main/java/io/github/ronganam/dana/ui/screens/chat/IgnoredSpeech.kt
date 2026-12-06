package io.github.ronganam.dana.ui.screens.chat

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.unit.dp
import io.github.ronganam.dana.ui.theme.circuitColors

/**
 * Under Dana's plain line saying a run failed ("Dana couldn't finish that."):
 * sends the last thing said again. The thread and the power-button sheet use it.
 */
@Composable
fun TryAgainButton(onClick: () -> Unit, modifier: Modifier = Modifier) {
    TextButton(onClick = onClick, modifier = modifier.heightIn(min = 48.dp)) {
        Text("Try again", style = MaterialTheme.typography.labelLarge, color = circuitColors.accent)
    }
}

/** How much a user bubble the speech check doubted is faded (it never ran). */
val IGNORED_ALPHA: Float
    @Composable @androidx.compose.runtime.ReadOnlyComposable
    get() = if (isLightSurface()) 0.65f else 0.5f

/**
 * Under a spoken message the server judged not meant for Dana (the TV, a
 * conversation in the room): it says nothing ran, and offers one action,
 * Run it anyway. Sits at the end, under the user's (faded) bubble. The
 * app's thread, the power-button sheet and the kiosk use it.
 */
@Composable
fun IgnoredNote(onRunAnyway: () -> Unit, modifier: Modifier = Modifier) {
    val c = circuitColors
    Column(modifier.fillMaxWidth(), horizontalAlignment = Alignment.End, verticalArrangement = Arrangement.spacedBy(0.dp)) {
        Text(
            "Not run: it didn't sound meant for Dana",
            style = MaterialTheme.typography.bodySmall,
            color = c.mute,
            modifier = Modifier.padding(top = 4.dp, end = 4.dp)
        )
        TextButton(onClick = onRunAnyway, modifier = Modifier.heightIn(min = 44.dp)) {
            Text("Run it anyway", style = MaterialTheme.typography.labelLarge, color = c.accent)
        }
    }
}
