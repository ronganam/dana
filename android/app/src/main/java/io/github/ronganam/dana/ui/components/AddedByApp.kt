package io.github.ronganam.dana.ui.components

import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.ui.Modifier
import io.github.ronganam.dana.data.models.AppAuthorship

/**
 * One quiet secondary line under a row's title in its detail ("Added by Claude"): a connected app
 * wrote some of its text (server `added_by_app`; docs/connector.md, "Whose words"). Nothing when
 * the text is the user's own; never a chip or a badge, and not in lists.
 */
@Composable
fun AddedByApp(app: String?, modifier: Modifier = Modifier) {
    val line = AppAuthorship.line(app) ?: return
    Text(line, style = MaterialTheme.typography.bodyMedium, color = MaterialTheme.colorScheme.onSurfaceVariant, modifier = modifier)
}
