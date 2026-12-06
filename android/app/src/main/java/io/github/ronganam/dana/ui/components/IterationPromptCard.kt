package io.github.ronganam.dana.ui.components

import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.layout.widthIn
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextDirection
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import io.github.ronganam.dana.ui.theme.circuitColors

/**
 * Shown when a run hit its iteration budget and paused: it needs you, so it
 * sits on the warm surface like an approval. One plain question, what Dana
 * got through so far, then the filled "More steps" and the text "Stop here".
 *
 * The user decides whether to grant more steps or stop here — there is no
 * automatic retry, because the common cause is a request the assistant cannot
 * satisfy as phrased.
 */
@Composable
fun IterationPromptCard(
    summary: String,
    onExtend: () -> Unit,
    onStop: () -> Unit,
    modifier: Modifier = Modifier
) {
    val c = circuitColors
    Column(
        modifier
            .widthIn(max = 560.dp)
            .fillMaxWidth()
            .clip(RoundedCornerShape(20.dp))
            .background(c.warmSurface)
            .padding(start = 16.dp, end = 16.dp, top = 16.dp, bottom = 8.dp)
    ) {
        Text(
            "This is taking a lot of steps. Keep going?",
            style = MaterialTheme.typography.titleMedium.copy(fontWeight = FontWeight.SemiBold),
            color = c.ink
        )
        Text(
            summary.ifBlank { "Dana reached its step limit before finishing." },
            style = MaterialTheme.typography.bodyMedium.copy(textDirection = TextDirection.Content),
            color = c.inkSoft,
            maxLines = 6,
            overflow = TextOverflow.Ellipsis,
            modifier = Modifier.padding(top = 4.dp)
        )
        Row(Modifier.padding(top = 12.dp, bottom = 4.dp), verticalAlignment = Alignment.CenterVertically) {
            Box(
                Modifier
                    .heightIn(min = 48.dp)
                    .clip(RoundedCornerShape(24.dp))
                    .background(accentFill())
                    .clickable(role = Role.Button, onClick = onExtend)
                    .padding(horizontal = 24.dp, vertical = 12.dp),
                contentAlignment = Alignment.Center
            ) { Text("More steps", style = MaterialTheme.typography.titleMedium, color = c.onAccentFilled, maxLines = 1) }
            Spacer(Modifier.width(8.dp))
            Box(
                Modifier
                    .heightIn(min = 48.dp)
                    .clip(RoundedCornerShape(24.dp))
                    .clickable(role = Role.Button, onClick = onStop)
                    .padding(horizontal = 12.dp, vertical = 12.dp),
                contentAlignment = Alignment.Center
            ) { Text("Stop here", style = MaterialTheme.typography.titleMedium, color = c.inkSoft, maxLines = 1) }
        }
    }
}
