package io.github.ronganam.dana.tv

import io.github.ronganam.dana.ui.theme.Motion
import androidx.compose.animation.core.animateFloatAsState
import androidx.compose.animation.core.tween
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.interaction.MutableInteractionSource
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.BoxScope
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ColumnScope
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.layout.widthIn
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.itemsIndexed
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.KeyboardActions
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.rounded.KeyboardArrowRight
import androidx.compose.material.icons.rounded.Check
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Switch
import androidx.compose.material3.SwitchDefaults
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.focus.FocusRequester
import androidx.compose.ui.focus.focusProperties
import androidx.compose.ui.focus.focusRequester
import androidx.compose.ui.focus.onFocusChanged
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.Shape
import androidx.compose.ui.graphics.graphicsLayer
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.compose.ui.window.Dialog
import io.github.ronganam.dana.ui.components.accentFill
import io.github.ronganam.dana.ui.theme.DanaSans
import io.github.ronganam.dana.ui.theme.circuitColors
import io.github.ronganam.dana.ui.theme.tabular

/**
 * The TV's layout numbers (`docs/design.md` §5; Android TV layouts): the screen is
 * 960×540 dp, and text and controls stay inside the overscan-safe area, 58 dp at the
 * sides and 28 dp at the top and bottom. Backgrounds bleed to the edges.
 */
object TvSafe {
    val x = 58.dp
    val y = 28.dp
    /** Between tiles in a row. */
    val gap = 16.dp
}

/**
 * The TV's type at ten feet: Roboto Flex only (no serif, no monospace, no
 * uppercase), at sizes read from a couch about 3 m away. Nothing smaller than
 * [small] (15sp at 960×540: M3's body-large-and-up rule for TV).
 */
object TvType {
    /** The home screen's clock: the brand moment, in the sans display. */
    val clock = TextStyle(fontFamily = DanaSans, fontWeight = FontWeight.SemiBold, fontSize = 64.sp, lineHeight = 68.sp, letterSpacing = (-1.5).sp).tabular()
    /** A place's title ("Settings", "All apps", "Pair this TV"). */
    val title = TextStyle(fontFamily = DanaSans, fontWeight = FontWeight.SemiBold, fontSize = 34.sp, lineHeight = 40.sp, letterSpacing = (-0.75).sp)
    /** A dialog's title, a big state ("24°"). */
    val value = TextStyle(fontFamily = DanaSans, fontWeight = FontWeight.Medium, fontSize = 26.sp, lineHeight = 32.sp).tabular()
    /** A section's title ("Home", "Cameras"). */
    val heading = TextStyle(fontFamily = DanaSans, fontWeight = FontWeight.SemiBold, fontSize = 20.sp, lineHeight = 26.sp)
    /** A tile's or a row's title, a button's label. */
    val name = TextStyle(fontFamily = DanaSans, fontWeight = FontWeight.Medium, fontSize = 18.sp, lineHeight = 24.sp)
    val body = TextStyle(fontFamily = DanaSans, fontSize = 18.sp, lineHeight = 26.sp)
    /** Supporting lines and meta. */
    val small = TextStyle(fontFamily = DanaSans, fontSize = 15.sp, lineHeight = 20.sp).tabular()
    /** A pairing code's characters. */
    val code = TextStyle(fontFamily = DanaSans, fontWeight = FontWeight.Medium, fontSize = 30.sp, lineHeight = 36.sp).tabular()
}

/** A section's title (ink, sentence case) with an optional meta in words after it ([warn]: the error colour). */
@Composable
fun TvSection(text: String, modifier: Modifier = Modifier, trailing: String? = null, warn: Boolean = false) {
    Row(modifier.padding(top = 6.dp, bottom = 4.dp), verticalAlignment = Alignment.Bottom) {
        Text(text, style = TvType.heading, color = MaterialTheme.colorScheme.onSurface)
        if (trailing != null) {
            Spacer(Modifier.width(14.dp))
            Text(trailing, style = TvType.small, color = if (warn) MaterialTheme.colorScheme.error else circuitColors.inkSoft,
                maxLines = 1, overflow = TextOverflow.Ellipsis)
        }
    }
}

/**
 * A D-pad focusable surface: tonal at rest (no border); focused it scales to 1.05
 * in 150ms and takes a 2dp accent outline (no glow, no shadow): on the TV focus IS
 * the motion. The scale is read in the layer, so a focus move redraws two tiles and
 * recomposes only for the outline. OK / Enter clicks. [fill] (a static brush: the
 * filled button's gradient) draws instead of [background].
 */
