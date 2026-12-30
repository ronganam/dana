package io.github.ronganam.dana.wear.ui.components

import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.runtime.Composable
import androidx.compose.runtime.remember
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.geometry.CornerRadius
import androidx.compose.ui.geometry.Rect
import androidx.compose.ui.geometry.RoundRect
import androidx.compose.ui.geometry.Size
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.Outline
import androidx.compose.ui.graphics.Path
import androidx.compose.ui.graphics.PathOperation
import androidx.compose.ui.graphics.Shape
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.platform.LocalConfiguration
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.heading
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.text.style.TextDirection
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.Density
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.LayoutDirection
import androidx.compose.ui.unit.dp
import androidx.wear.compose.material.Icon
import androidx.wear.compose.material.Text
import io.github.ronganam.dana.wear.ui.theme.DanaType
import io.github.ronganam.dana.wear.ui.theme.DanaWear

/*
 * The watch's vocabulary (docs/design.md → Components, at watch size): a screen header, rows in a tonal pill, a
 * small hue dot for a kind, the filled / tonal / text buttons, the edge button hugging the bottom curve, the
 * approval card and the step line. Screens use these instead of their own.
 */

/** Height of the edge button; lists keep this much (plus 16dp) free at the bottom. */
val EdgeButtonHeight = 56.dp

/** A screen's title (sentence case, the system sans) and one supporting line under it. */
@Composable
fun ScreenHeader(title: String, supporting: String? = null, supportingColor: Color = DanaWear.InkSoft, modifier: Modifier = Modifier) {
    Column(modifier.fillMaxWidth().padding(bottom = 4.dp), horizontalAlignment = Alignment.CenterHorizontally) {
        Text(title, style = DanaType.Title, color = DanaWear.Ink, textAlign = TextAlign.Center, modifier = Modifier.semantics { heading() })
        if (!supporting.isNullOrBlank()) Text(
            supporting, style = DanaType.Supporting, color = supportingColor, textAlign = TextAlign.Center,
            maxLines = 2, overflow = TextOverflow.Ellipsis
        )
    }
}

/** A kind's small dot (events sky, a reminder list's hue, warm for needs you). */
@Composable
fun HueDot(hue: Color, size: Dp = 8.dp) {
    Box(Modifier.size(size).clip(CircleShape).background(hue))
}

/** A group's name over its rows: its dot and its name, sentence case, in soft ink. */
@Composable
fun GroupLabel(text: String, hue: Color, modifier: Modifier = Modifier) {
    Row(verticalAlignment = Alignment.CenterVertically, modifier = modifier.fillMaxWidth().padding(start = 14.dp, end = 14.dp, top = 8.dp, bottom = 2.dp)) {
        HueDot(hue)
        Spacer(Modifier.width(8.dp))
        Text(
            text, style = DanaType.Label.copy(textDirection = TextDirection.Content), color = DanaWear.InkSoft,
            maxLines = 1, overflow = TextOverflow.Ellipsis
        )
    }
}

/** One plain line under a heading: a muted sentence (an empty state, a status). */
@Composable
fun QuietLine(text: String, color: Color = DanaWear.InkSoft, modifier: Modifier = Modifier) {
    Text(text, style = DanaType.Supporting, color = color, textAlign = TextAlign.Center, modifier = modifier.fillMaxWidth().padding(horizontal = 8.dp, vertical = 4.dp))
}

/** The pill every row sits in: the tonal surface, fully rounded, ≥ 52dp. */
val RowShape = RoundedCornerShape(26.dp)

/**
 * A navigation or settings row: a leading icon, the title and one supporting line, in the tonal pill. [supportingColor]
 * warm when the line says something needs you.
 */
