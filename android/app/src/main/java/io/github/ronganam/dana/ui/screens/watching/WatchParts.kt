package io.github.ronganam.dana.ui.screens.watching

import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.BasicTextField
import androidx.compose.foundation.text.KeyboardActions
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.outlined.Chat
import androidx.compose.material.icons.automirrored.outlined.KeyboardArrowRight
import androidx.compose.material.icons.outlined.AccountBalanceWallet
import androidx.compose.material.icons.outlined.Add
import androidx.compose.material.icons.outlined.Call
import androidx.compose.material.icons.outlined.DirectionsCar
import androidx.compose.material.icons.outlined.Email
import androidx.compose.material.icons.outlined.Home
import androidx.compose.material.icons.outlined.Language
import androidx.compose.material.icons.outlined.Notifications
import androidx.compose.material.icons.outlined.Place
import androidx.compose.material.icons.outlined.Schedule
import androidx.compose.material.icons.outlined.TaskAlt
import androidx.compose.material.icons.outlined.Train
import androidx.compose.material.icons.outlined.WbSunny
import androidx.compose.material3.Button
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Switch
import androidx.compose.material3.SwitchDefaults
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.draw.drawBehind
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.SolidColor
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.ImeAction
import androidx.compose.ui.text.style.TextDirection
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import io.github.ronganam.dana.data.watches.SourceKind
import io.github.ronganam.dana.data.watches.Watch
import io.github.ronganam.dana.data.watches.WatchRun
import io.github.ronganam.dana.data.watches.sourceKind
import io.github.ronganam.dana.ui.components.ContentTitle
import io.github.ronganam.dana.ui.theme.Hue
import io.github.ronganam.dana.ui.theme.circuitColors
import io.github.ronganam.dana.ui.theme.hues

/** The glyph of what a watch listens to. */
fun SourceKind.icon(): ImageVector = when (this) {
    SourceKind.Message -> Icons.AutoMirrored.Outlined.Chat
    SourceKind.Email -> Icons.Outlined.Email
    SourceKind.Notification -> Icons.Outlined.Notifications
    SourceKind.Place -> Icons.Outlined.Place
    SourceKind.Car -> Icons.Outlined.DirectionsCar
    SourceKind.Train -> Icons.Outlined.Train
    SourceKind.Money -> Icons.Outlined.AccountBalanceWallet
    SourceKind.Time -> Icons.Outlined.Schedule
    SourceKind.Task -> Icons.Outlined.TaskAlt
    SourceKind.Call -> Icons.Outlined.Call
    SourceKind.Wake -> Icons.Outlined.WbSunny
    SourceKind.Home -> Icons.Outlined.Home
    SourceKind.Page -> Icons.Outlined.Language
}

/** The hue of a source, a kind the user learns: money sage, messages teal, times amber, home and places sky. */
fun SourceKind.hue(): Hue = when (this) {
    SourceKind.Money, SourceKind.Call -> Hue.SAGE
    SourceKind.Message, SourceKind.Notification, SourceKind.Email -> Hue.TEAL
    SourceKind.Time, SourceKind.Task, SourceKind.Wake, SourceKind.Car, SourceKind.Train -> Hue.AMBER
    SourceKind.Home, SourceKind.Place, SourceKind.Page -> Hue.SKY
}

/** A watch's source kind (its first event trigger, else its first). */
fun Watch.source(): SourceKind = sourceKind(parsed.triggers.firstOrNull { it.kind == "event" } ?: parsed.triggers.firstOrNull())

/** A 40dp tonal circle with a glyph in [hue]; muted when [quiet]. */
@Composable
fun ToneIcon(icon: ImageVector, hue: Hue, quiet: Boolean = false, size: androidx.compose.ui.unit.Dp = 40.dp) {
    val c = circuitColors
    Box(
        Modifier.size(size).clip(CircleShape).background(if (quiet) MaterialTheme.colorScheme.surfaceContainerHighest else hues.tint(hue)),
        contentAlignment = Alignment.Center
    ) {
        Icon(icon, contentDescription = null, tint = if (quiet) c.mute else hues.text(hue), modifier = Modifier.size(size * 0.5f))
    }
}

