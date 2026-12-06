package io.github.ronganam.dana.ui.screens.projects

import io.github.ronganam.dana.ui.theme.hues
import androidx.compose.foundation.Canvas
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.AlertDialog
import androidx.compose.material.icons.outlined.Folder
import androidx.compose.material.icons.filled.Check
import androidx.compose.material.icons.outlined.Balance
import androidx.compose.material.icons.automirrored.outlined.Notes
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.compositionLocalOf
import androidx.compose.runtime.getValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.Size
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.StrokeCap
import androidx.compose.ui.graphics.drawscope.Stroke
import androidx.compose.ui.platform.LocalLayoutDirection
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextDirection
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.LayoutDirection
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import io.github.ronganam.dana.data.projects.Lang
import io.github.ronganam.dana.data.projects.ProjectsCore
import io.github.ronganam.dana.data.projects.ValueShown
import io.github.ronganam.dana.ui.screens.common.isolatedParts
import io.github.ronganam.dana.ui.theme.Success
import io.github.ronganam.dana.ui.viewmodels.ProjectsController

/**
 * The chrome's language inside Projects: always the interface's (English).
 * A Hebrew project title never translates or mirrors the page (docs/design.md
 * §4); its content blocks take their own direction ([byContent]).
 */
internal val LocalProjectLang = compositionLocalOf { Lang.EN }

/**
 * Where a project's page is composed. The chrome stays English and left to
 * right whatever [lang] the project's content is in ([lang] only decides the
 * default column names of a new decision, in the controller).
 */
@Composable
@Suppress("UNUSED_PARAMETER")
internal fun ProjectScope(lang: Lang, content: @Composable () -> Unit) {
    CompositionLocalProvider(LocalProjectLang provides Lang.EN, content = content)
}

@Composable
internal fun t(en: String, he: String): String = LocalProjectLang.current.t(en, he)

/** Plain body text for descriptions and quiet statements. */
@Composable
internal fun quietText(size: Int = 17): TextStyle = MaterialTheme.typography.bodyLarge.copy(
    fontSize = size.sp, lineHeight = (size + 6).sp
)

/** Body text whose direction follows its own script. */
internal fun TextStyle.byContent(): TextStyle = copy(textDirection = TextDirection.Content)

/** A one-line meta label (sentence case, never uppercase) whose " · " parts stay in order whatever their script. */
@Composable
internal fun Kicker(text: String, modifier: Modifier = Modifier, color: Color = MaterialTheme.colorScheme.onSurfaceVariant) {
    Text(
        isolatedParts(text.replaceFirstChar { it.uppercaseChar() }),
        style = MaterialTheme.typography.bodyMedium.byContent(),
        color = color, maxLines = 1, overflow = TextOverflow.Ellipsis, modifier = modifier
    )
}

/** A project's own icon (the emoji its owner picked) or a folder glyph, in a circle tinted with its colour (the 40dp lead of a row). */
@Composable
internal fun ProjectTile(icon: String, color: String, size: Dp = 40.dp) {
    // The project's colour in this theme's value when it is one of the hues; its tint behind the icon.
    val tint = hues.fromHex(color) ?: MaterialTheme.colorScheme.primary
    Box(
        Modifier.size(size).clip(androidx.compose.foundation.shape.CircleShape).background(hues.tint(tint)),
        contentAlignment = Alignment.Center
    ) {
        if (icon.isBlank()) androidx.compose.material3.Icon(
            androidx.compose.material.icons.Icons.Outlined.Folder, contentDescription = null,
            tint = hues.text(tint), modifier = Modifier.size(size * 0.56f)
        ) else Text(icon, fontSize = (size.value * 0.52f).sp)
    }
}

/** A section's own icon (an emoji its owner picked) or its kind's glyph: scales for a decision, notes otherwise. */
@Composable
internal fun SectionGlyph(icon: String, options: Boolean, modifier: Modifier = Modifier, size: Dp = 20.dp) {
    if (icon.isBlank()) androidx.compose.material3.Icon(
        if (options) androidx.compose.material.icons.Icons.Outlined.Balance else androidx.compose.material.icons.Icons.AutoMirrored.Outlined.Notes,
        contentDescription = null,
        tint = MaterialTheme.colorScheme.onSurfaceVariant,
        modifier = modifier.size(size)
    ) else Text(icon, fontSize = (size.value * 0.85f).sp, modifier = modifier)
}

/** A section's glyph as a row's lead: its emoji or kind glyph in a 40dp tonal circle, a check on the decided colour when decided. */
@Composable
internal fun SectionLead(icon: String, options: Boolean, decided: Boolean = false) {
    val tint = if (decided) decisionColor("chosen") else MaterialTheme.colorScheme.primary
    Box(
        Modifier.size(40.dp).clip(androidx.compose.foundation.shape.CircleShape).background(hues.tint(tint)),
        contentAlignment = Alignment.Center
    ) {
        if (decided) androidx.compose.material3.Icon(
            androidx.compose.material.icons.Icons.Filled.Check, contentDescription = "Decided", tint = tint, modifier = Modifier.size(22.dp)
        ) else if (icon.isBlank()) androidx.compose.material3.Icon(
            if (options) androidx.compose.material.icons.Icons.Outlined.Balance else androidx.compose.material.icons.Icons.AutoMirrored.Outlined.Notes,
            contentDescription = null, tint = tint, modifier = Modifier.size(22.dp)
        ) else Text(icon, fontSize = 20.sp)
    }
}

