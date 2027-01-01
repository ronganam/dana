package io.github.ronganam.dana.data

import io.github.ronganam.dana.data.network.SheetPrefs
import io.github.ronganam.dana.testing.FakePrefs
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

/** The assistant sheet's process reads the app's preferences and never writes them. */
class SheetPrefsTest {
    private val app = FakePrefs()
    private val sheet = SheetPrefs { app }

    @Test fun whatTheAppWritesIsSeenAndWhatTheSheetWritesStaysHere() {
        app.edit().putString("api_token", "old").putBoolean("switch", true).apply()
        assertEquals("old", sheet.getString("api_token", null))

        sheet.edit().putLong("last_active_timestamp", 5).putBoolean("switch", false).apply()
        app.edit().putString("api_token", "new").apply()

        assertEquals("new", sheet.getString("api_token", null))
        assertEquals(5, sheet.getLong("last_active_timestamp", 0))
        assertFalse(sheet.getBoolean("switch", true))
        assertEquals(mapOf("api_token" to "new", "switch" to true), app.all)
    }

    @Test fun aNewerValueFromTheAppWins() {
        app.edit().putString("theme_tone", "day").apply()
        sheet.edit().putString("theme_tone", "evening").apply()
        assertEquals("evening", sheet.getString("theme_tone", null))
        app.edit().putString("theme_tone", "night").apply()
        assertEquals("night", sheet.getString("theme_tone", null))
    }

    @Test fun removedHereItIsGoneHereOnly() {
        app.edit().putString("live_shown", "{}").apply()
        sheet.edit().remove("live_shown").apply()
        assertFalse(sheet.contains("live_shown"))
        assertNull(sheet.all["live_shown"])
        assertTrue(app.contains("live_shown"))
    }
}
