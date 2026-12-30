package io.github.ronganam.dana.push

import io.github.ronganam.dana.data.network.ApiJson
import kotlinx.serialization.json.JsonObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

/** The shade follows the server's one list (server docs/shade.md): what goes, what is drawn, what stays away. */
class ShadeTest {
    private fun json(s: String) = ApiJson.parseToJsonElement(s) as JsonObject
    private val state = ShadeState.from(json(javaClass.classLoader!!.getResource("shade_web.json")!!.readText()))!!

    private fun need(key: String, rev: Int = 0, elsewhere: Boolean = false) = ShadeNeed(key = key, title = key, rev = rev, elsewhere = elsewhere)
    private fun state(vararg n: ShadeNeed) = ShadeState(at = AT, count = n.size, needs = n.toList())
    private fun active(key: String, at: Long = ShadeState.millis(AT) - 1000) = ShadePlan.Active(key, at, key, 1)

    @Test
    fun `the server's state reads`() {
        assertEquals(5, state.count)
        assertEquals(listOf("task:7", "loop:3", "loop:4", "note:abc", "notif:n1"), state.needs.map { it.key })
        assertEquals(ShadeAct("task:7", "done", "Done"), state.needs[0].acts.single())
        assertEquals("+10000000000", state.needs[2].phone)
        assertEquals(2, state.needs[3].rev)
        assertTrue(state.needs[4].elsewhere)
        assertEquals("Trains to Oak Street", state.news.first().title)
        assertTrue(ShadeState.millis(state.news.first().at) > 0)
        assertEquals("nowhere of its own to open: its card on the Day", "/now/note:abc", state.needs[3].place)
        assertEquals("/loops/3", state.needs[1].place)
        assertTrue(state.atMs > 0)
    }

    @Test
    fun `on a phone that shows nothing every need is drawn but the ones another app shows`() {
        val steps = ShadePlan.of(state, emptyList(), emptyMap(), draw = true)
        assertEquals(listOf("task:7", "loop:3", "loop:4", "note:abc"), steps.post.map { it.key })
        assertTrue(steps.cancel.isEmpty())
        // The same state again draws nothing: also not what the user swiped away.
        assertTrue(ShadePlan.of(state, emptyList(), steps.shown, draw = true).post.isEmpty())
    }

    @Test
    fun `a quiet notification is drawn once for each telling and goes with its news`() {
        fun n(id: String, rev: Int = 1) = ShadeNews(id, rev, AT, id)
        val first = ShadePlan.news(listOf(n("a"), n("b")), emptySet(), emptyMap(), draw = true)
        assertEquals(listOf("a", "b"), first.post.map { it.id })
        // "a" was swiped away and "b" told again; "c" is over.
        val next = ShadePlan.news(listOf(n("a"), n("b", 2)), setOf("b", "c"), first.shown, draw = true)
        assertEquals(listOf("b"), next.post.map { it.id })
        assertEquals(listOf("c"), next.cancel)
        // Dana is on the screen: nothing is drawn, nor counted as drawn.
        assertEquals(ShadePlan.NewsSteps(emptyList(), emptyList(), emptyMap()), ShadePlan.news(listOf(n("a")), emptySet(), emptyMap(), draw = false))
    }

    @Test
    fun `one handled anywhere goes`() {
        val steps = ShadePlan.of(state(need("a")), listOf(active("a"), active("b")), mapOf("a" to "0#${need("a").look}", "b" to "0#"), draw = true)
        assertEquals(listOf("b"), steps.cancel.map { it.key })
        assertTrue(steps.post.isEmpty())
        assertEquals(setOf("a"), steps.shown.keys)
    }

    @Test
    fun `one told after the list was made stays`() {
        val steps = ShadePlan.of(state(), listOf(active("new", ShadeState.millis(AT) + 5)), mapOf("new" to ShadePlan.JUST), draw = true)
        assertTrue(steps.cancel.isEmpty())
        assertEquals(mapOf("new" to ShadePlan.JUST), steps.shown)
    }

    @Test
    fun `a live activity goes by its own event`() {
        assertTrue(ShadePlan.of(state(), listOf(active("live:phone:a")), emptyMap(), draw = true).cancel.isEmpty())
        assertTrue(ShadePlan.of(state(need("live:phone:a")), emptyList(), emptyMap(), draw = true).post.isEmpty())
    }

