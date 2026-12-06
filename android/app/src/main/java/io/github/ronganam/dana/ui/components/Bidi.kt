package io.github.ronganam.dana.ui.components

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.takeOrElse
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.platform.LocalLayoutDirection
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.text.style.TextDirection
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.LayoutDirection
import androidx.compose.ui.unit.dp

/*
 * Mixed direction (docs/design.md §4): most content is Hebrew, the interface
 * is English. Chrome keeps the interface's direction; each content block
 * takes its own from its first strong character; a row's text column has
 * one edge, decided by its title; names inside chrome sentences are isolated.
 */

/**
 * A name inside a mixed line ("From the call with אמא · 2h ago"): Unicode
 * isolates (FSI … PDI) keep a Hebrew name from pulling the neighbouring
 * " · 2" into its right-to-left run (which rendered as "2 · אמאh ago").
 */
fun isolate(s: String) = "\u2068$s\u2069"

/** A title quoted inside a chrome sentence (‘ + FSI + title + PDI + ’), so the quotes land on the right sides. */
fun quoted(s: String) = "‘${isolate(s)}’"

private val RTL_RUN = Regex("[\\u0590-\\u08FF\\uFB1D-\\uFDFF\\uFE70-\\uFEFF][\\u0590-\\u08FF\\uFB1D-\\uFDFF\\uFE70-\\uFEFF\\s\\d.,'\"־-]*[\\u0590-\\u08FF\\uFB1D-\\uFDFF\\uFE70-\\uFEFF]|[\\u0590-\\u08FF\\uFB1D-\\uFDFF\\uFE70-\\uFEFF]")

/**
 * A chrome sentence that carries content it did not isolate itself (a server's
 * approval title "Send a WhatsApp message to דן כהן"): each right-to-left run
 * is isolated, so quotes, numbers and the "?" after it stay in place.
 */
fun isolateRtlRuns(s: String): String = if (s.none { isRtlChar(it) } || s.contains('\u2068')) s else RTL_RUN.replace(s) { isolate(it.value) }

private fun isRtlChar(ch: Char): Boolean = when (Character.getDirectionality(ch)) {
    Character.DIRECTIONALITY_RIGHT_TO_LEFT, Character.DIRECTIONALITY_RIGHT_TO_LEFT_ARABIC -> true
    else -> false
}

/** Whether [text] reads right to left: its first strong character is Hebrew, Arabic… (as `TextDirection.Content` decides). */
fun isRtlText(text: String): Boolean {
    // By code point: a surrogate half of an emoji ("📝 לשלם ארנונה") must not count as left to right.
    var i = 0
    while (i < text.length) {
        val cp = text.codePointAt(i)
        when (Character.getDirectionality(cp)) {
            Character.DIRECTIONALITY_RIGHT_TO_LEFT, Character.DIRECTIONALITY_RIGHT_TO_LEFT_ARABIC -> return true
            Character.DIRECTIONALITY_LEFT_TO_RIGHT -> if (Character.isLetterOrDigit(cp)) return false
        }
        i += Character.charCount(cp)
    }
    return false
}

/** A content style: the block takes its own direction from its first strong character. */
fun TextStyle.content(): TextStyle = copy(textDirection = TextDirection.Content)

/**
 * The edge a row's text column aligns to: always the interface's start (the
 * left), whatever the title's language (docs/design.md §4). A Hebrew title
 * still reads right to left inside its line (`TextDirection.Content`), but
 * every row of a list keeps one text edge next to its leading icon, so a
 * mixed list reads as one column. Only paragraphs (a message's body, a chat
 * bubble) take their own side. [title] is kept for the callers.
 */
@Suppress("UNUSED_PARAMETER")
fun contentEdge(title: String): TextAlign = TextAlign.Left

/** The same edge as an [Alignment.Horizontal] (for a row of icon + words under a title). */
@Composable
@Suppress("UNUSED_PARAMETER")
fun contentAlignment(title: String): Alignment.Horizontal = Alignment.Start

/**
 * A row's text column: [title] in its own direction, and [supporting] (its
 * one line, chrome or content) aligned to the title's edge, its own words
 * isolated in their direction. The leading slot and trailing action stay
 * where the row puts them. [supportingIcon] sits before the supporting words
 * in reading order of the interface (the moment glyph of a reminder).
 */
@Composable
fun ContentTitle(
    title: String,
    modifier: Modifier = Modifier,
    supporting: String? = null,
    titleStyle: TextStyle = MaterialTheme.typography.titleMedium,
    supportingStyle: TextStyle = MaterialTheme.typography.bodyMedium,
    titleColor: Color = Color.Unspecified,
    supportingColor: Color = Color.Unspecified,
    titleLines: Int = 1,
    supportingLines: Int = 1,
    supportingIcon: ImageVector? = null,
    titleModifier: Modifier = Modifier,
    onTitleLayout: ((androidx.compose.ui.text.TextLayoutResult) -> Unit)? = null
) {
    val edge = contentEdge(title)
    Column(modifier) {
        Text(
            title,
            style = titleStyle.copy(textDirection = TextDirection.Content, textAlign = edge),
            color = titleColor,
            maxLines = titleLines,
            overflow = TextOverflow.Ellipsis,
            onTextLayout = { onTitleLayout?.invoke(it) },
            modifier = titleModifier.fillMaxWidth()
        )
        if (!supporting.isNullOrEmpty()) SupportingLine(supporting, edge, style = supportingStyle, color = supportingColor, maxLines = supportingLines, icon = supportingIcon)
    }
}

/** A supporting line on [edge] (from [contentEdge]), with an optional glyph at its start. */
@Composable
fun SupportingLine(
    text: String,
    edge: TextAlign,
    modifier: Modifier = Modifier,
    style: TextStyle = MaterialTheme.typography.bodyMedium,
    color: Color = Color.Unspecified,
    maxLines: Int = 1,
    icon: ImageVector? = null
) {
    val words = @Composable { m: Modifier ->
        Text(
            text,
            style = style.copy(textDirection = TextDirection.Content, textAlign = edge),
            color = color,
            maxLines = maxLines,
            overflow = TextOverflow.Ellipsis,
            modifier = m
        )
    }
    if (icon == null) words(modifier.fillMaxWidth().padding(top = 2.dp))
    else {
        // The glyph stays at the start of its words; the pair sits on the title's edge.
        val right = edge == TextAlign.Right
        CompositionLocalProvider(LocalLayoutDirection provides LayoutDirection.Ltr) {
            Row(
                modifier.fillMaxWidth().padding(top = 2.dp),
                horizontalArrangement = if (right) Arrangement.spacedBy(5.dp, Alignment.End) else Arrangement.spacedBy(5.dp, Alignment.Start),
                verticalAlignment = Alignment.CenterVertically
            ) {
                Icon(icon, contentDescription = null, tint = color.takeOrElse { androidx.compose.material3.LocalContentColor.current }.copy(alpha = 0.9f), modifier = Modifier.size(15.dp))
                words(Modifier.weight(1f, fill = false))
            }
        }
    }
}