@Composable
fun MenuRow(
    title: String,
    icon: ImageVector,
    onClick: () -> Unit,
    modifier: Modifier = Modifier,
    supporting: String? = null,
    supportingColor: Color = DanaWear.InkSoft,
    iconTint: Color = DanaWear.Accent,
    trailing: (@Composable () -> Unit)? = null,
) {
    Row(
        modifier
            .fillMaxWidth()
            .heightIn(min = 52.dp)
            .clip(RowShape)
            .background(DanaWear.Surface)
            .clickable(role = Role.Button, onClick = onClick)
            .padding(start = 14.dp, end = 14.dp, top = 8.dp, bottom = 8.dp),
        verticalAlignment = Alignment.CenterVertically
    ) {
        Icon(icon, contentDescription = null, tint = iconTint, modifier = Modifier.size(22.dp))
        Spacer(Modifier.width(10.dp))
        Column(Modifier.weight(1f)) {
            Text(title, style = DanaType.Row.copy(textDirection = TextDirection.Unspecified), color = DanaWear.Ink, maxLines = 2, overflow = TextOverflow.Ellipsis)
            if (!supporting.isNullOrBlank()) Text(
                supporting, style = DanaType.Supporting.copy(textDirection = TextDirection.Content), color = supportingColor,
                maxLines = 1, overflow = TextOverflow.Ellipsis
            )
        }
        if (trailing != null) {
            Spacer(Modifier.width(6.dp))
            trailing()
        }
    }
}

private enum class ButtonKind { FILLED, TONAL, TEXT }

@Composable
private fun DanaButton(
    label: String,
    onClick: () -> Unit,
    kind: ButtonKind,
    modifier: Modifier,
    icon: ImageVector?,
    contentColor: Color,
    enabled: Boolean,
) {
    val bg = when (kind) {
        ButtonKind.FILLED -> DanaWear.Filled
        ButtonKind.TONAL -> DanaWear.AccentContainer
        ButtonKind.TEXT -> Color.Transparent
    }
    Row(
        modifier
            .fillMaxWidth()
            .heightIn(min = if (kind == ButtonKind.TEXT) 48.dp else 52.dp)
            .clip(RowShape)
            .background(bg)
            .clickable(enabled = enabled, role = Role.Button, onClick = onClick)
            .padding(horizontal = 16.dp, vertical = 8.dp),
        horizontalArrangement = Arrangement.Center,
        verticalAlignment = Alignment.CenterVertically
    ) {
        if (icon != null) {
            Icon(icon, contentDescription = null, tint = contentColor, modifier = Modifier.size(20.dp))
            Spacer(Modifier.width(6.dp))
        }
        Text(label, style = DanaType.Button, color = contentColor, maxLines = 2, overflow = TextOverflow.Ellipsis, textAlign = TextAlign.Center)
    }
}

/** The one emphasised action of a region (Send, Add, Done). */
@Composable
fun FilledButton(label: String, onClick: () -> Unit, modifier: Modifier = Modifier, icon: ImageVector? = null, enabled: Boolean = true) =
    DanaButton(label, onClick, ButtonKind.FILLED, modifier, icon, DanaWear.OnFilled, enabled)

/** A secondary action on the accent container. */
@Composable
fun TonalButton(label: String, onClick: () -> Unit, modifier: Modifier = Modifier, icon: ImageVector? = null, enabled: Boolean = true) =
    DanaButton(label, onClick, ButtonKind.TONAL, modifier, icon, DanaWear.Ink, enabled)

/** A quiet action: words only (the approval's "Don't send"); [color] the error colour for destructive ones. */
@Composable
fun TextButton(label: String, onClick: () -> Unit, modifier: Modifier = Modifier, color: Color = DanaWear.Accent, icon: ImageVector? = null, enabled: Boolean = true) =
    DanaButton(label, onClick, ButtonKind.TEXT, modifier, icon, color, enabled)

/** A round button that is only its icon ([says] it aloud), beside another. */
@Composable
fun RoundButton(icon: ImageVector, says: String, onClick: () -> Unit) {
    Box(
        Modifier.size(52.dp).clip(CircleShape).background(DanaWear.AccentContainer).clickable(role = Role.Button, onClickLabel = says, onClick = onClick)
            .semantics { contentDescription = says },
        contentAlignment = Alignment.Center
    ) { Icon(icon, contentDescription = null, tint = DanaWear.Accent, modifier = Modifier.size(24.dp)) }
}