/** How far a project's decisions are: a ring that fills with the decided share. */
@Composable
internal fun DecidedRing(decided: Int, total: Int, size: Dp = 22.dp) {
    val track = MaterialTheme.colorScheme.outlineVariant
    val accent = MaterialTheme.colorScheme.primary
    Canvas(Modifier.size(size)) {
        val w = 2.5.dp.toPx()
        val inset = w / 2
        val arcSize = Size(this.size.width - w, this.size.height - w)
        drawArc(track, 0f, 360f, false, Offset(inset, inset), arcSize, style = Stroke(w))
        if (total > 0 && decided > 0) {
            drawArc(accent, -90f, 360f * decided / total, false, Offset(inset, inset), arcSize, style = Stroke(w, cap = StrokeCap.Round))
        }
    }
}

/** A thin progress bar (budget). Over 100% the bar is full and red. */
@Composable
internal fun Bar(pct: Int, over: Boolean, modifier: Modifier = Modifier) {
    val track = MaterialTheme.colorScheme.outlineVariant
    val fill = if (over) MaterialTheme.colorScheme.error else MaterialTheme.colorScheme.primary
    val rtl = LocalLayoutDirection.current == LayoutDirection.Rtl
    Canvas(modifier.fillMaxWidth().height(4.dp)) {
        drawRoundRect(track, cornerRadius = androidx.compose.ui.geometry.CornerRadius(2.dp.toPx()))
        val w = size.width * pct.coerceIn(0, 100) / 100f
        drawRoundRect(fill, topLeft = Offset(if (rtl) size.width - w else 0f, 0f), size = Size(w, size.height),
            cornerRadius = androidx.compose.ui.geometry.CornerRadius(2.dp.toPx()))
    }
}

/** Colour of a decision: chosen = success, shortlist = accent, rejected / option = muted. */
@Composable
internal fun decisionColor(d: String): Color = when (d) {
    "chosen" -> Success
    "shortlist" -> MaterialTheme.colorScheme.primary
    else -> MaterialTheme.colorScheme.onSurfaceVariant
}

/** "Chosen" / "Shortlist" / "Rejected" in words and colour (no pill); an undecided option says nothing. */
@Composable
internal fun DecisionPill(decision: String, modifier: Modifier = Modifier) {
    val lang = LocalProjectLang.current
    if (decision.isNotEmpty()) Text(
        ProjectsCore.decisionLabel(decision, lang),
        style = MaterialTheme.typography.bodyMedium.copy(fontWeight = FontWeight.Medium),
        color = decisionColor(decision),
        maxLines = 1,
        modifier = modifier
    )
}

/** One value as its column type shows it; [best] marks it in the accent. */
@Composable
internal fun ValueText(
    shown: ValueShown,
    modifier: Modifier = Modifier,
    best: Boolean = false,
    maxLines: Int = 2,
    style: TextStyle = MaterialTheme.typography.bodyMedium,
    onLink: ((String) -> Unit)? = null
) {
    val muted = MaterialTheme.colorScheme.onSurfaceVariant
    val accent = MaterialTheme.colorScheme.primary
    when (shown.style) {
        ValueShown.Style.STARS -> Row(modifier) {
            Text("★".repeat(shown.stars), style = style, color = if (best) accent else MaterialTheme.colorScheme.onSurface)
            Text("★".repeat(5 - shown.stars), style = style, color = MaterialTheme.colorScheme.outlineVariant)
        }
        else -> {
            val color = when {
                best -> accent
                shown.style == ValueShown.Style.NONE -> muted.copy(alpha = 0.6f)
                shown.style == ValueShown.Style.YES -> Success
                shown.style == ValueShown.Style.NO -> muted
                else -> MaterialTheme.colorScheme.onSurface
            }
            val numeric = shown.style == ValueShown.Style.NUMBER || shown.style == ValueShown.Style.DATE
            val link = shown.link
            Text(
                shown.text,
                style = style.copy(
                    fontWeight = if (best || numeric) FontWeight.Medium else style.fontWeight,
                    textDirection = if (numeric || shown.style == ValueShown.Style.LINK) TextDirection.Ltr else TextDirection.Content,
                    fontFeatureSettings = if (numeric) "tnum" else null,
                    // Links are underlined, not coloured: the accent marks the best values.
                    textDecoration = if (shown.style == ValueShown.Style.LINK) androidx.compose.ui.text.style.TextDecoration.Underline else null
                ),
                color = color,
                maxLines = maxLines,
                overflow = TextOverflow.Ellipsis,
                modifier = if (link != null && onLink != null) modifier.clickable { onLink(link) } else modifier
            )
        }
    }
}