/**
 * A row of a place's group (docs/design.md: leading 40dp · title and one
 * supporting line · trailing one thing), 72dp tall. The text column keeps
 * one left edge; a Hebrew title reads right to left inside its line.
 * [selected]: the accent tint and a 3dp accent bar at the start.
 */
@Composable
fun PlaceRow(
    title: String,
    supporting: String?,
    modifier: Modifier = Modifier,
    leading: (@Composable () -> Unit)? = null,
    trailing: (@Composable () -> Unit)? = null,
    titleColor: Color = Color.Unspecified,
    supportingColor: Color = Color.Unspecified,
    titleLines: Int = 1,
    selected: Boolean = false,
    onClick: (() -> Unit)? = null,
) {
    val c = circuitColors
    val bar = c.accent
    Row(
        modifier
            .fillMaxWidth()
            .then(if (selected) Modifier.background(c.accent.copy(alpha = 0.12f)).drawBehind {
                val w = 3.dp.toPx()
                val x = if (layoutDirection == androidx.compose.ui.unit.LayoutDirection.Ltr) 0f else size.width - w
                drawRect(bar, Offset(x, 0f), androidx.compose.ui.geometry.Size(w, size.height))
            } else Modifier)
            .then(if (onClick != null) Modifier.clickable(onClick = onClick) else Modifier)
            .heightIn(min = 72.dp)
            .padding(start = 16.dp, end = if (trailing != null) 12.dp else 16.dp, top = 12.dp, bottom = 12.dp),
        verticalAlignment = Alignment.CenterVertically
    ) {
        if (leading != null) {
            leading()
            Spacer(Modifier.width(16.dp))
        }
        ContentTitle(
            title,
            Modifier.weight(1f),
            supporting = supporting,
            titleLines = titleLines,
            titleColor = if (titleColor == Color.Unspecified) c.ink else titleColor,
            supportingColor = if (supportingColor == Color.Unspecified) c.inkSoft else supportingColor,
        )
        if (trailing != null) {
            Spacer(Modifier.width(12.dp))
            trailing()
        }
    }
}

/** The on / paused switch of a watch, in the accent; labelled for screen readers. */
@Composable
fun WatchSwitch(on: Boolean, title: String, enabled: Boolean = true, onChange: (Boolean) -> Unit) {
    val c = circuitColors
    Switch(
        checked = on,
        onCheckedChange = onChange,
        enabled = enabled,
        colors = SwitchDefaults.colors(
            checkedTrackColor = c.accent, checkedThumbColor = MaterialTheme.colorScheme.onPrimary,
            uncheckedTrackColor = MaterialTheme.colorScheme.surfaceContainerHighest,
            uncheckedBorderColor = MaterialTheme.colorScheme.outline, uncheckedThumbColor = MaterialTheme.colorScheme.outline,
        ),
        modifier = Modifier.semantics { contentDescription = if (on) "Pause $title" else "Turn on $title" }
    )
}

/**
 * A one-line field on a tonal pill, with a leading + (or a spinner while
 * [busy]): Watching's "What should Dana watch for?". Enter sends.
 */
