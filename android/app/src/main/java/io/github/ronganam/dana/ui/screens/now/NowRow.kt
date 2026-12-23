package io.github.ronganam.dana.ui.screens.now

import androidx.compose.foundation.ExperimentalFoundationApi
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.combinedClickable
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.BasicTextField
import androidx.compose.foundation.text.KeyboardActions
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.*
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.draw.drawBehind
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.SolidColor
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.semantics.heading
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.ImeAction
import androidx.compose.ui.text.input.KeyboardCapitalization
import androidx.compose.ui.text.style.TextDirection
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.dp
import io.github.ronganam.dana.data.models.NowAction
import io.github.ronganam.dana.data.models.NowItem
import io.github.ronganam.dana.data.notifications.PhoneNotificationActions
import io.github.ronganam.dana.ui.components.ContentTitle
import io.github.ronganam.dana.ui.theme.circuitColors
import io.github.ronganam.dana.ui.theme.hues

/*
 * The shared row (leading 40dp · title + one line · one trailing thing, 72dp),
 * what leads a card, and the buttons and the reply box the Day's cards use.
 */

internal val NOW_GUTTER = 16.dp

/** Everything a card can do; built once by the destination. */
class NowHandlers(
    /** Run an action (server or client) on a card. */
    val perform: (item: NowItem, action: NowAction, isPrimary: Boolean) -> Unit,
    /** A card's line tapped: open it in place, or close it. */
    val open: (NowItem) -> Unit,
    /** "Ask Dana about this". */
    val ask: (NowItem) -> Unit,
    /** Send a reply to a notification item through the shade. */
    val reply: (NowItem, String) -> Unit,
    val choice: (NowItem, key: String, index: Int) -> Unit,
    val check: (NowItem, key: String, index: Int) -> Unit,
    /** "Fewer like this": one card of this kind at a time (listed in Settings → Hidden cards, with Show all). */
    val fewer: (NowItem) -> Unit = {},
    val drafts: DraftHandlers = DraftHandlers()
)

/** Whether a kind is something that waits on the owner (warm lead). */
internal fun needsRing(item: NowItem): Boolean = item.kind in setOf("approval", "notification", "reminder", "job")

/** The leading slot of every Now row. */
internal val LEAD = 40.dp

/** A row's title is one line; with large text, where one line holds two or three words, two. */
@Composable
internal fun titleLines(): Int = if (LocalDensity.current.fontScale >= 1.3f) 2 else 1

/**
 * The shared row: [leading] in a 40dp slot, the title (16/500, one line) and
 * one supporting line (14, ink soft) on one left edge, [trailing] at the end.
 * 72dp at least, 16dp padding. [selected]: the accent tint with a 3dp bar at
 * the start (the item open in the stage beside the list).
 */