/** A tonal container (budget, section cards): the group surface, 24dp corners, no border; [accent] = the accent's tint (decided). */
@Composable
internal fun Boxed(modifier: Modifier = Modifier, accent: Boolean = false, onClick: (() -> Unit)? = null, content: @Composable ColumnScope.() -> Unit) {
    val shape = RoundedCornerShape(24.dp)
    Column(
        modifier.clip(shape)
            .background(if (accent) hues.tint(MaterialTheme.colorScheme.primary) else MaterialTheme.colorScheme.surfaceContainerLow)
            .then(if (onClick != null) Modifier.clickable(onClick = onClick) else Modifier)
            .padding(16.dp),
        content = content
    )
}

/**
 * Joined rows of a tonal group (docs/design.md: sections + tonal groups): each
 * of [list] on the group surface, 24dp outside corners, 8dp where rows meet,
 * 2dp apart. [tint] gives one row its own surface (the decided option).
 */
@Composable
internal fun <T> Joined(
    list: List<T>,
    modifier: Modifier = Modifier,
    tint: (T) -> Color? = { null },
    row: @Composable (T) -> Unit
) {
    val base = MaterialTheme.colorScheme.surfaceContainerLow
    Column(modifier.fillMaxWidth(), verticalArrangement = Arrangement.spacedBy(io.github.ronganam.dana.ui.theme.Group.gap)) {
        list.forEachIndexed { i, item ->
            Box(
                Modifier.fillMaxWidth()
                    .clip(io.github.ronganam.dana.ui.components.circuit.groupItemShape(i, list.size))
                    .background(tint(item) ?: base)
            ) { row(item) }
        }
    }
}

/** A section heading of a project page: Now's section header with room above it. */
@Composable
internal fun PageSection(title: String, meta: String? = null, modifier: Modifier = Modifier) {
    io.github.ronganam.dana.ui.components.circuit.SectionHeader(title, modifier.padding(top = 16.dp), meta = meta)
}

/** How loud an [ActButton] is: one FILLED action per region, TONAL for a row's main action, TEXT for the rest. */
internal enum class Act { FILLED, TONAL, TEXT }

/** An M3 button (48dp target); its label takes its own direction (a Hebrew label). */
@Composable
internal fun ActButton(text: String, modifier: Modifier = Modifier, act: Act = Act.TEXT, enabled: Boolean = true, onClick: () -> Unit) {
    val label: @Composable RowScope.() -> Unit = {
        Text(text, style = MaterialTheme.typography.labelLarge.byContent(), maxLines = 1, overflow = TextOverflow.Ellipsis)
    }
    when (act) {
        Act.FILLED -> androidx.compose.material3.Button(onClick, modifier, enabled = enabled, content = label)
        Act.TONAL -> androidx.compose.material3.FilledTonalButton(onClick, modifier, enabled = enabled, content = label)
        Act.TEXT -> androidx.compose.material3.TextButton(onClick, modifier, enabled = enabled, content = label)
    }
}

/** One choice of a set (a decision, a column's option, a setting): an M3 filter chip; the picked one shows a check. */
@Composable
internal fun Choice(text: String, selected: Boolean = false, modifier: Modifier = Modifier, onClick: () -> Unit) {
    androidx.compose.material3.FilterChip(
        selected = selected, onClick = onClick, modifier = modifier,
        label = { Text(text, style = MaterialTheme.typography.labelLarge.byContent(), maxLines = 2, overflow = TextOverflow.Ellipsis) },
        leadingIcon = if (selected) ({
            androidx.compose.material3.Icon(androidx.compose.material.icons.Icons.Filled.Check, contentDescription = null,
                modifier = Modifier.size(18.dp))
        }) else null
    )
}

/** A small heading inside a group or a pane (sentence case, titleSmall): what MetaLabel was, without the label look. */
@Composable
internal fun SubHead(text: String, modifier: Modifier = Modifier, color: Color = MaterialTheme.colorScheme.onSurfaceVariant) {
    Text(
        text.replaceFirstChar { it.uppercaseChar() }, style = MaterialTheme.typography.titleSmall.byContent(),
        color = color, maxLines = 1, overflow = TextOverflow.Ellipsis, modifier = modifier
    )
}

/** The editors and the "Delete …?" question; composed once wherever the place shows. */
@Composable
internal fun ProjectsOverlays(c: ProjectsController) {
    val editor by c.editor.collectAsState()
    val confirm by c.confirm.collectAsState()
    editor?.let { ProjectsEditorDialog(c, it) }
    confirm?.let { q ->
        AlertDialog(
            onDismissRequest = { c.dismissConfirm() },
            title = { Text(q.title, style = MaterialTheme.typography.headlineSmall.byContent()) },
            text = if (q.message.isNotEmpty()) ({ Text(q.message, style = MaterialTheme.typography.bodyMedium.byContent()) }) else null,
            confirmButton = {
                ActButton(q.action, act = Act.FILLED) { c.dismissConfirm(); q.onYes() }
            },
            dismissButton = { ActButton(q.cancel, act = Act.TEXT) { c.dismissConfirm() } },
            containerColor = MaterialTheme.colorScheme.surface
        )
    }
}
