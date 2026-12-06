package io.github.ronganam.dana.shell

import io.github.ronganam.dana.ui.viewmodels.SearchController
import org.junit.Assert.assertEquals
import org.junit.Test
import java.time.LocalDate

/** A search result's line never shows a raw ISO date. */
class SearchWordsTest {
    private val today = LocalDate.of(2026, 12, 6)

    @Test
    fun isoDatesReadAsWords() {
        assertEquals("Due today · General", SearchController.subtitleWords("Due 2026-12-06 · General", today))
        assertEquals("Due tomorrow", SearchController.subtitleWords("Due 2026-12-07", today))
        assertEquals("Due yesterday", SearchController.subtitleWords("Due 2026-12-05", today))
        assertEquals("Due Sat 12 Dec", SearchController.subtitleWords("Due 2026-12-12", today))
        assertEquals("Called Thu 2 Jan 2025", SearchController.subtitleWords("Called 2025-01-02", today))
        assertEquals("today 14:30", SearchController.subtitleWords("2026-12-06T14:30:00+02:00", today))
        assertEquals("No date here", SearchController.subtitleWords("No date here", today))
    }
}
