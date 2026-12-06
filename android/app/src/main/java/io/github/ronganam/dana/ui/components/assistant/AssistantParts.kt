package io.github.ronganam.dana.ui.components.assistant

import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.ui.Modifier
import io.github.ronganam.dana.data.models.ChatMessage
import io.github.ronganam.dana.ui.screens.common.isolatedParts

/** In a message sent with the screen: "Screen · Chrome" (and "text only" without a screenshot). */
@Composable
internal fun ScreenCaption(msg: ChatMessage, modifier: Modifier = Modifier) {
    val parts = listOfNotNull("Screen", msg.screen.takeIf { it != "Screen" }, if (msg.images.isEmpty()) "text only" else null)
    Text(
        isolatedParts(parts.joinToString(" · ")),
        style = MaterialTheme.typography.labelMedium,
        color = MaterialTheme.colorScheme.onPrimaryContainer.copy(alpha = 0.8f),
        modifier = modifier
    )
}
