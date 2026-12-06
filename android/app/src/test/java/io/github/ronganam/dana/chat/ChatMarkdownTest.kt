package io.github.ronganam.dana.chat

import androidx.compose.ui.text.LinkAnnotation
import io.github.ronganam.dana.ui.screens.MarkdownBlock
import io.github.ronganam.dana.ui.screens.parseInlineMarkdown
import io.github.ronganam.dana.ui.screens.parseMarkdown
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

/** A reply's markdown as the conversation draws it (lists, bold, links; code only for real code). */
class ChatMarkdownTest {
    @Test
    fun `numbered and bullet lists, headings and paragraphs`() {
        val blocks = parseMarkdown("## Tomorrow\n1. **Meet Noa** at 9:30\n2) Buy flowers\n- Call Dad\nThat's all.")
        assertEquals(MarkdownBlock.Heading::class, blocks[0]::class)
        val first = blocks[1] as MarkdownBlock.NumberedItem
        assertEquals("1", first.number)
        assertEquals("Meet Noa at 9:30", first.text.text)
        assertEquals("2", (blocks[2] as MarkdownBlock.NumberedItem).number)
        assertEquals("Call Dad", (blocks[3] as MarkdownBlock.BulletItem).text.text)
        assertEquals("That's all.", (blocks[4] as MarkdownBlock.Paragraph).text.text)
    }

    @Test
    fun `links become clickable, markdown and bare`() {
        val s = parseInlineMarkdown("See [the day](https://example.com/day) or https://example.org/x.")
        assertEquals("See the day or https://example.org/x.", s.text)
        val urls = s.getLinkAnnotations(0, s.length).map { (it.item as LinkAnnotation.Url).url }
        assertEquals(listOf("https://example.com/day", "https://example.org/x"), urls)
    }

    @Test
    fun `snake_case words stay as written, a code fence is code`() {
        assertEquals("run add_task now", parseInlineMarkdown("run add_task now").text)
        val blocks = parseMarkdown("```kotlin\nval x = 1\n```")
        val code = blocks.single() as MarkdownBlock.CodeBlock
        assertEquals("val x = 1", code.code)
        assertTrue(code.language == "kotlin")
    }
}