@OptIn(ExperimentalFoundationApi::class)
@Composable
internal fun NowRowLayout(
    title: String,
    modifier: Modifier = Modifier,
    supporting: String? = null,
    leading: (@Composable () -> Unit)? = null,
    trailing: (@Composable () -> Unit)? = null,
    titleColor: Color = Color.Unspecified,
    supportingColor: Color = Color.Unspecified,
    selected: Boolean = false,
    leadWidth: Dp = LEAD,
    onClickLabel: String? = null,
    onLongClick: (() -> Unit)? = null,
    /** A row of the day's Now block: 56dp, so what asks stays near the top. */
    dense: Boolean = false,
    /** The most lines of the title and of [supporting]. */
    lines: Int = 1,
    onClick: (() -> Unit)? = null
) {
    val c = circuitColors
    val accent = c.accent
    Row(
        modifier
            .fillMaxWidth()
            .then(if (selected) Modifier.background(hues.tint(accent)).drawBehind {
                drawLine(accent, Offset(1.5.dp.toPx(), 0f), Offset(1.5.dp.toPx(), size.height), 3.dp.toPx())
            } else Modifier)
            .then(
                if (onClick != null) Modifier.combinedClickable(onClickLabel = onClickLabel, onLongClick = onLongClick, onClick = onClick)
                else Modifier
            )
            .heightIn(min = if (dense) 56.dp else 72.dp)
            .padding(start = 16.dp, end = if (trailing != null) 12.dp else 16.dp, top = if (dense) 6.dp else 12.dp, bottom = if (dense) 6.dp else 12.dp),
        verticalAlignment = Alignment.CenterVertically
    ) {
        if (leading != null) {
            Box(Modifier.width(leadWidth).heightIn(min = LEAD), contentAlignment = if (leadWidth == LEAD) Alignment.Center else Alignment.CenterStart) { leading() }
            Spacer(Modifier.width(16.dp))
        }
        ContentTitle(
            title,
            Modifier.weight(1f),
            supporting = supporting?.takeIf { it.isNotBlank() },
            titleStyle = MaterialTheme.typography.titleMedium.copy(fontWeight = FontWeight.Medium),
            titleLines = maxOf(lines, titleLines()),
            supportingLines = lines,
            supportingStyle = MaterialTheme.typography.bodyMedium,
            titleColor = if (titleColor == Color.Unspecified) c.ink else titleColor,
            supportingColor = if (supportingColor == Color.Unspecified) c.inkSoft else supportingColor,
            titleModifier = Modifier.semantics { heading() }
        )
        if (trailing != null) {
            Spacer(Modifier.width(12.dp))
            trailing()
        }
    }
}

/** A tonal icon circle (40dp): the icon in [tint] on its own 14% wash. */
@Composable
internal fun IconCircle(icon: ImageVector, tint: Color, modifier: Modifier = Modifier, size: Dp = LEAD, filled: Boolean = false, onFilled: Color = Color.Unspecified) {
    Box(
        modifier.size(size).clip(CircleShape).background(if (filled) tint else hues.tint(tint)),
        contentAlignment = Alignment.Center
    ) {
        Icon(icon, contentDescription = null, tint = if (filled) onFilled else tint, modifier = Modifier.size(size * 0.55f))
    }
}

/** A card's lead: the app's own icon (a circle), else the kind's glyph in a warm circle (something waits on you) or a violet one. */
@Composable
internal fun ItemLead(item: NowItem) {
    val c = circuitColors
    val visual = remember(item) { NowModel.visual(item) }
    when (visual) {
        is NowVisual.App -> NowTile(visual, size = LEAD, modifier = Modifier.clip(CircleShape))
        is NowVisual.Glyph -> IconCircle(visual.glyph.vector(), if (needsRing(item) || item.kind == "loops") c.warm else c.accent)
    }
}

/** The filled button of a region (48dp, the accent fill). */
@Composable
internal fun FilledAction(text: String, enabled: Boolean = true, onClick: () -> Unit) {
    val c = circuitColors
    Box(
        Modifier
            .heightIn(min = 48.dp)
            .clip(RoundedCornerShape(24.dp))
            .then(
                if (enabled) Modifier.background(io.github.ronganam.dana.ui.components.accentFill())
                else Modifier.background(MaterialTheme.colorScheme.surfaceContainerHighest)
            )
            .clickable(enabled = enabled, role = Role.Button, onClick = onClick)
            .padding(horizontal = 24.dp, vertical = 12.dp),
        contentAlignment = Alignment.Center
    ) {
        Text(text, style = MaterialTheme.typography.labelLarge.copy(textDirection = TextDirection.Content), color = if (enabled) c.onAccentFilled else c.mute, maxLines = 1)
    }
}

