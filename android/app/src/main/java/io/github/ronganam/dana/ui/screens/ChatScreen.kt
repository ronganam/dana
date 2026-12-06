package io.github.ronganam.dana.ui.screens

import androidx.compose.animation.core.LinearEasing
import androidx.compose.animation.core.RepeatMode
import androidx.compose.animation.core.StartOffset
import androidx.compose.animation.core.animateFloat
import androidx.compose.animation.core.infiniteRepeatable
import androidx.compose.animation.core.rememberInfiniteTransition
import androidx.compose.animation.core.tween
import androidx.compose.foundation.background
import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.widthIn
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.runtime.remember
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.graphicsLayer
import androidx.compose.ui.platform.LocalLayoutDirection
import androidx.compose.ui.text.AnnotatedString
import androidx.compose.ui.text.LinkAnnotation
import androidx.compose.ui.text.SpanStyle
import androidx.compose.ui.text.TextLinkStyles
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.font.FontStyle
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextDecoration
import androidx.compose.ui.text.style.TextDirection
import androidx.compose.ui.unit.LayoutDirection
import androidx.compose.ui.unit.dp
import io.github.ronganam.dana.ui.components.isRtlText
import io.github.ronganam.dana.ui.theme.DmMono
import io.github.ronganam.dana.ui.theme.circuitColors

/** Three accent dots while Dana is typing (the alphas are read in the layers: frames don't recompose). */
@Composable
fun TypingIndicator(modifier: Modifier = Modifier) {
    val transition = rememberInfiniteTransition(label = "typing")
    val alphas = (0 until 3).map { i ->
        transition.animateFloat(
            initialValue = 0.25f,
            targetValue = 1f,
            animationSpec = infiniteRepeatable(
                animation = tween(durationMillis = 600, easing = LinearEasing),
                repeatMode = RepeatMode.Reverse,
                initialStartOffset = StartOffset(i * 200)
            ),
            label = "dot_$i"
        )
    }
    Row(
        modifier = modifier.padding(vertical = 6.dp, horizontal = 8.dp),
        horizontalArrangement = Arrangement.spacedBy(6.dp),
        verticalAlignment = Alignment.CenterVertically
    ) {
        val color = MaterialTheme.colorScheme.primary
        alphas.forEach { a ->
            Box(Modifier.size(8.dp).graphicsLayer { alpha = a.value }.background(color, RoundedCornerShape(4.dp)))
        }
    }
}

sealed class MarkdownBlock {
    data class Paragraph(val text: AnnotatedString) : MarkdownBlock()
    data class Heading(val text: AnnotatedString, val level: Int) : MarkdownBlock()
    data class BulletItem(val text: AnnotatedString) : MarkdownBlock()
    /** "1. …": [number] as written. */
    data class NumberedItem(val number: String, val text: AnnotatedString) : MarkdownBlock()
    data class CodeBlock(val code: String, val language: String?) : MarkdownBlock()
}

private val BARE_URL = Regex("""https?://[^\s<>()\[\]]+[^\s<>()\[\].,;:!?'"]""")
private val NUMBERED = Regex("""^(\d{1,3})[.)]\s+(.*)$""")

/**
 * Inline markdown: **bold** / __bold__, *italic* / _italic_, `code` (in
 * [code]'s style, for real code only), [text](url) and bare http(s) links
 * (clickable, in [link]'s style).
 */
fun parseInlineMarkdown(
    text: String,
    code: SpanStyle = SpanStyle(fontFamily = DmMono),
    link: TextLinkStyles? = null
): AnnotatedString {
    val builder = AnnotatedString.Builder()
    var i = 0
    val n = text.length
    fun inner(s: String) = parseInlineMarkdown(s, code, link)
    while (i < n) {
        val ch = text[i]
        if (ch == '`') {
            val end = text.indexOf('`', i + 1)
            if (end != -1) {
                builder.pushStyle(code)
                builder.append(text.substring(i + 1, end))
                builder.pop()
                i = end + 1
                continue
            }
        }
        // [text](url)
        if (ch == '[') {
            val close = text.indexOf("](", i + 1)
            val paren = if (close != -1) text.indexOf(')', close + 2) else -1
            if (close != -1 && paren != -1 && !text.substring(i + 1, close).contains('\n')) {
                val url = text.substring(close + 2, paren).trim()
                if (url.startsWith("http://") || url.startsWith("https://")) {
                    builder.pushLink(LinkAnnotation.Url(url, link))
                    builder.append(inner(text.substring(i + 1, close)))
                    builder.pop()
                    i = paren + 1
                    continue
                }
            }
        }
        if (ch == 'h' && (text.startsWith("http://", i) || text.startsWith("https://", i))) {
            val m = BARE_URL.find(text, i)
            if (m != null && m.range.first == i) {
                builder.pushLink(LinkAnnotation.Url(m.value, link))
                builder.append(m.value)
                builder.pop()
                i = m.range.last + 1
                continue
            }
        }
        if (i + 1 < n && (ch == '*' || ch == '_') && text[i + 1] == ch) {
            val marker = "$ch$ch"
            val end = text.indexOf(marker, i + 2)
            if (end != -1) {
                builder.pushStyle(SpanStyle(fontWeight = FontWeight.SemiBold))
                builder.append(inner(text.substring(i + 2, end)))
                builder.pop()
                i = end + 2
                continue
            }
        }
        // *italic* / _italic_ (an underscore inside a word, snake_case, stays as it is)
        if ((ch == '*' || ch == '_') && i + 1 < n && !text[i + 1].isWhitespace() && (ch == '*' || i == 0 || !text[i - 1].isLetterOrDigit())) {
            val end = text.indexOf(ch, i + 1)
            if (end != -1 && !text[end - 1].isWhitespace()) {
                builder.pushStyle(SpanStyle(fontStyle = FontStyle.Italic))
                builder.append(inner(text.substring(i + 1, end)))
                builder.pop()
                i = end + 1
                continue
            }
        }
        builder.append(ch)
        i++
    }
    return builder.toAnnotatedString()
}