/** The way out beside a [RoundButton]: No, Leave on, Close. */
@Composable
fun QuietPill(label: String, modifier: Modifier = Modifier, onClick: () -> Unit) {
    Box(
        modifier.heightIn(min = 52.dp).clip(RowShape).background(DanaWear.Surface).clickable(role = Role.Button, onClick = onClick).padding(horizontal = 14.dp, vertical = 8.dp),
        contentAlignment = Alignment.Center
    ) { Text(label, style = DanaType.Button, color = DanaWear.InkSoft, maxLines = 2, overflow = TextOverflow.Ellipsis, textAlign = TextAlign.Center) }
}

/** An answer that is sent as it stands: all of its [words] on the button, under its [label] when it is [named]. */
@Composable
fun WordsButton(label: String, words: String, onClick: () -> Unit, modifier: Modifier = Modifier, filled: Boolean = false, named: Boolean = true) {
    val ink = if (filled) DanaWear.OnFilled else DanaWear.Ink
    Column(
        modifier.fillMaxWidth().heightIn(min = 52.dp).clip(RoundedCornerShape(24.dp)).background(if (filled) DanaWear.Filled else DanaWear.AccentContainer)
            .clickable(role = Role.Button, onClickLabel = label, onClick = onClick).padding(horizontal = 16.dp, vertical = 10.dp),
        verticalArrangement = Arrangement.spacedBy(2.dp, Alignment.CenterVertically)
    ) {
        if (named) Text(label, style = DanaType.Label.copy(textDirection = TextDirection.Content), color = ink.copy(alpha = 0.8f), modifier = Modifier.fillMaxWidth())
        Text(words, style = DanaType.Row, color = ink, modifier = Modifier.fillMaxWidth())
    }
}

/**
 * The bottom edge's shape: a pill whose bottom follows the round screen's curve (Wear Material 3's edge button).
 * [screenRadius] is half the screen's width; [gap] the space kept between the button and the screen's edge.
 */
class EdgeShape(private val screenRadius: Float, private val gap: Float, private val round: Boolean) : Shape {
    override fun createOutline(size: Size, layoutDirection: LayoutDirection, density: Density): Outline {
        val corner = minOf(size.height / 2f, with(density) { 28.dp.toPx() })
        val top = Path().apply {
            addRoundRect(RoundRect(Rect(0f, 0f, size.width, size.height), CornerRadius(corner), CornerRadius(corner), CornerRadius(corner), CornerRadius(corner)))
        }
        if (!round) return Outline.Generic(top)
        val r = screenRadius - gap
        val circle = Path().apply {
            addOval(Rect(center = androidx.compose.ui.geometry.Offset(size.width / 2f, size.height - r), radius = r))
        }
        return Outline.Generic(Path().apply { op(top, circle, PathOperation.Intersect) })
    }
}

/**
 * The screen's one primary action at the bottom edge (the mic, Add, the alarm's Done): filled, 56dp tall, its bottom
 * hugging the curve. Place it with `Modifier.align(Alignment.BottomCenter)`; a list above keeps
 * [EdgeButtonHeight] + 16dp free.
 */
@Composable
fun EdgeButton(
    onClick: () -> Unit,
    contentDescription: String,
    modifier: Modifier = Modifier,
    filled: Boolean = true,
    container: Color = if (filled) DanaWear.Filled else DanaWear.AccentContainer,
    content: @Composable () -> Unit,
) {
    val config = LocalConfiguration.current
    val density = LocalDensity.current
    val shape = remember(config.screenWidthDp, config.isScreenRound) {
        with(density) { EdgeShape(config.screenWidthDp.dp.toPx() / 2f, 2.dp.toPx(), config.isScreenRound) }
    }
    Box(
        modifier
            .padding(bottom = 2.dp)
            .width((config.screenWidthDp * 0.7f).dp)
            .height(EdgeButtonHeight)
            .clip(shape)
            .background(container)
            .clickable(role = Role.Button, onClickLabel = contentDescription, onClick = onClick)
            .semantics { this.contentDescription = contentDescription },
        contentAlignment = Alignment.Center
    ) { Box(Modifier.padding(bottom = 6.dp), contentAlignment = Alignment.Center) { content() } }
}

/**
 * The approval card (docs/design.md → "Approval card"; server `docs/agent-actions.md` → "The approval card"): the
 * warm surface, the title naming the target, one line why it asks, the exact words on a raised warm surface. The
 * buttons go under it: [FilledButton] with the card's yes, [TextButton] with its no.
 */