@Composable
fun FocusTile(
    modifier: Modifier = Modifier,
    shape: Shape = RoundedCornerShape(16.dp),
    focusRequester: FocusRequester? = null,
    background: Color = MaterialTheme.colorScheme.surfaceContainer,
    focusedBackground: Color = background,
    fill: Brush? = null,
    focusScale: Float = Motion.FOCUS_SCALE,
    hairline: Boolean = false,
    enabled: Boolean = true,
    onFocus: (Boolean) -> Unit = {},
    onClick: () -> Unit,
    content: @Composable BoxScope.(focused: Boolean) -> Unit,
) {
    var focused by remember { mutableStateOf(false) }
    val scale by animateFloatAsState(if (focused) focusScale else 1f, tween(Motion.FOCUS, easing = Motion.Standard), label = "tileScale")
    val accent = MaterialTheme.colorScheme.primary
    val rest = if (hairline) MaterialTheme.colorScheme.outlineVariant else Color.Transparent
    Box(
        modifier
            .graphicsLayer { scaleX = scale; scaleY = scale }
            .then(if (focusRequester != null) Modifier.focusRequester(focusRequester) else Modifier)
            .onFocusChanged { focused = it.isFocused; onFocus(it.isFocused) }
            .clip(shape)
            .then(if (fill != null) Modifier.background(fill) else Modifier.background(if (focused) focusedBackground else background))
            .border(if (focused) 2.dp else 1.dp, if (focused) accent else rest, shape)
            .clickable(remember { MutableInteractionSource() }, indication = null, enabled = enabled, onClick = onClick)
    ) { content(focused) }
}

/**
 * A button, fully rounded, 48dp tall: [primary] is the filled one (the static
 * violet gradient, dark text; one per region), otherwise tonal (the accent
 * container). [danger]: a destructive action's words in the error colour.
 * Not [enabled]: dimmed, and the D-pad passes over it (it takes no focus).
 */
@Composable
fun TvButton(
    text: String,
    modifier: Modifier = Modifier,
    primary: Boolean = false,
    danger: Boolean = false,
    icon: ImageVector? = null,
    focusRequester: FocusRequester? = null,
    enabled: Boolean = true,
    onClick: () -> Unit,
) {
    val cs = MaterialTheme.colorScheme
    val c = circuitColors
    FocusTile(
        modifier = modifier.heightIn(min = 48.dp),
        shape = RoundedCornerShape(24.dp),
        focusRequester = focusRequester,
        background = cs.primaryContainer,
        fill = if (primary) accentFill(enabled) else null,
        enabled = enabled,
        onClick = onClick,
    ) { _ ->
        Row(
            Modifier.align(Alignment.Center).padding(horizontal = 24.dp, vertical = 12.dp),
            verticalAlignment = Alignment.CenterVertically
        ) {
            val color = when {
                primary -> c.onAccentFilled
                danger -> cs.error
                else -> cs.onPrimaryContainer
            }
            if (icon != null) {
                Icon(icon, null, Modifier.size(20.dp), tint = color)
                Spacer(Modifier.width(10.dp))
            }
            Text(text, style = TvType.name, color = color, maxLines = 1)
        }
    }
}

/** A small option ([selected] = the current one): the climate dialog and the binding flow. */
@Composable
fun TvChip(
    text: String,
    modifier: Modifier = Modifier,
    selected: Boolean = false,
    focusRequester: FocusRequester? = null,
    onClick: () -> Unit,
) {
    FocusTile(
        modifier = modifier.heightIn(min = 48.dp),
        shape = RoundedCornerShape(24.dp),
        focusRequester = focusRequester,
        background = if (selected) MaterialTheme.colorScheme.primaryContainer else MaterialTheme.colorScheme.surfaceContainerHighest,
        onClick = onClick,
    ) { focused ->
        Text(
            text,
            Modifier.align(Alignment.Center).padding(horizontal = 20.dp, vertical = 11.dp),
            style = TvType.body,
            color = when {
                selected -> MaterialTheme.colorScheme.onPrimaryContainer
                focused -> MaterialTheme.colorScheme.onSurface
                else -> MaterialTheme.colorScheme.onSurfaceVariant
            },
            maxLines = 1,
        )
    }
}

