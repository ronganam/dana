package io.github.ronganam.dana.push

import android.content.Context
import android.util.Log
import io.github.ronganam.dana.data.network.ApiJson
import kotlinx.serialization.builtins.MapSerializer
import kotlinx.serialization.builtins.serializer
import java.io.File

/**
 * The "Dana" conversations on show, by session (`filesDir/conversations.json`), so the next push,
 * reply or answer appends to what the notification already holds. Read and written only in the
 * app's main process (push catch-up and [ConversationReceiver]).
 */
internal object ConversationStore {
    private const val TAG = "ConversationStore"
    private const val FILE = "conversations.json"
    private val serializer = MapSerializer(String.serializer(), Conversation.serializer())

    /** Change session [sessionId]'s conversation under the lock ([change] null = forget it); returns what was stored. */
    @Synchronized
    fun update(context: Context, sessionId: String, change: (Conversation?) -> Conversation?): Conversation? {
        val all = load(context).toMutableMap()
        val next = change(all[sessionId])
        if (next == null) all.remove(sessionId) else all[sessionId] = next
        save(context, all)
        return next
    }

    @Synchronized
    fun get(context: Context, sessionId: String): Conversation? = load(context)[sessionId]

    private fun file(context: Context) = File(context.filesDir, FILE)

    private fun load(context: Context): Map<String, Conversation> = try {
        file(context).takeIf { it.exists() }?.readText()?.let { ApiJson.decodeFromString(serializer, it) }.orEmpty()
    } catch (e: Exception) {
        Log.w(TAG, "Unreadable conversations; starting over", e)
        emptyMap()
    }

    private fun save(context: Context, all: Map<String, Conversation>) {
        try {
            file(context).writeText(ApiJson.encodeToString(serializer, all))
        } catch (e: Exception) {
            Log.w(TAG, "Couldn't keep the conversations", e)
        }
    }
}
