package io.github.ronganam.dana.wear.data

import android.content.Context
import android.content.SharedPreferences
import androidx.core.content.edit
import io.github.ronganam.dana.protocol.PairAnswer
import java.util.UUID

class WearPrefs(context: Context) {
    private val prefs: SharedPreferences = context.getSharedPreferences("DanaWearPrefs", Context.MODE_PRIVATE)

    /** The server the watch is paired with ("" when it isn't; docs/wear.md → Pairing). */
    val serverUrl: String get() = prefs.getString("server_url", "") ?: ""

    /** The watch's own device token from its pairing. */
    val apiToken: String get() = prefs.getString("api_token", "") ?: ""

    /** The watch's device on the Devices page. */
    val deviceName: String get() = prefs.getString("device_name", "") ?: ""

    /** Whose watch it is (the pairing's user; "" before a pairing that said). */
    val userName: String get() = prefs.getString("user_name", "") ?: ""

    /** The server the phone is paired with, as its config last said ("" when it isn't). */
    var phoneServerUrl: String
        get() = prefs.getString("phone_server_url", "") ?: ""
        set(value) = prefs.edit { putString("phone_server_url", value) }

    /** Whether the watch has its own device and token. */
    fun isPaired(): Boolean = serverUrl.isNotEmpty() && apiToken.isNotEmpty()

    /** Store the watch's pairing with [server]. */
    fun savePairing(server: String, answer: PairAnswer) {
        prefs.edit {
            putString("server_url", server)
            putString("api_token", answer.token)
            putString("device_id", answer.device.id)
            putString("device_name", answer.device.name)
            putString("user_name", answer.user.name)
        }
    }

    var sessionId: String
        get() {
            var sid = prefs.getString("chat_session_id", "") ?: ""
            if (sid.isEmpty()) {
                sid = UUID.randomUUID().toString()
                prefs.edit().putString("chat_session_id", sid).apply()
            }
            return sid
        }
        set(value) = prefs.edit().putString("chat_session_id", value).apply()

    var cachedEvents: String
        get() = prefs.getString("cached_events", "[]") ?: "[]"
        set(value) = prefs.edit().putString("cached_events", value).apply()

    var cachedTasks: String
        get() = prefs.getString("cached_tasks", "[]") ?: "[]"
        set(value) = prefs.edit().putString("cached_tasks", value).apply()

    /** When the watch conversation last had activity (speak, send, reply). */
    var lastConversationActivityAt: Long
        get() = prefs.getLong("last_conversation_activity_at", 0L)
        set(value) = prefs.edit().putLong("last_conversation_activity_at", value).apply()

    /** Phone app version reported by the phone via /dana_config (0 = unknown). */
    var phoneVersionCode: Int
        get() = prefs.getInt("phone_version_code", 0)
        set(value) = prefs.edit().putInt("phone_version_code", value).apply()

    /** Read short replies to spoken turns aloud on the watch (default on; silenced mode / DND still wins). */
    var speakReplies: Boolean
        get() = prefs.getBoolean("speak_replies", true)
        set(value) = prefs.edit { putBoolean("speak_replies", value) }
}
