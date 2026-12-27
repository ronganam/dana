package io.github.ronganam.dana.wear.tasks

import android.content.Context
import android.util.Log
import androidx.core.content.edit
import com.google.android.gms.wearable.Wearable
import io.github.ronganam.dana.protocol.DanaSnapshot
import io.github.ronganam.dana.protocol.ReminderTaken
import io.github.ronganam.dana.protocol.SnoozeRequest
import io.github.ronganam.dana.protocol.TaskStatusRequest
import io.github.ronganam.dana.protocol.WearJson
import io.github.ronganam.dana.protocol.WearPaths
import io.github.ronganam.dana.protocol.decodeOrNull
import io.github.ronganam.dana.wear.cards.SnapshotStore
import io.github.ronganam.dana.wear.data.PhoneNode
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.launch
import kotlinx.coroutines.suspendCancellableCoroutine
import kotlinx.serialization.Serializable
import kotlinx.serialization.builtins.ListSerializer
import kotlin.coroutines.resume

/** A Done or a snooze made on the watch: what goes to the phone, since when the phone has it ([sentAt], 0: not yet) and since when the server does ([takenAt], the phone's clock). */
@Serializable
data class OutboxItem(val taskId: String, val status: String = "", val snooze: SnoozeRequest? = null, val at: Long = 0, val sentAt: Long = 0, val takenAt: Long = 0) {
    val done: Boolean get() = status == COMPLETED

    /** What to send at [now]: a snooze by minutes counts from when it was made. */
    fun message(now: Long): Pair<String, String> {
        val s = snooze ?: return WearPaths.UPDATE_TASK_STATUS to TaskStatusRequest(taskId, status).encode()
        val left = s.minutes?.let { maxOf(1, it - ((now - at) / 60_000L).toInt()) }
        return WearPaths.SNOOZE_TASK to s.copy(minutes = left).encode()
    }

    companion object {
        const val COMPLETED = "completed"
        const val OPEN = "needs_action"
    }
}

/** The rules, without Android (`ReminderOutboxTest`). */
object OutboxRules {
    /** Without a word from the phone: a list read this long after an action is right, whatever it says. */
    private const val TRUST_PHONE_MS = 10 * 60_000L

    /** [items] with [item] in place of an earlier one of the same reminder. */
    fun with(items: List<OutboxItem>, item: OutboxItem): List<OutboxItem> = items.filter { it.taskId != item.taskId } + item

    /** The reminders the watch no longer shows, whatever the last snapshot says. */
    fun hidden(items: List<OutboxItem>): Set<String> = items.filter { it.done || it.snooze != null }.mapTo(HashSet()) { it.taskId }

    /** [items] once the phone said the server has one of them. */
    fun taken(items: List<OutboxItem>, t: ReminderTaken): List<OutboxItem> =
        items.map { if (it.taskId == t.taskId && it.status == t.status && it.sentAt > 0) it.copy(takenAt = t.at) else it }

    /** What is still needed once [snapshot] is here: all that wasn't sent, and what its reminders were read too early to know. */
    fun settle(items: List<OutboxItem>, snapshot: DanaSnapshot): List<OutboxItem> {
        val read = snapshot.agenda?.readAt?.takeIf { it > 0 } ?: snapshot.updatedAt
        val listed = snapshot.agenda?.reminders.orEmpty().mapTo(HashSet()) { it.id }
        return items.filter { i ->
            when {
                i.sentAt == 0L -> true
                i.takenAt > 0 -> read < i.takenAt
                i.done && read > i.sentAt && i.taskId !in listed -> false
                else -> read < i.sentAt + TRUST_PHONE_MS
            }
        }
    }
}

/**
 * Done and Snooze made on the watch, from the list, a tile or the alarm. Each is kept until the phone
 * took it, so one made with the phone out of reach is not lost: it goes when the phone is back in
 * reach, when a snapshot arrives, when the app opens or with the next one. Meanwhile the reminder is gone from
 * everything the watch shows ([hidden]).
 */