    @Test
    fun `swiped away stays away until it is told again`() {
        assertTrue(ShadePlan.of(state(need("a", rev = 1)), emptyList(), mapOf("a" to "1"), draw = true).post.isEmpty())
        assertEquals(listOf("a"), ShadePlan.of(state(need("a", rev = 2)), emptyList(), mapOf("a" to "1"), draw = true).post.map { it.key })
        // Swiped away before the list with it came: its push was seen.
        val seen = ShadePlan.of(state(need("a", rev = 1)), emptyList(), mapOf("a" to ShadePlan.JUST), draw = true)
        assertTrue(seen.post.isEmpty())
        assertTrue(seen.shown.getValue("a").startsWith("1#"))
    }

    @Test
    fun `one that says something else is drawn again in its place, and not when it was swiped away`() {
        val first = ShadePlan.of(state(need("a")), listOf(active("a")), mapOf("a" to ShadePlan.JUST), draw = true)
        assertTrue("as its push drew it", first.post.isEmpty())
        val changed = state(need("a").copy(title = "Answer Maya"))
        assertEquals(listOf("Answer Maya"), ShadePlan.of(changed, listOf(active("a")), first.shown, draw = true).post.map { it.title })
        assertTrue(ShadePlan.of(changed, emptyList(), first.shown, draw = true).post.isEmpty())
        // A conversation or a reminder draws its own, under its own tag.
        assertTrue(ShadePlan.of(changed, listOf(ShadePlan.Active("a", 1, "dana_conv:main", 1)), first.shown, draw = true).post.isEmpty())
    }

    @Test
    fun `a long list and one that could not be read whole take nothing away`() {
        val there = listOf(active("a"), active("b"))
        val marks = mapOf("a" to "0#x", "b" to "0#y", "swiped" to "0#z")
        val long = ShadePlan.of(state(need("a")).copy(count = 3, more = listOf("b", "swiped")), there, marks, draw = true)
        assertTrue(long.cancel.isEmpty())
        assertEquals(setOf("a", "b", "swiped"), long.shown.keys)
        val partial = ShadePlan.of(state().copy(partial = true), there, marks, draw = true)
        assertTrue(partial.cancel.isEmpty())
        assertEquals(marks, partial.shown)
        assertEquals(listOf("a", "b"), ShadePlan.of(state(), there, marks, draw = true).cancel.map { it.key })
    }

    @Test
    fun `a button says which telling of a note it answers`() {
        val ref = NeedRef.from(json("""{"lane":"need","need":"note:1","rev":2}"""), 5)!!
        assertEquals("note:1@2", ref.act)
        assertEquals("note:1", ref.key)
        assertEquals("loop:1", NeedRef.from(json("""{"lane":"need","need":"loop:1"}"""), 5)!!.act)
        assertEquals("note:abc@2", state.needs[3].acts.single().id)
    }

    @Test
    fun `with the app open nothing new is drawn, and it is when the app is left`() {
        val open = ShadePlan.of(state(need("a")), emptyList(), emptyMap(), draw = false)
        assertTrue(open.post.isEmpty() && open.shown.isEmpty())
        assertEquals(listOf("a"), ShadePlan.of(state(need("a")), emptyList(), open.shown, draw = true).post.map { it.key })
    }

    @Test
    fun `another app's own swiped away does not come back as Dana's`() {
        val first = ShadePlan.of(state(need("n", elsewhere = true)), emptyList(), emptyMap(), draw = true)
        assertTrue(ShadePlan.of(state(need("n")), emptyList(), first.shown, draw = true).post.isEmpty())
    }

    @Test
    fun `what is only good to know makes no notification of its own`() {
        assertEquals(1, ShadePlan.messages(json("""{"title":"a","lane":"need","need":"note:1"}""")).size)
        assertTrue(ShadePlan.messages(json("""{"title":"a","lane":"know"}""")).isEmpty())
        assertEquals("an older server's", 1, ShadePlan.messages(json("""{"title":"a"}""")).size)
        val several = json("""{"title":"3 things","items":[{"title":"a","lane":"need","need":"loop:1"},{"title":"b","lane":"know"},{"title":"c","lane":"off"}]}""")
        assertEquals(listOf("loop:1"), ShadePlan.messages(several).mapNotNull { NeedRef.from(it, 5)?.key })
        assertNull(NeedRef.from(json("""{"lane":"know","need":"note:1"}"""), 5))
    }

    private companion object { const val AT = "2030-01-01T10:00:00.500+00:00" }
}
