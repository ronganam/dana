package io.github.ronganam.dana.data.screens

import io.github.ronganam.dana.data.models.AddonScreen
import io.github.ronganam.dana.data.models.ScreenRef
import io.github.ronganam.dana.data.network.ApiJson
import java.io.File
import java.security.MessageDigest

/**
 * The last answer of each add-on screen (by user, add-on, screen and params),
 * so a screen opens at once with what it showed before while the fresh answer
 * comes (`AddonScreensController`). In memory, and in [dir] (the app's cache
 * folder; null: memory only) so it survives the app being closed. Kept as the
 * server's JSON text, read with [ScreensApi.parse]. Answers older than
 * [MAX_AGE_MS] are not given; the newest [MAX_KEPT] are kept.
 */
class ScreenCache(private val dir: File?, private val clock: () -> Long = System::currentTimeMillis) {

    /** A kept answer and when it came (epoch ms). */
    data class Entry(val screen: AddonScreen, val savedAt: Long)

    private val memory = object : LinkedHashMap<String, Entry>(16, 0.75f, true) {
        override fun removeEldestEntry(eldest: MutableMap.MutableEntry<String, Entry>?): Boolean = size > MAX_KEPT
    }

    /** The answer kept for [ref] seen by [user], or null (none, too old, unreadable). */
    @Synchronized
    fun get(user: String, ref: ScreenRef): Entry? {
        val key = key(user, ref)
        val e = memory[key] ?: readFile(key)?.also { memory[key] = it } ?: return null
        return e.takeIf { clock() - it.savedAt <= MAX_AGE_MS }
    }

    /** Keep [screen] for [ref] seen by [user]; [json] is the server's answer as text (what the file keeps). */
    @Synchronized
    fun put(user: String, ref: ScreenRef, screen: AddonScreen, json: String) {
        val key = key(user, ref)
        val at = clock()
        memory[key] = Entry(screen, at)
        val d = dir ?: return
        runCatching {
            d.mkdirs()
            File(d, key).writeText("$at\n$json")
            d.listFiles()?.sortedByDescending { it.lastModified() }?.drop(MAX_KEPT)?.forEach { it.delete() }
        }
    }

    /** Forget every kept answer (the account or the server changed). */
    @Synchronized
    fun clear() {
        memory.clear()
        dir?.listFiles()?.forEach { it.delete() }
    }

    private fun readFile(key: String): Entry? {
        val f = File(dir ?: return null, key)
        if (!f.isFile) return null
        return runCatching {
            val text = f.readText()
            val nl = text.indexOf('\n')
            Entry(ScreensApi.parse(ApiJson.parseToJsonElement(text.substring(nl + 1))), text.substring(0, nl).toLong())
        }.getOrNull()
    }

    companion object {
        /** Older than this, a kept answer is not shown (a day's trains, yesterday's). */
        const val MAX_AGE_MS = 12 * 60 * 60 * 1000L
        const val MAX_KEPT = 24

        fun key(user: String, ref: ScreenRef): String {
            val params = ref.params.toSortedMap().entries.joinToString("&") { "${it.key}=${it.value}" }
            val digest = MessageDigest.getInstance("SHA-256").digest("$user\u0000${ref.addon}\u0000${ref.id}\u0000$params".toByteArray())
            return digest.joinToString("") { "%02x".format(it) }.take(40) + ".json"
        }
    }
}