@Composable
fun WordsPill(
    text: String,
    onText: (String) -> Unit,
    placeholder: String,
    busy: Boolean,
    onSend: () -> Unit,
    modifier: Modifier = Modifier,
    leadingIcon: ImageVector = Icons.Outlined.Add,
    /** A text "Watch" button at the end once there are words (off when the caller has its own button). */
    showSend: Boolean = true,
) {
    val c = circuitColors
    Row(
        modifier
            .fillMaxWidth()
            .clip(RoundedCornerShape(28.dp))
            .background(MaterialTheme.colorScheme.surfaceContainerHigh)
            .heightIn(min = 56.dp)
            .padding(start = 16.dp, end = 8.dp),
        verticalAlignment = Alignment.CenterVertically
    ) {
        Box(Modifier.size(24.dp), contentAlignment = Alignment.Center) {
            if (busy) CircularProgressIndicator(Modifier.size(18.dp), strokeWidth = 2.dp, color = c.accent)
            else Icon(leadingIcon, contentDescription = null, tint = c.accent)
        }
        Spacer(Modifier.width(12.dp))
        Box(Modifier.weight(1f).padding(vertical = 14.dp)) {
            if (text.isEmpty()) Text(placeholder, style = MaterialTheme.typography.bodyLarge, color = c.mute, maxLines = 1, overflow = TextOverflow.Ellipsis)
            BasicTextField(
                value = text,
                onValueChange = onText,
                enabled = !busy,
                singleLine = true,
                textStyle = MaterialTheme.typography.bodyLarge.copy(color = c.ink, textDirection = TextDirection.Content),
                cursorBrush = SolidColor(c.accent),
                keyboardOptions = KeyboardOptions(imeAction = ImeAction.Send),
                keyboardActions = KeyboardActions(onSend = { if (text.isNotBlank()) onSend() }),
                modifier = Modifier.fillMaxWidth()
            )
        }
        if (showSend && text.isNotBlank() && !busy) TextButton(onClick = onSend, modifier = Modifier.heightIn(min = 48.dp)) {
            Text("Watch", style = MaterialTheme.typography.titleMedium, color = c.accent)
        }
    }
}

/**
 * What a waiting run wants to do, the words it would send, and the answer buttons (one filled). Its
 * yes here only when the run's activity offers it ([WatchRun.approveHere]); otherwise "Read and
 * answer" opens the card in the run's chat (read whole before its yes: a long card, or a connected
 * app's request), and the no stays.
 */
@Composable
fun RequestBlock(run: WatchRun, draft: String?, busy: Boolean, onApprove: () -> Unit, onDeny: () -> Unit, onOpenRun: () -> Unit, modifier: Modifier = Modifier) {
    val c = circuitColors
    Column(modifier) {
        Text(run.text, style = MaterialTheme.typography.titleMedium.copy(textDirection = TextDirection.Content), color = c.ink, maxLines = 4, overflow = TextOverflow.Ellipsis)
        if (draft != null) {
            Text(
                draft,
                style = MaterialTheme.typography.bodyLarge.copy(textDirection = TextDirection.Content),
                color = c.ink,
                maxLines = 6,
                overflow = TextOverflow.Ellipsis,
                modifier = Modifier
                    .padding(top = 12.dp)
                    .fillMaxWidth()
                    .clip(RoundedCornerShape(16.dp))
                    .background(c.warmSurfaceHigh)
                    .padding(16.dp)
            )
        }
        Row(Modifier.padding(top = 12.dp).fillMaxWidth(), verticalAlignment = Alignment.CenterVertically) {
            Button(
                onClick = if (run.approveHere) onApprove else onOpenRun, enabled = !busy,
                colors = ButtonDefaults.buttonColors(containerColor = c.accentFilled, contentColor = c.onAccentFilled),
                modifier = Modifier.heightIn(min = 48.dp)
            ) {
                Text(
                    if (run.approveHere) io.github.ronganam.dana.ui.screens.now.NowModel.approvalVerb(run.text) else "Read and answer",
                    style = MaterialTheme.typography.titleMedium, maxLines = 1
                )
            }
            Spacer(Modifier.width(8.dp))
            TextButton(onClick = onDeny, enabled = !busy, modifier = Modifier.heightIn(min = 48.dp)) {
                Text("Don't", style = MaterialTheme.typography.titleMedium, color = c.accent, maxLines = 1)
            }
            Spacer(Modifier.weight(1f))
            if (run.approveHere) TextButton(onClick = onOpenRun, modifier = Modifier.heightIn(min = 48.dp)) {
                Text("Open run", style = MaterialTheme.typography.titleMedium.copy(fontWeight = FontWeight.Medium), color = c.inkSoft, maxLines = 1)
                Icon(Icons.AutoMirrored.Outlined.KeyboardArrowRight, contentDescription = null, tint = c.inkSoft, modifier = Modifier.size(20.dp))
            }
        }
    }
}
