package io.github.ronganam.dana.people

import io.github.ronganam.dana.data.models.Person
import io.github.ronganam.dana.data.models.PersonBrief
import io.github.ronganam.dana.data.models.PersonStats
import io.github.ronganam.dana.ui.screens.people.attentionTags
import io.github.ronganam.dana.ui.screens.people.contactSentence
import io.github.ronganam.dana.ui.screens.people.rowLine
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

/** People's words (android docs/people.md): a row's one supporting line and the page's one sentence. Made-up people. */
class PeopleWordsTest {
    private val robin = Person(id = "p1", name = "Robin Example", relation = "Sister")

    @Test fun attentionInWords() {
        val p = robin.copy(openTasks = 2, birthdayInDays = 3, stats = PersonStats(drifting = true, daysSince = 40))
        assertEquals(listOf("Birthday in 3 days", "2 open", "Quiet for 40 days"), p.attentionTags())
        assertEquals("Birthday tomorrow", robin.copy(birthdayInDays = 1).attentionTags().single())
    }

    @Test fun oneSupportingLine() {
        val needs = robin.copy(openTasks = 1)
        assertEquals("1 open", needs.rowLine(attention = true))
        val calm = robin.copy(brief = PersonBrief(points = listOf("Moving flats in May")))
        assertEquals("Sister · Moving flats in May", calm.rowLine(attention = false))
        assertEquals("", Person(name = "Gal").rowLine(attention = false))
    }

    @Test fun oneSentenceInsteadOfAStatStrip() {
        assertEquals("No contact yet.", Person(name = "Maya").contactSentence())
        val p = robin.copy(stats = PersonStats(calls = 12, messages = 1, typicalGapDays = 7.0, lastContactAt = "2020-03-05T10:00:00+00:00", lastContactKind = "call"))
        val s = p.contactSentence()
        assertTrue(s, s.startsWith("Last in touch "))
        assertTrue(s, s.contains(" by call, usually weekly."))
        assertTrue(s, s.endsWith(" 12 calls and 1 chat so far."))
    }
}
