package io.github.ronganam.dana.ui.components.assistant

import androidx.compose.foundation.Image
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.outlined.CropFree
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.remember
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.asImageBitmap
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.unit.dp
import androidx.core.net.toUri
import io.github.ronganam.dana.data.screen.ScreenShare
import io.github.ronganam.dana.data.screen.ScreenShare.Availability
import io.github.ronganam.dana.data.screen.ScreenShare.Missing
import io.github.ronganam.dana.data.screen.ScreenShot
import io.github.ronganam.dana.ui.screens.chat.ContextPill
import io.github.ronganam.dana.ui.screens.common.isolatedParts
import io.github.ronganam.dana.ui.theme.circuitColors

/**
 * The power-button sheet's screen, as the context pill above the ask field
 * (the same pill as the app's "On screen · …"). Included: "On screen ·
 * WhatsApp" with a small thumbnail and ✕ to leave it out, and what is
 * missing in one quiet line under it. Offered but off: "Add the screen" (a
 * tap includes it). Not available: "No screen", a tap says why in one line
 * with the fix when there is one. Nothing when there is no screen to offer.
 */
@Composable
internal fun ScreenPill(
    state: ScreenShare<ScreenShot>,
    onTap: () -> Unit,
    onRemove: () -> Unit,
    onOpenSettings: () -> Unit,
    modifier: Modifier = Modifier
) {
    val c = circuitColors
    val availability = state.availability
    if (availability == Availability.HIDDEN) return
    val usable = availability == Availability.READY || availability == Availability.PENDING
    Column(modifier) {
        when {
            state.on && usable -> {
                val screen = state.screen
                val where = remember(screen) {
                    val host = screen?.url?.let { runCatching { it.toUri().host }.getOrNull() }?.removePrefix("www.")
                    listOfNotNull(screen?.app ?: screen?.packageName, host ?: screen?.title)
                        .filter { it.isNotBlank() }.distinct().joinToString(" · ")
                }
                val shot = state.shot
                ContextPill(
                    label = "On screen",
                    title = if (availability == Availability.PENDING) "capturing…" else isolatedParts(where),
                    onDrop = onRemove,
                    dropLabel = "Leave the screen out",
                    leading = shot?.let { s ->
                        {
                            val image = remember(s) { s.thumb.asImageBitmap() }
                            Image(
                                bitmap = image,
                                contentDescription = "The screen that goes with the message",
                                contentScale = ContentScale.Crop,
                                modifier = Modifier.height(28.dp).width(20.dp).clip(RoundedCornerShape(6.dp))
                            )
                        }
                    }
                )
                val missing = when (state.missing) {
                    Missing.SCREENSHOT_OFF_IN_SETTINGS -> "Text only: screenshots are off in the assistant settings"
                    Missing.SCREENSHOT_BLOCKED -> "Text only: this app blocks screenshots"
                    Missing.TEXT -> "Screenshot only: no text from this app"
                    Missing.NOTHING -> null
                }
                if (missing != null) Row(Modifier.padding(start = 14.dp, top = 2.dp), verticalAlignment = Alignment.CenterVertically) {
                    Text(missing, style = MaterialTheme.typography.bodySmall, color = c.mute, maxLines = 2, modifier = Modifier.weight(1f, fill = false))
                    if (state.missing == Missing.SCREENSHOT_OFF_IN_SETTINGS) TextButton(onClick = onOpenSettings) { Text("Settings", color = c.accent) }
                }
            }
            usable -> ContextPill(
                label = "Add the screen",
                title = "",
                onDrop = null,
                onClick = onTap,
                leading = { Icon(Icons.Outlined.CropFree, contentDescription = null, tint = c.inkSoft, modifier = Modifier.padding(start = 6.dp).size(18.dp)) }
            )
            else -> {
                ContextPill(label = "No screen", title = "", onDrop = null, onClick = onTap)
                if (state.explaining) Row(Modifier.padding(start = 14.dp, top = 2.dp), verticalAlignment = Alignment.CenterVertically) {
                    Text(
                        if (availability == Availability.OFF_IN_SETTINGS) "Screen sharing is off in the assistant settings."
                        else "This app doesn't let assistants see its screen.",
                        style = MaterialTheme.typography.bodySmall,
                        color = c.inkSoft,
                        maxLines = 2,
                        modifier = Modifier.weight(1f, fill = false)
                    )
                    if (availability == Availability.OFF_IN_SETTINGS) TextButton(onClick = onOpenSettings) { Text("Turn on", color = c.accent) }
                }
            }
        }
    }
}
