package io.github.ronganam.dana.data.pairing

import android.app.NotificationManager
import android.content.Context
import android.util.Log
import androidx.core.content.edit
import androidx.work.WorkManager
import io.github.ronganam.dana.data.money.MoneyCodes
import io.github.ronganam.dana.data.money.MoneySignals
import io.github.ronganam.dana.data.network.Me
import io.github.ronganam.dana.data.network.ServerConfig
import io.github.ronganam.dana.data.notifications.NotificationOutbox
import io.github.ronganam.dana.data.shopping.ShoppingSync
import io.github.ronganam.dana.data.signals.SignalSync
import io.github.ronganam.dana.data.sync.CallUploadStore
import io.github.ronganam.dana.data.sync.TaskActionQueue
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import java.io.File

/**
 * What the app keeps for the user it is paired as: the queues waiting for the
 * server (captured notifications, bank signals, signals, reminder and shopping
 * changes, call recordings) and the copies shown offline (the conversation,
 * the day, people's screens). It all stays over an Unpair and a 401, so the
 * same user pairing again loses nothing; pairing as another user, or with
 * another server, deletes it ([DevicePairing.store]) before the new token is
 * in place. The app's settings stay.
 */
object AccountData {
    private const val TAG = "AccountData"
    private const val KEY_LAST = "last_account"

    /** Files and folders under `filesDir` nothing keeps in memory. */
    private val FILES = listOf(
        "now_cache.json", "chat_history", "conversations.json", "live_activities.json", "app_icons_synced.txt", "call_recordings",
    )
    /** Folders under `cacheDir` (not the app's own update, nor the image loader's). */
    private val CACHES = listOf("addon_screens", "sent_screens", "project_files", "car", "uploads", "shared")
    /** Keys of the app's preferences that say something of the user, or of their events. */
    private val KEYS = listOf(
        "briefing_cache", "caller_card_cache", "zones_cache", "chat_session_id", "last_active_timestamp",
        "live_shown", "live_pending_select", "live_alert_id", "push_last_seq", "push_address",
    )
    private val PREFERENCES = listOf("suggestion_notifications", "reminder_suggestions", "inbox")
    /** Work queued for the user (WorkManager tags each request with its class). */
    private val WORK = listOf(
        "data.sync.CallUploadWorker", "data.sync.CallResultWorker", "data.sync.PastRecordingsWorker",
        "data.notifications.SnoozeReturnWorker", "share.SharedAudioNoteWorker",
        "push.IdeaWorker", "push.AnswerWorker", "push.SayAnswerWorker",
    ).map { "io.github.ronganam.dana.$it" }

    private val lock = Any()
    private val _changed = MutableStateFlow(0)
    /** Counts the times another user's data was deleted: what is on screen then is theirs, and starts over. */
    val changed: StateFlow<Int> = _changed.asStateFlow()

    /** Which user's data is kept now; taken when something starts to keep a copy ([keep]). */
    @Volatile
    var generation = 0
        private set

    /** Run [write] unless the data it belongs to ([generation] when it was read) was deleted meanwhile. */
    fun keep(generation: Int, write: () -> Unit) = synchronized(lock) { if (generation == this.generation) write() }

    /** A user of a server by their id; by the name only when there is no id (names are not unique, and can change). */
    private fun key(url: String, id: String, name: String): String? = when {
        url.isBlank() -> null
        id.isNotBlank() -> "$url\nid\n$id"
        name.isNotBlank() -> "$url\nname\n$name"
        else -> null
    }

    /** The user paired now, else the last one; null when not known. An older app kept no id with the pairing, nor whose it was after Unpair: [Me] knows. */
    private fun last(context: Context): String? {
        val config = ServerConfig.load(context)
        if (!config.isConfigured) ServerConfig.prefs(context).getString(KEY_LAST, null)?.let { return it }
        val device = DevicePairing.device(context)
        val me = Me.cached(context)
        return key(config.url, device?.userId.orEmpty().ifBlank { me?.id.orEmpty() }, device?.userName.orEmpty().ifBlank { me?.name.orEmpty() })
    }

    /** Unpaired: note whose data stays here. */
    internal fun remember(context: Context) {
        val account = last(context)
        ServerConfig.prefs(context).edit(commit = true) { putString(KEY_LAST, account) }
    }

    /** Pairing as the user of [device] on [serverUrl]: delete what is kept unless it is theirs. True when it was deleted. */
    internal fun pairing(context: Context, serverUrl: String, device: PairedDevice): Boolean {
        val before = ServerConfig.load(context)
        val same = last(context).let { it != null && it == key(ServerConfig.normalize(serverUrl), device.userId, device.userName) }
        // An app that never had a server keeps nothing of anyone.
        if (same || before.url.isBlank()) return false
        // No token while it goes, so nothing queued for the one user is sent as the other.
        ServerConfig.save(context, before.url, "")
        forget(context.applicationContext)
        return true
    }

    /** The new pairing is in place after [pairing] deleted the old user's data. */
    internal fun announce() { _changed.value++ }

    private fun forget(context: Context) {
        Log.i(TAG, "Another user: deleting what was kept for the last one")
        system("work") { WorkManager.getInstance(context).let { wm -> WORK.forEach { wm.cancelAllWorkByTag(it) } } }
        NotificationOutbox.clear(context)
        MoneySignals.clear(context)
        MoneyCodes.clear(context)
        SignalSync.queue(context).clear()
        TaskActionQueue.clear(context)
        ShoppingSync.forget(context)
        CallUploadStore.clear(context)
        synchronized(lock) {
            generation++
            FILES.forEach { File(context.filesDir, it).deleteRecursively() }
            CACHES.forEach { File(context.cacheDir, it).deleteRecursively() }
        }
        Me.forget(context)
        ServerConfig.prefs(context).edit(commit = true) { KEYS.forEach { remove(it) } }
        PREFERENCES.forEach { name -> context.getSharedPreferences(name, Context.MODE_PRIVATE).edit(commit = true) { clear() } }
        system("notifications") { context.getSystemService(NotificationManager::class.java)?.cancelAll() }
    }

    private fun system(what: String, run: () -> Unit) {
        runCatching(run).onFailure { Log.w(TAG, "Couldn't clear the $what: ${it.message}") }
    }
}
