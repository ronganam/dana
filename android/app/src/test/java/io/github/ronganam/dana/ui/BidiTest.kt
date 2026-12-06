package io.github.ronganam.dana.ui

import androidx.compose.ui.text.style.TextAlign
import io.github.ronganam.dana.ui.components.contentEdge
import io.github.ronganam.dana.ui.components.isRtlText
import io.github.ronganam.dana.ui.components.isolateRtlRuns
import io.github.ronganam.dana.ui.components.quoted
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class BidiTest {
    @Test
    fun `direction comes from the first strong character`() {
        assertTrue(isRtlText("לשלם ארנונה"))
        // An emoji or a number first doesn't decide it.
        assertTrue(isRtlText("📝 לשלם"))
        assertTrue(isRtlText("3% חלב"))
        assertFalse(isRtlText("Pay the bill ארנונה"))
        assertFalse(isRtlText(""))
        // A row keeps one left text edge whatever the title's language (docs/design.md §4).
        assertEquals(TextAlign.Left, contentEdge("📝 לשלם"))
        assertEquals(TextAlign.Left, contentEdge("Milk"))
    }

    @Test
    fun `names inside chrome sentences are isolated`() {
        assertEquals("‘⁨חלב⁩’", quoted("חלב"))
        assertEquals("Send a message to ⁨דן כהן⁩?", isolateRtlRuns("Send a message to דן כהן?"))
        assertEquals("No Hebrew here", isolateRtlRuns("No Hebrew here"))
        // The server already isolated it: left alone.
        val done = "Delete ⁨חלב⁩?"
        assertEquals(done, isolateRtlRuns(done))
    }
}