@Composable
fun ApprovalCard(title: String, why: String = "", bodyLabel: String = "", body: String = "", note: String = "", modifier: Modifier = Modifier) {
    Column(
        modifier
            .fillMaxWidth()
            .clip(RoundedCornerShape(24.dp))
            .background(DanaWear.WarmSurface)
            .padding(horizontal = 14.dp, vertical = 12.dp),
        verticalArrangement = Arrangement.spacedBy(6.dp)
    ) {
        Text(title, style = DanaType.Title.copy(textDirection = TextDirection.Content), color = DanaWear.Ink)
        if (why.isNotBlank()) Text(why, style = DanaType.Supporting, color = DanaWear.Warm)
        if (body.isNotBlank()) Column(
            Modifier.fillMaxWidth().clip(RoundedCornerShape(12.dp)).background(DanaWear.WarmRaised).padding(horizontal = 10.dp, vertical = 8.dp)
        ) {
            if (bodyLabel.isNotBlank()) Text(bodyLabel, style = DanaType.Label, color = DanaWear.InkSoft)
            // Exactly what it would send, in full, in its own direction.
            Text(body, style = DanaType.Body, color = DanaWear.Ink)
        }
        if (note.isNotBlank()) Text(note, style = DanaType.Supporting, color = DanaWear.Warm)
    }
}

/** Something that needs the owner: what to do, and what about it. */
@Composable
fun NeedCard(title: String, text: String, modifier: Modifier = Modifier) {
    Column(
        modifier.fillMaxWidth().clip(RoundedCornerShape(24.dp)).background(DanaWear.WarmSurface).padding(horizontal = 14.dp, vertical = 12.dp),
        verticalArrangement = Arrangement.spacedBy(4.dp)
    ) {
        Text(title, style = DanaType.Title.copy(textDirection = TextDirection.Content), color = DanaWear.Ink)
        if (text.isNotBlank()) Text(text, style = DanaType.Supporting.copy(textDirection = TextDirection.Content), color = DanaWear.InkSoft)
    }
}

/** Something Dana suggests: what, why, and everything its step does ([words]), raised. */
@Composable
fun IdeaCard(title: String, why: String, words: String, note: String, modifier: Modifier = Modifier) {
    Column(
        modifier.fillMaxWidth().clip(RoundedCornerShape(24.dp)).background(DanaWear.Surface).padding(horizontal = 14.dp, vertical = 12.dp),
        verticalArrangement = Arrangement.spacedBy(6.dp)
    ) {
        Text(title, style = DanaType.Title.copy(textDirection = TextDirection.Content), color = DanaWear.Ink)
        if (why.isNotBlank()) Text(why, style = DanaType.Supporting.copy(textDirection = TextDirection.Content), color = DanaWear.InkSoft)
        if (words.isNotBlank()) Text(
            words, style = DanaType.Body.copy(textDirection = TextDirection.Content), color = DanaWear.Ink,
            modifier = Modifier.fillMaxWidth().clip(RoundedCornerShape(12.dp)).background(DanaWear.SurfaceHigh).padding(horizontal = 10.dp, vertical = 8.dp)
        )
        if (note.isNotBlank()) Text(note, style = DanaType.Supporting, color = DanaWear.InkSoft)
    }
}

/**
 * A step Dana took, as one line: running / done in soft ink, failed as "Couldn't …" in the error colour with why
 * under it. Never a past-tense success verb on a failure.
 */
@Composable
fun StepLine(label: String, failed: Boolean, error: String = "", modifier: Modifier = Modifier) {
    Column(modifier.fillMaxWidth().padding(horizontal = 6.dp)) {
        Row(verticalAlignment = Alignment.CenterVertically) {
            HueDot(if (failed) DanaWear.Error else DanaWear.Mute, 6.dp)
            Spacer(Modifier.width(8.dp))
            Text(label, style = DanaType.Supporting, color = if (failed) DanaWear.Error else DanaWear.InkSoft, maxLines = 2, overflow = TextOverflow.Ellipsis)
        }
        if (failed && error.isNotBlank()) Text(error, style = DanaType.Label.copy(fontWeight = null), color = DanaWear.InkSoft, modifier = Modifier.padding(start = 14.dp))
    }
}
