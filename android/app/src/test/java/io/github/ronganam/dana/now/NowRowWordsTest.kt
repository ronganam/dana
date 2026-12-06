package io.github.ronganam.dana.now

import io.github.ronganam.dana.data.network.NowApi
import io.github.ronganam.dana.ui.screens.now.HomeModel
import io.github.ronganam.dana.ui.screens.now.NowLive
import io.github.ronganam.dana.ui.screens.now.NowModel
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

/** The words a Now row shows: its short who · when line, its one verb, a live session's line without raw commands. */
class NowRowWordsTest {

    private fun item(json: String) = NowApi.parse("""{"items":[$json]}""").items.single()

    @Test
    fun `the supporting line drops ago, phone numbers and repeats`() {
        val wa = item("""{"id":"n:1","kind":"notification","source":"WhatsApp · +972 50-123 4567 · 29 min ago","title":"Are you coming?","why":"+972 50-123 4567 is waiting for an answer"}""")
        assertEquals("WhatsApp · 29 min", NowModel.shortMeta(wa))
        val named = item("""{"id":"n:2","kind":"notification","source":"WhatsApp · Gal · 2 h ago","title":"Are you coming?","why":"Gal is waiting for an answer"}""")
        assertEquals("WhatsApp · Gal · 2 h", NowModel.shortMeta(named))
        // A part the title already says goes.
        val call = item("""{"id":"s:1","kind":"suggestion","source":"Call · Maya · 8h","title":"Call Maya back","ref":{"type":"call","id":"c"}}""")
        assertEquals("Call · 8h", NowModel.shortMeta(call))
        // Only a kind word: the short why instead.
        val review = item("""{"id":"r:1","kind":"review","source":"Review","title":"This week","why":"3 changes to apply"}""")
        assertEquals("3 changes to apply", NowModel.shortMeta(review))
    }

    @Test
    fun `phones are recognised, words are not`() {
        assertTrue(NowModel.looksLikePhone("+972 50-123 4567"))
        assertTrue(NowModel.looksLikePhone("+97250…"))
        assertFalse(NowModel.looksLikePhone("29 min"))
        assertFalse(NowModel.looksLikePhone("Gal"))
    }

    @Test
    fun `the row's verb is short and an approval only opens`() {
        val sug = item("""{"id":"s:1","kind":"suggestion","source":"Call","title":"x","primary":{"action":"remind","label":"Remind me in the car"}}""")
        assertEquals("Remind", NowModel.rowVerb(sug, sug.primary!!, null))
        val rem = item("""{"id":"t:1","kind":"reminder","source":"Reminder","title":"x","primary":{"action":"done","label":"Done"}}""")
        assertEquals("Done", NowModel.rowVerb(rem, rem.primary!!, null))
        val appr = item("""{"id":"a:1","kind":"approval","source":"Chat","title":"Send a WhatsApp to Gal","primary":{"action":"open","label":"Open","client":true}}""")
        assertEquals("Review", NowModel.rowVerb(appr, appr.primary!!, null))
    }

    @Test
    fun `a live line never shows a command or a path`() {
        assertEquals("Working", NowLive.friendlyLine("Running cd /tmp/claude-1000/work && npm test"))
        assertEquals("Running the tests · step 2/4", NowLive.friendlyLine("Running the tests · step 2/4"))
        assertEquals("Fix the login bug: Working", NowLive.friendlyLine("Fix the login bug: Running cd /tmp/x && make"))
        assertEquals(
            "עדכון האתר: Editing index.html · Fix the login bug: Working",
            NowLive.friendlyLine("עדכון האתר: Editing index.html · Fix the login bug: Running cd /tmp/claude-1000/work && npm test -- --watch=false")
        )
        assertEquals("Working", NowLive.friendlyLine("/home/x/site/index.html"))
        assertEquals("", NowLive.friendlyLine(""))
    }

    @Test
    fun `home tiles keep at least 180dp each`() {
        assertEquals(2, HomeModel.columns(443f))
        assertEquals(4, HomeModel.columns(760f))
    }
}