/** Row of buttons with even spacing. */
@Composable
fun ChipRow(content: @Composable () -> Unit) {
    Row(horizontalArrangement = Arrangement.spacedBy(12.dp), verticalAlignment = Alignment.CenterVertically) { content() }
}

/**
 * One settings row, the whole width focusable: an optional icon, a title and a
 * second line, and at the end a value, a switch or a chevron. OK runs [onClick].
 * Focused it lifts to the highest surface and takes the accent outline.
 */
@Composable
fun TvRow(
    title: String,
    modifier: Modifier = Modifier,
    subtitle: String? = null,
    icon: ImageVector? = null,
    value: String? = null,
    chevron: Boolean = false,
    danger: Boolean = false,
    focusRequester: FocusRequester? = null,
    onFocus: (Boolean) -> Unit = {},
    trailing: (@Composable () -> Unit)? = null,
    /** How many lines the title may take (a pick's option on a connected app's prompt: all of it). */
    titleLines: Int = 1,
    onClick: () -> Unit,
) {
    val cs = MaterialTheme.colorScheme
    FocusTile(
        modifier.fillMaxWidth().heightIn(min = if (subtitle != null) 68.dp else 56.dp),
        shape = RoundedCornerShape(12.dp),
        focusRequester = focusRequester,
        background = cs.surfaceContainerLow,
        focusedBackground = cs.surfaceContainerHighest,
        focusScale = 1.015f,
        onFocus = onFocus,
        onClick = onClick,
    ) { focused ->
        Row(
            Modifier.align(Alignment.CenterStart).fillMaxWidth().padding(horizontal = 18.dp, vertical = 10.dp),
            verticalAlignment = Alignment.CenterVertically
        ) {
            if (icon != null) {
                Icon(icon, null, Modifier.size(24.dp), tint = if (danger) cs.error else if (focused) cs.primary else cs.onSurfaceVariant)
                Spacer(Modifier.width(16.dp))
            }
            Column(Modifier.weight(1f)) {
                Text(title, style = TvType.name, color = if (danger) cs.error else cs.onSurface, maxLines = titleLines, overflow = TextOverflow.Ellipsis)
                if (subtitle != null) {
                    Text(subtitle, style = TvType.small, color = cs.onSurfaceVariant, maxLines = 2, overflow = TextOverflow.Ellipsis)
                }
            }
            if (value != null) {
                Spacer(Modifier.width(12.dp))
                Text(value, style = TvType.body, color = if (focused) cs.onSurface else cs.onSurfaceVariant, maxLines = 1,
                    overflow = TextOverflow.Ellipsis, modifier = Modifier.widthIn(max = 260.dp))
            }
            if (trailing != null) {
                Spacer(Modifier.width(12.dp))
                trailing()
            }
            if (chevron) {
                Spacer(Modifier.width(6.dp))
                Icon(Icons.AutoMirrored.Rounded.KeyboardArrowRight, null, Modifier.size(22.dp), tint = cs.outline)
            }
        }
    }
}

/** A row with an on / off switch; OK flips it. */
@Composable
fun TvSwitchRow(
    title: String,
    checked: Boolean,
    modifier: Modifier = Modifier,
    subtitle: String? = null,
    icon: ImageVector? = null,
    focusRequester: FocusRequester? = null,
    onChange: (Boolean) -> Unit,
) {
    TvRow(title, modifier, subtitle = subtitle, icon = icon, focusRequester = focusRequester,
        trailing = {
            Switch(
                checked = checked, onCheckedChange = null,
                colors = SwitchDefaults.colors(checkedTrackColor = MaterialTheme.colorScheme.primary),
                modifier = Modifier.focusProperties { canFocus = false }
            )
        },
        onClick = { onChange(!checked) })
}

/** A dialog panel (28dp corners): title, optional message, then [content]. Back closes it. */
@Composable
fun TvDialog(
    title: String,
    onDismiss: () -> Unit,
    message: String? = null,
    width: Dp = 560.dp,
    content: @Composable ColumnScope.() -> Unit,
) {
    Dialog(onDismissRequest = onDismiss) {
        Column(
            Modifier.width(width).heightIn(max = 484.dp)
                .background(MaterialTheme.colorScheme.surfaceContainerHigh, RoundedCornerShape(28.dp))
                .padding(horizontal = 28.dp, vertical = 24.dp),
            verticalArrangement = Arrangement.spacedBy(12.dp)
        ) {
            Text(title, style = TvType.value, color = MaterialTheme.colorScheme.onSurface)
            if (message != null) Text(message, style = TvType.body, color = MaterialTheme.colorScheme.onSurfaceVariant)
            content()
        }
    }
}

