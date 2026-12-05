package io.github.ronganam.dana.wear.speech

import io.github.ronganam.dana.wear.data.PhoneHandoff
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

/** When the watch reads a reply aloud vs offers "Open on phone", plus the hand-off deep link. */
class SpeakRuleTest {

    @Test
    fun plainStripsMarkdownAndCode() {
        val md = """
            ## Summary
            - **Done** with [the train](https://example.com/t)
            > Check `status`
            ```bash
            echo hidden
            ```
        """.trimIndent()
        assertEquals("Summary Done with the train Check status", SpeakRule.plain(md))
        assertEquals(7, SpeakRule.words(md))
        assertEquals(0, SpeakRule.words("   ```code```  "))
    }

    @Test
    fun shouldSpeakRespectsSettingSpokenSilenceAndLength() {
        val short = "Lights in the living room are off."
        assertTrue(SpeakRule.shouldSpeak(enabled = true, spoken = true, silenced = false, reply = short))
        assertFalse(SpeakRule.shouldSpeak(enabled = false, spoken = true, silenced = false, reply = short))
        assertFalse(SpeakRule.shouldSpeak(enabled = true, spoken = false, silenced = false, reply = short))
        assertFalse(SpeakRule.shouldSpeak(enabled = true, spoken = true, silenced = true, reply = short))
        assertFalse(SpeakRule.shouldSpeak(enabled = true, spoken = true, silenced = false, reply = "   "))

        val exactLimit = (1..SpeakRule.MAX_WORDS).joinToString(" ") { "word$it" }
        val overLimit = (1..SpeakRule.MAX_WORDS + 1).joinToString(" ") { "word$it" }
        assertTrue(SpeakRule.shouldSpeak(enabled = true, spoken = true, silenced = false, reply = exactLimit))
        assertFalse(SpeakRule.shouldSpeak(enabled = true, spoken = true, silenced = false, reply = overLimit))
    }

    @Test
    fun isLongTriggersOnWordCountOrTruncation() {
        val exactLimit = (1..SpeakRule.MAX_WORDS).joinToString(" ") { "word$it" }
        val overLimit = (1..SpeakRule.MAX_WORDS + 1).joinToString(" ") { "word$it" }
        assertFalse(SpeakRule.isLong("All set."))
        assertFalse(SpeakRule.isLong(exactLimit))
        assertTrue(SpeakRule.isLong(overLimit))
        assertTrue(SpeakRule.isLong("Short reply that was cut…"))
        assertTrue(SpeakRule.isLong("Cut with space…   "))
    }

    @Test
    fun languageDetectsHebrewVersusDefault() {
        assertEquals("he", SpeakRule.languageOf("כיביתי את האור בסלון"))
        assertNull(SpeakRule.languageOf("Turned off the living room light"))
        assertEquals("he", SpeakRule.languageOf("הודעה ל-Gal נשלחה"))
        assertNull(SpeakRule.languageOf("Sent message to גל right now"))
        assertNull(SpeakRule.languageOf("12:30"))
    }

    @Test
    fun phoneHandoffThreadLink() {
        assertEquals("dana://thread", PhoneHandoff.threadLink(null))
        assertEquals("dana://thread", PhoneHandoff.threadLink(""))
        assertEquals("dana://thread", PhoneHandoff.threadLink("main"))
        assertEquals("dana://thread/session_42", PhoneHandoff.threadLink("session_42"))
    }
}
