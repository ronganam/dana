package io.github.ronganam.dana.ui.components.assistant

import android.app.KeyguardManager
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.widthIn
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.remember
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.text.style.TextDirection
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import io.github.ronganam.dana.ui.screens.common.isolatedParts
import io.github.ronganam.dana.ui.screens.day.DayModel
import io.github.ronganam.dana.ui.theme.circuitColors
import io.github.ronganam.dana.ui.viewmodels.NowController
import java.time.LocalTime

/** The last answer kept from an earlier opening is shown this long; an older one could tell yesterday's day. */
private const val FRESH_MS = 30 * 60 * 1000L

/**
 * The short Now block of the power-button sheet (server docs/day.md): what
 * needs the owner, else what Dana suggests first (a tap opens it), what is
 * happening, the next two things; a tap opens the Day. Nothing on a locked phone, and nothing before there is a recent answer.
 */
@Composable
internal fun AssistantNow(controller: NowController, onOpen: (route: String) -> Unit, modifier: Modifier = Modifier) {
    val payload by controller.payload.collectAsState()
    val updatedAt by controller.updatedAt.collectAsState()
    val context = LocalContext.current
    val locked = remember { context.getSystemService(KeyguardManager::class.java)?.isKeyguardLocked == true }
    val hidden by controller.hidden.collectAsState()
    val block = remember(payload, updatedAt, hidden) {
        payload?.takeIf { System.currentTimeMillis() - (updatedAt ?: 0) < FRESH_MS }?.let { p ->
            val line = DayModel.line(p, LocalTime.now())
            val items = p.items.filter { it.id !in hidden }
            DayModel.sheet(line, DayModel.needs(line, DayModel.cards(line, emptyList(), items, p.quiet), hidden))
        }
    }
    if (block != null && !locked) SheetNowBlock(block, onOpen, modifier)
}

@Composable
internal fun SheetNowBlock(block: DayModel.SheetNow, onOpen: (route: String) -> Unit, modifier: Modifier = Modifier) {
    val c = circuitColors
    Column(
        modifier
            .fillMaxWidth()
            .clip(RoundedCornerShape(24.dp))
            .background(MaterialTheme.colorScheme.surfaceContainerHigh)
            .clickable(role = Role.Button, onClickLabel = "Open the day", onClick = { onOpen("now") })
            .padding(horizontal = 16.dp, vertical = 10.dp)
    ) {
        if (block.quiet) Line("Nothing needs you right now.", "", c.inkSoft)
        block.asks.forEachIndexed { i, title ->
            Line(title, if (i == 0) "Needs you" else "", c.warm)
        }
        if (block.moreAsks > 0) Line(if (block.moreAsks == 1) "1 more needs you" else "${block.moreAsks} more need you", "", c.warm)
        block.idea?.let { idea ->
            Line(idea.title, "Dana suggests", c.accent, Modifier.clickable(role = Role.Button, onClickLabel = "Open the idea") { onOpen("ideas/${idea.id}") })
        }
        block.happening?.let { Line(it.title, it.note.orEmpty().ifEmpty { "Now" }, c.accent) }
        block.ahead.forEach { g -> Line(g.title, g.moment ?: g.at, c.inkSoft) }
    }
}

/** One thing in its own direction, and its when at the end. */
@Composable
private fun Line(title: String, end: String, endColor: Color, modifier: Modifier = Modifier) {
    Row(modifier.fillMaxWidth().heightIn(min = 36.dp), verticalAlignment = Alignment.CenterVertically) {
        Text(
            title,
            style = MaterialTheme.typography.bodyLarge.copy(textDirection = TextDirection.Content, textAlign = TextAlign.Left),
            color = MaterialTheme.colorScheme.onSurface, maxLines = 1, overflow = TextOverflow.Ellipsis, modifier = Modifier.weight(1f)
        )
        if (end.isNotEmpty()) Text(
            isolatedParts(end), style = MaterialTheme.typography.bodyMedium, color = endColor, maxLines = 1, overflow = TextOverflow.Ellipsis,
            textAlign = TextAlign.End, modifier = Modifier.padding(start = 12.dp).widthIn(max = 180.dp)
        )
    }
}