fun parseMarkdown(
    text: String,
    code: SpanStyle = SpanStyle(fontFamily = DmMono),
    link: TextLinkStyles? = null
): List<MarkdownBlock> {
    val blocks = mutableListOf<MarkdownBlock>()
    var inCodeBlock = false
    val codeContent = StringBuilder()
    var codeLanguage: String? = null
    fun inline(s: String) = parseInlineMarkdown(s, code, link)
    for (line in text.split("\n")) {
        val trimmed = line.trim()
        if (trimmed.startsWith("```")) {
            if (inCodeBlock) {
                blocks.add(MarkdownBlock.CodeBlock(codeContent.toString().trimEnd(), codeLanguage))
                codeContent.setLength(0)
                codeLanguage = null
                inCodeBlock = false
            } else {
                inCodeBlock = true
                codeLanguage = trimmed.substring(3).trim().ifEmpty { null }
            }
            continue
        }
        if (inCodeBlock) {
            codeContent.append(line).append("\n")
            continue
        }
        if (trimmed.isEmpty()) continue
        if (trimmed.startsWith("#")) {
            val hashes = trimmed.takeWhile { it == '#' }.length
            if (hashes in 1..6 && trimmed.getOrNull(hashes) == ' ') {
                blocks.add(MarkdownBlock.Heading(inline(trimmed.substring(hashes + 1).trim()), hashes))
                continue
            }
        }
        if (trimmed.startsWith("- ") || trimmed.startsWith("* ") || trimmed.startsWith("• ")) {
            blocks.add(MarkdownBlock.BulletItem(inline(trimmed.substring(2).trim())))
            continue
        }
        NUMBERED.find(trimmed)?.let { m ->
            blocks.add(MarkdownBlock.NumberedItem(m.groupValues[1], inline(m.groupValues[2])))
            return@let
        } ?: blocks.add(MarkdownBlock.Paragraph(inline(trimmed)))
    }
    if (inCodeBlock) blocks.add(MarkdownBlock.CodeBlock(codeContent.toString().trimEnd(), codeLanguage))
    return blocks
}

/**
 * A reply's markdown as text: paragraphs, headings (a step larger, semibold),
 * bullet and numbered lists, bold, links, and code (monospace on a tonal
 * surface, only for real code). Every block takes its own direction from its
 * first strong character (a Hebrew reply in an English interface, its
 * bullets on its own side).
 */
@Composable
fun MarkdownText(
    text: String,
    color: Color,
    style: TextStyle,
    modifier: Modifier = Modifier
) {
    val c = circuitColors
    val codeSurface = MaterialTheme.colorScheme.surfaceContainerHigh
    val codeStyle = SpanStyle(fontFamily = DmMono, background = codeSurface, fontSize = style.fontSize * 0.9f)
    val linkStyle = TextLinkStyles(SpanStyle(color = c.accent, textDecoration = TextDecoration.Underline))
    val blocks = remember(text, codeSurface, c.accent) { parseMarkdown(text, codeStyle, linkStyle) }
    val style = style.copy(textDirection = TextDirection.Content)
    Column(modifier = modifier, verticalArrangement = Arrangement.spacedBy(8.dp)) {
        blocks.forEach { block ->
            when (block) {
                is MarkdownBlock.Heading -> Text(
                    text = block.text,
                    color = color,
                    style = style.copy(fontSize = style.fontSize * (if (block.level <= 2) 1.15f else 1.05f), fontWeight = FontWeight.SemiBold),
                    modifier = Modifier.fillMaxWidth().padding(top = 4.dp)
                )
                is MarkdownBlock.BulletItem -> ListItem("•", block.text, color, style)
                is MarkdownBlock.NumberedItem -> ListItem("${block.number}.", block.text, color, style)
                is MarkdownBlock.CodeBlock -> Box(
                    Modifier
                        .fillMaxWidth()
                        .clip(RoundedCornerShape(12.dp))
                        .background(codeSurface)
                        .horizontalScroll(rememberScrollState())
                        .padding(12.dp)
                ) {
                    Text(
                        text = block.code,
                        color = color,
                        style = style.copy(textDirection = TextDirection.Ltr, fontFamily = DmMono, fontSize = style.fontSize * 0.85f)
                    )
                }
                is MarkdownBlock.Paragraph -> Text(text = block.text, color = color, style = style, modifier = Modifier.fillMaxWidth())
            }
        }
    }
}

/** A list item with its marker on the item's own side (a Hebrew item's bullet on the right). */
@Composable
private fun ListItem(marker: String, text: AnnotatedString, color: Color, style: TextStyle) {
    val dir = if (isRtlText(text.text)) LayoutDirection.Rtl else LayoutDirection.Ltr
    CompositionLocalProvider(LocalLayoutDirection provides dir) {
        Row(Modifier.padding(start = 4.dp), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            Text(marker, color = circuitColors.inkSoft, style = style.copy(fontFeatureSettings = "tnum", textDirection = TextDirection.Ltr), modifier = Modifier.widthIn(min = 12.dp))
            Text(text, color = color, style = style, modifier = Modifier.weight(1f))
        }
    }
}