/** A tonal button (the accent container): a row's one trailing verb. 40dp tall inside a 48dp touch target. */
@Composable
internal fun TonalAction(text: String, onClick: () -> Unit) {
    val c = circuitColors
    Box(
        Modifier
            .heightIn(min = 48.dp)
            .clip(RoundedCornerShape(24.dp))
            .clickable(role = Role.Button, onClick = onClick),
        contentAlignment = Alignment.Center
    ) {
        Box(
            Modifier
                .heightIn(min = 40.dp)
                .widthIn(max = 148.dp)
                .clip(RoundedCornerShape(20.dp))
                .background(c.accentTonal.copy(alpha = if (hues.dark) 0.85f else 1f))
                .padding(horizontal = 16.dp, vertical = 10.dp),
            contentAlignment = Alignment.Center
        ) {
            Text(
                text,
                style = MaterialTheme.typography.labelLarge.copy(textDirection = TextDirection.Content),
                color = c.onAccentTonal,
                maxLines = 1,
                overflow = TextOverflow.Ellipsis
            )
        }
    }
}

/** A text button (48dp touch): a page's other actions, a section's "Edit". */
@Composable
internal fun TextAction(text: String, color: Color, enabled: Boolean = true, onClick: () -> Unit) {
    Box(
        Modifier
            .heightIn(min = 48.dp)
            .clip(RoundedCornerShape(24.dp))
            .clickable(enabled = enabled, role = Role.Button, onClick = onClick)
            .padding(horizontal = 12.dp, vertical = 10.dp),
        contentAlignment = Alignment.Center
    ) {
        Text(
            text,
            style = MaterialTheme.typography.labelLarge.copy(textDirection = TextDirection.Content),
            color = if (enabled) color else circuitColors.mute,
            maxLines = 1,
            overflow = TextOverflow.Ellipsis
        )
    }
}

/**
 * Reply to a notification item right here, through its own reply button in
 * the shade: the app's quick replies (if it offers any), a field, Send.
 * Shown only while the notification can still be answered from the phone.
 */
@OptIn(ExperimentalLayoutApi::class)
@Composable
fun ReplyBox(item: NowItem, handlers: NowHandlers) {
    val c = circuitColors
    val n = item.notification
    val key = n?.key
    // Read live: what the shade can do now (the server's can_reply may be minutes old).
    val button = remember(key, item) { if (n == null) null else PhoneNotificationActions.replyButton(key) }
    val quick = remember(key, item) { if (button == null) emptyList() else PhoneNotificationActions.quickReplies(key) }
    var text by rememberSaveable(item.id) { mutableStateOf("") }
    if (n != null && button != null) {
        Column(Modifier.fillMaxWidth().padding(top = 16.dp)) {
            if (quick.isNotEmpty()) FlowRow(horizontalArrangement = Arrangement.spacedBy(4.dp)) {
                quick.forEach { q -> TextAction(q, c.accent) { text = q } }
            }
            Row(verticalAlignment = Alignment.CenterVertically) {
                BasicTextField(
                    value = text,
                    onValueChange = { text = it },
                    textStyle = MaterialTheme.typography.bodyLarge.copy(color = c.ink, textDirection = TextDirection.Content),
                    cursorBrush = SolidColor(c.accent),
                    maxLines = 4,
                    keyboardOptions = KeyboardOptions(capitalization = KeyboardCapitalization.Sentences, imeAction = ImeAction.Send),
                    keyboardActions = KeyboardActions(onSend = { if (text.isNotBlank()) { handlers.reply(item, text.trim()); text = "" } }),
                    modifier = Modifier.weight(1f),
                    decorationBox = { inner ->
                        Box(
                            Modifier.fillMaxWidth().heightIn(min = 56.dp).clip(RoundedCornerShape(28.dp))
                                .background(MaterialTheme.colorScheme.surfaceContainerHigh).padding(horizontal = 20.dp, vertical = 14.dp),
                            contentAlignment = Alignment.CenterStart
                        ) {
                            if (text.isEmpty()) Text("Write a reply", style = MaterialTheme.typography.bodyLarge, color = c.mute)
                            // The field fills its box, so typed Hebrew starts at the right.
                            Box(Modifier.fillMaxWidth(), propagateMinConstraints = true) { inner() }
                        }
                    }
                )
                if (text.isNotBlank()) {
                    Spacer(Modifier.width(8.dp))
                    FilledAction("Send") {
                        handlers.reply(item, text.trim())
                        text = ""
                    }
                }
            }
        }
    }
}