/** One choice in a [TvMenuDialog]. */
data class TvMenuItem(
    val label: String,
    val icon: ImageVector? = null,
    val subtitle: String? = null,
    val selected: Boolean = false,
    val danger: Boolean = false,
    val onClick: () -> Unit,
)

/**
 * A short list of choices; the first (or the selected one) has focus. Picking one runs it,
 * then [onDismiss] (which can keep a dialog that the choice just changed).
 */
@Composable
fun TvMenuDialog(title: String, items: List<TvMenuItem>, onDismiss: () -> Unit, message: String? = null) {
    val first = remember { FocusRequester() }
    val focusIndex = items.indexOfFirst { it.selected }.coerceAtLeast(0)
    LaunchedEffect(Unit) { runCatching { first.requestFocus() } }
    TvDialog(title, onDismiss, message) {
        LazyColumn(verticalArrangement = Arrangement.spacedBy(6.dp)) {
            itemsIndexed(items) { i, item ->
                TvRow(
                    item.label, subtitle = item.subtitle, icon = item.icon, danger = item.danger,
                    focusRequester = if (i == focusIndex) first else null,
                    trailing = if (item.selected) ({ SelectedMark() }) else null,
                    onClick = { item.onClick(); onDismiss() },
                )
            }
        }
    }
}

@Composable
fun SelectedMark() {
    Icon(Icons.Rounded.Check, "Selected", Modifier.size(22.dp), tint = MaterialTheme.colorScheme.primary)
}

/**
 * Asks before something that can't be undone: the safe answer has focus, the
 * destructive one is the filled button only here, in the confirm step.
 */
@Composable
fun TvConfirmDialog(title: String, message: String, confirm: String, onConfirm: () -> Unit, onDismiss: () -> Unit) {
    val cancel = remember { FocusRequester() }
    LaunchedEffect(Unit) { runCatching { cancel.requestFocus() } }
    TvDialog(title, onDismiss, message) {
        Spacer(Modifier.height(6.dp))
        Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(12.dp, Alignment.End)) {
            TvButton("Cancel", focusRequester = cancel, onClick = onDismiss)
            TvButton(confirm, primary = true) { onDismiss(); onConfirm() }
        }
    }
}

/** Edits one line of text with the TV's keyboard; Save keeps it. */
@Composable
fun TvTextDialog(
    title: String,
    initial: String,
    label: String,
    onSave: (String) -> Unit,
    onDismiss: () -> Unit,
    message: String? = null,
    keyboardType: KeyboardType = KeyboardType.Text,
) {
    var text by remember { mutableStateOf(initial) }
    val field = remember { FocusRequester() }
    LaunchedEffect(Unit) { runCatching { field.requestFocus() } }
    val save = { onDismiss(); onSave(text.trim()) }
    TvDialog(title, onDismiss, message) {
        OutlinedTextField(
            text, { text = it }, Modifier.fillMaxWidth().focusRequester(field),
            label = { Text(label) }, singleLine = true, textStyle = TvType.body,
            keyboardOptions = KeyboardOptions(keyboardType = keyboardType, imeAction = androidx.compose.ui.text.input.ImeAction.Done),
            keyboardActions = KeyboardActions(onDone = { save() }),
        )
        Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(12.dp, Alignment.End)) {
            TvButton("Cancel", onClick = onDismiss)
            TvButton("Save", primary = true, onClick = save)
        }
    }
}

/** A quiet line for an empty list or a status. */
@Composable
fun TvNote(text: String, modifier: Modifier = Modifier, color: Color = MaterialTheme.colorScheme.onSurfaceVariant) {
    Text(text, modifier.padding(vertical = 4.dp), style = TvType.body, color = color)
}

/** A small round status light, beside words that say the same (green = working, rose = not). */
@Composable
fun StatusLight(on: Boolean, modifier: Modifier = Modifier) {
    Box(modifier.size(12.dp).clip(CircleShape)
        .background(if (on) io.github.ronganam.dana.ui.theme.Success else MaterialTheme.colorScheme.error))
}
