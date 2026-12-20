package io.github.ronganam.dana.screens

import io.github.ronganam.dana.data.models.ScreenRef
import io.github.ronganam.dana.data.network.ApiJson
import io.github.ronganam.dana.data.screens.ScreenCache
import io.github.ronganam.dana.data.screens.ScreensApi
import kotlinx.serialization.json.jsonObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Test
import java.nio.file.Files

/** The kept answers that let an add-on screen open at once: per user and params, on disk, until too old. */
class ScreenCacheTest {

    private val json: String by lazy {
        val text = ScreenCacheTest::class.java.classLoader!!.getResource("screens_web.json")!!.readText()
        ApiJson.parseToJsonElement(text).jsonObject.getValue("screen").toString()
    }
    private val screen by lazy { ScreensApi.parse(ApiJson.parseToJsonElement(json)) }

    @Test
    fun keepsAnAnswerPerUserAndParamsAndOnDisk() {
        val dir = Files.createTempDirectory("screens").toFile()
        var now = 1_000_000L
        val cache = ScreenCache(dir) { now }
        val ref = ScreenRef("garden", "beds", mapOf("b" to "2", "a" to "1"))
        cache.put("robin", ref, screen, json)
        assertEquals(screen, cache.get("robin", ScreenRef("garden", "beds", mapOf("a" to "1", "b" to "2")))!!.screen)
        assertNull("another user's answer is not shown", cache.get("gal", ref))
        assertNull("other params are another answer", cache.get("robin", ScreenRef("garden", "beds")))

        val again = ScreenCache(dir) { now }
        val e = again.get("robin", ref)
        assertNotNull("read back from disk after the app closed", e)
        assertEquals("Garden", e!!.screen.title)
        assertEquals(1_000_000L, e.savedAt)

        now += ScreenCache.MAX_AGE_MS + 1
        assertNull("too old: not shown", again.get("robin", ref))
        again.clear()
        now = 1_000_000L
        assertNull("cleared, on disk too", ScreenCache(dir) { now }.get("robin", ref))
        dir.deleteRecursively()
    }

    @Test
    fun keepsOnlyTheNewest() {
        val dir = Files.createTempDirectory("screens").toFile()
        val cache = ScreenCache(dir)
        repeat(ScreenCache.MAX_KEPT + 5) { cache.put("robin", ScreenRef("garden", "beds", mapOf("n" to "$it")), screen, json) }
        assertEquals(ScreenCache.MAX_KEPT, dir.listFiles()!!.size)
        dir.deleteRecursively()
    }
}
