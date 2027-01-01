package io.github.ronganam.dana.testing

import android.content.Context
import android.content.ContextWrapper
import android.content.SharedPreferences
import java.io.File

/** An app context for JVM tests: real files under [files], preferences in memory (one set a name). */
class FakeContext(private val files: File) : ContextWrapper(null) {
    private val prefs = HashMap<String, FakePrefs>()
    override fun getApplicationContext(): Context = this
    override fun getPackageName() = "io.github.ronganam.dana"
    override fun getFilesDir(): File = files
    override fun getCacheDir(): File = File(files, "cache").apply { mkdirs() }
    override fun getSystemService(name: String): Any? = null
    override fun getSharedPreferences(name: String?, mode: Int): SharedPreferences = synchronized(prefs) { prefs.getOrPut(name.orEmpty()) { FakePrefs() } }
}

/** Preferences in memory; an edit is stored when it is applied or committed. */
class FakePrefs : SharedPreferences {
    private val values = HashMap<String, Any?>()
    override fun getAll(): MutableMap<String, *> = synchronized(values) { HashMap(values) }
    private inline fun <reified T> value(key: String): T? = synchronized(values) { values[key] as T? }
    override fun getString(key: String, defValue: String?): String? = value<String>(key) ?: defValue
    override fun getStringSet(key: String, defValues: MutableSet<String>?): MutableSet<String>? = value<MutableSet<String>>(key) ?: defValues
    override fun getInt(key: String, defValue: Int): Int = value<Int>(key) ?: defValue
    override fun getLong(key: String, defValue: Long): Long = value<Long>(key) ?: defValue
    override fun getFloat(key: String, defValue: Float): Float = value<Float>(key) ?: defValue
    override fun getBoolean(key: String, defValue: Boolean): Boolean = value<Boolean>(key) ?: defValue
    override fun contains(key: String) = synchronized(values) { values.containsKey(key) }
    override fun registerOnSharedPreferenceChangeListener(l: SharedPreferences.OnSharedPreferenceChangeListener?) {}
    override fun unregisterOnSharedPreferenceChangeListener(l: SharedPreferences.OnSharedPreferenceChangeListener?) {}

    override fun edit(): SharedPreferences.Editor = object : SharedPreferences.Editor {
        private val changes = mutableListOf<(HashMap<String, Any?>) -> Unit>()
        private fun put(key: String, value: Any?) = apply { changes += { if (value == null) it.remove(key) else it[key] = value } }
        override fun putString(key: String, value: String?) = put(key, value)
        override fun putStringSet(key: String, value: MutableSet<String>?) = put(key, value)
        override fun putInt(key: String, value: Int) = put(key, value)
        override fun putLong(key: String, value: Long) = put(key, value)
        override fun putFloat(key: String, value: Float) = put(key, value)
        override fun putBoolean(key: String, value: Boolean) = put(key, value)
        override fun remove(key: String) = put(key, null)
        override fun clear() = apply { changes += { it.clear() } }
        override fun commit(): Boolean { synchronized(values) { changes.forEach { it(values) } }; changes.clear(); return true }
        override fun apply() { commit() }
    }
}
