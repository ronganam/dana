package io.github.ronganam.dana.data.network

import android.content.SharedPreferences
import java.util.concurrent.ConcurrentHashMap

/**
 * The app's preferences as the assistant sheet's own process (`:session`) uses
 * them. The app writes the file whole from what it has in memory, so a second
 * process writing it too brings back what the app changed meanwhile (a token
 * from before pairing again, a setting). Here [file] is opened again for each
 * read, which picks up what the app wrote, and an edit stays in this process:
 * it is read back until the app writes another value under that key.
 */
class SheetPrefs(private val file: () -> SharedPreferences) : SharedPreferences {
    /** A value set here (null: removed) and the one the file had then. */
    private class Own(val value: Any?, val before: Any?)
    private val own = ConcurrentHashMap<String, Own>()

    private fun value(key: String): Any? {
        val kept = file().all[key]
        val mine = own[key] ?: return kept
        if (mine.before == kept) return mine.value
        own.remove(key, mine)
        return kept
    }

    override fun getAll(): MutableMap<String, *> {
        val keys = file().all.keys + own.keys
        return keys.associateWith { value(it) }.filterValues { it != null }.toMutableMap()
    }

    override fun getString(key: String, defValue: String?): String? = value(key) as String? ?: defValue
    @Suppress("UNCHECKED_CAST")
    override fun getStringSet(key: String, defValues: Set<String>?): Set<String>? = value(key) as Set<String>? ?: defValues
    override fun getInt(key: String, defValue: Int): Int = value(key) as Int? ?: defValue
    override fun getLong(key: String, defValue: Long): Long = value(key) as Long? ?: defValue
    override fun getFloat(key: String, defValue: Float): Float = value(key) as Float? ?: defValue
    override fun getBoolean(key: String, defValue: Boolean): Boolean = value(key) as Boolean? ?: defValue
    override fun contains(key: String): Boolean = value(key) != null
    override fun registerOnSharedPreferenceChangeListener(l: SharedPreferences.OnSharedPreferenceChangeListener?) =
        file().registerOnSharedPreferenceChangeListener(l)
    override fun unregisterOnSharedPreferenceChangeListener(l: SharedPreferences.OnSharedPreferenceChangeListener?) =
        file().unregisterOnSharedPreferenceChangeListener(l)

    override fun edit(): SharedPreferences.Editor = object : SharedPreferences.Editor {
        private val changes = LinkedHashMap<String, Any?>()
        private var clear = false
        private fun put(key: String, value: Any?) = apply { changes[key] = value }
        override fun putString(key: String, value: String?) = put(key, value)
        override fun putStringSet(key: String, values: Set<String>?) = put(key, values?.toSet())
        override fun putInt(key: String, value: Int) = put(key, value)
        override fun putLong(key: String, value: Long) = put(key, value)
        override fun putFloat(key: String, value: Float) = put(key, value)
        override fun putBoolean(key: String, value: Boolean) = put(key, value)
        override fun remove(key: String) = put(key, null)
        override fun clear() = apply { clear = true }
        override fun commit(): Boolean {
            val kept = file().all
            if (clear) (kept.keys + own.keys).forEach { own[it] = Own(null, kept[it]) }
            changes.forEach { (key, value) -> own[key] = Own(value, kept[key]) }
            return true
        }
        override fun apply() { commit() }
    }
}