object ReminderOutbox {
    private const val TAG = "ReminderOutbox"
    private const val PREFS = "DanaWearPrefs"
    private const val KEY = "reminder_outbox"

    private val scope = CoroutineScope(SupervisorJob() + Dispatchers.Main.immediate)
    @Volatile private var items: List<OutboxItem>? = null
    private var sending = false
    /** The one on its way to the phone: it may be there already. */
    @Volatile private var onItsWay: OutboxItem? = null

    @Synchronized
    private fun load(context: Context): List<OutboxItem> = items ?: (context.getSharedPreferences(PREFS, Context.MODE_PRIVATE)
        .getString(KEY, null)?.let { ListSerializer(OutboxItem.serializer()).decodeOrNull(it) }.orEmpty()).also { items = it }

    @Synchronized
    private fun change(context: Context, how: (List<OutboxItem>) -> List<OutboxItem>) {
        val had = load(context)
        val next = how(had)
        if (next == had) return
        items = next
        context.getSharedPreferences(PREFS, Context.MODE_PRIVATE).edit { putString(KEY, WearJson.encodeToString(ListSerializer(OutboxItem.serializer()), next)) }
    }

    fun hidden(context: Context): Set<String> = OutboxRules.hidden(load(context))

    /** How many the phone hasn't got yet. */
    fun unsent(context: Context): Int = load(context).count { it.sentAt == 0L }

    fun complete(context: Context, taskId: String) = add(context, OutboxItem(taskId, status = OutboxItem.COMPLETED, at = System.currentTimeMillis()))

    fun snooze(context: Context, request: SnoozeRequest) = add(context, OutboxItem(request.taskId, snooze = request, at = System.currentTimeMillis()))

    /** Takes a Done back: dropped when it never left the watch, else the reminder is opened again. */
    fun reopen(context: Context, taskId: String) {
        val sent = load(context).firstOrNull { it.taskId == taskId }?.let { it.sentAt > 0 || it == onItsWay } ?: true
        if (sent) add(context, OutboxItem(taskId, status = OutboxItem.OPEN, at = System.currentTimeMillis()))
        else {
            change(context) { list -> list.filter { it.taskId != taskId } }
            SnapshotStore.remindersChanged(context)
        }
    }

    private fun add(context: Context, item: OutboxItem) {
        if (item.taskId.isBlank()) return
        change(context) { OutboxRules.with(it, item) }
        SnapshotStore.remindersChanged(context)
        flush(context)
    }

    /** The server has one of them. */
    fun taken(context: Context, t: ReminderTaken) {
        change(context) { OutboxRules.taken(it, t) }
        SnapshotStore.load(context)?.let { settle(context, it) }
        SnapshotStore.remindersChanged(context)
    }

    fun settle(context: Context, snapshot: DanaSnapshot) = change(context) { OutboxRules.settle(it, snapshot) }

    /** Sends what waits, in order, as long as the phone takes it. */
    fun flush(context: Context) {
        if (load(context).none { it.sentAt == 0L }) return
        val app = context.applicationContext
        scope.launch {
            if (sending) return@launch
            sending = true
            try {
                while (true) {
                    val next = load(app).firstOrNull { it.sentAt == 0L } ?: break
                    val (path, payload) = next.message(System.currentTimeMillis())
                    onItsWay = next
                    if (!send(app, path, payload)) break
                    change(app) { list -> list.map { if (it == next) it.copy(sentAt = System.currentTimeMillis()) else it } }
                }
            } finally {
                onItsWay = null
                sending = false
            }
        }
    }

    private suspend fun send(context: Context, path: String, payload: String): Boolean {
        val node = PhoneNode.await(context) ?: return false
        return suspendCancellableCoroutine { cont ->
            Wearable.getMessageClient(context).sendMessage(node, path, payload.toByteArray()).addOnCompleteListener { task ->
                if (!task.isSuccessful) {
                    Log.d(TAG, "Kept for later, the phone isn't in reach: $path")
                    PhoneNode.invalidate()
                }
                if (cont.isActive) cont.resume(task.isSuccessful)
            }
        }
    }
}
