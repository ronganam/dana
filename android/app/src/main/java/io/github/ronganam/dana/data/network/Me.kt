package io.github.ronganam.dana.data.network

import android.content.Context
import io.github.ronganam.dana.data.money.MoneyFormat
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import androidx.core.content.edit

/**
 * Who the app's token belongs to (`GET /api/me`): id, name, the addons
 * they have connected (`addons`), their languages and their currency (ISO
 * 4217, which [MoneyFormat] writes amounts in). Kept in `DanaPrefs` so places
 * that depend on an addon (Shopping) show the right thing at start and
 * offline. [addons] follows every save, so a place can appear or go as soon
 * as `/api/me` (or a 403 `not_connected`) says so.
 */
object Me {
    data class Info(
        val id: String,
        val name: String,
        val addons: Set<String>,
        val languages: List<String> = emptyList(),
        val currency: String? = null,
        /** The server turns speech into text with the words live: the phone's own recognizer isn't needed. */
        val liveSpeech: Boolean = false,
        /** Something tells Dana when the user is on a train: reminders can wait for it. */
        val train: Boolean = false
    ) {
        fun has(addon: String): Boolean = addon in addons
    }

    private const val KEY_ID = "me_id"
    private const val KEY_NAME = "me_name"
    private const val KEY_ADDONS = "me_addons"
    private const val KEY_LANGUAGES = "me_languages"
    private const val KEY_CURRENCY = "me_currency"
    private const val KEY_LIVE_SPEECH = "me_live_speech"
    private const val KEY_TRAIN = "me_train"

    private var live: MutableStateFlow<Set<String>>? = null

    /** The connected addons as they change (starts from the cached answer). */
    @Synchronized
    fun addons(context: Context): StateFlow<Set<String>> =
        (live ?: MutableStateFlow(cached(context)?.addons ?: emptySet()).also { live = it }).asStateFlow()

    fun cached(context: Context): Info? {
        val p = ServerConfig.prefs(context)
        val id = p.getString(KEY_ID, null) ?: return null
        fun list(key: String) = p.getString(key, "").orEmpty().split(',').filter { it.isNotBlank() }
        return Info(id, p.getString(KEY_NAME, "").orEmpty(), list(KEY_ADDONS).toSet(), list(KEY_LANGUAGES), p.getString(KEY_CURRENCY, null),
            p.getBoolean(KEY_LIVE_SPEECH, false), p.getBoolean(KEY_TRAIN, false))
            .also { MoneyFormat.use(it.currency) }
    }

    fun parse(answer: MeAnswer): Info? {
        val id = answer.id ?: return null
        return Info(id, answer.name, answer.addons.toSet(), answer.languages, answer.currency, answer.speech?.live == true, "train" in answer.moments)
    }

    /** Ask the server and remember the answer; null (keep the cached one) when it can't be read. */
    suspend fun fetch(context: Context, api: ApiService): Info? = try {
        parse(api.devices.me())?.also { save(context, it) }
    } catch (e: CancellationException) {
        throw e
    } catch (e: Exception) {
        android.util.Log.w("Me", "Couldn't read /api/me: ${e.message}")
        null
    }

    fun save(context: Context, info: Info) {
        ServerConfig.prefs(context).edit {
            putString(KEY_ID, info.id)
            putString(KEY_NAME, info.name)
            putString(KEY_ADDONS, info.addons.sorted().joinToString(","))
            putString(KEY_LANGUAGES, info.languages.joinToString(","))
            putString(KEY_CURRENCY, info.currency)
            putBoolean(KEY_LIVE_SPEECH, info.liveSpeech)
            putBoolean(KEY_TRAIN, info.train)
        }
        MoneyFormat.use(info.currency)
        live?.value = info.addons
    }

    /** Another user is paired now: nothing is known of them yet. */
    fun forget(context: Context) {
        ServerConfig.prefs(context).edit(commit = true) {
            listOf(KEY_ID, KEY_NAME, KEY_ADDONS, KEY_LANGUAGES, KEY_CURRENCY, KEY_LIVE_SPEECH, KEY_TRAIN).forEach { remove(it) }
        }
        live?.value = emptySet()
    }

    /** The server said the user lacks [addon] (403 `not_connected`): forget it until the next `/api/me`. */
    fun drop(context: Context, addon: String) {
        val info = cached(context) ?: return
        if (addon in info.addons) save(context, info.copy(addons = info.addons - addon))
    }

    /**
     * A 403 answer: when it is `not_connected`, forget the addon it names
     * (`addon`, else [fallback]) and say so.
     */
    fun dropIfNotConnected(context: Context, result: HttpResult, fallback: String): Boolean {
        if (result.code != 403) return false
        val json = result.json()
        if (json.text("error") != "not_connected") return false
        drop(context, json.text("addon") ?: fallback)
        return true
    }
}
