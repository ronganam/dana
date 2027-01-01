package io.github.ronganam.dana.data.sync

import io.github.ronganam.dana.data.network.ServerConfig
import android.content.Context
import android.util.Log
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.launch
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock
import kotlinx.coroutines.withContext
import kotlinx.coroutines.withTimeoutOrNull
import io.github.ronganam.dana.data.network.ApiJson
import io.github.ronganam.dana.data.network.LenientListSerializer
import io.github.ronganam.dana.data.network.TaskChanges
import io.github.ronganam.dana.data.network.TaskSnooze
import io.github.ronganam.dana.data.network.text
import kotlinx.serialization.Serializable
import kotlinx.serialization.builtins.ListSerializer
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.put
import java.io.File
import java.util.UUID
import java.util.concurrent.ConcurrentHashMap

/** What happened to a reminder action the user just took. */
enum class SubmitResult {
    /** The server accepted it. */
    SENT,
    /** The server couldn't be reached, or this phone must be paired again; it is saved and will be retried. */
    QUEUED,
    /** The server refused it (e.g. the task no longer exists). */
    REJECTED
}

/**
 * Complete / snooze actions taken on a reminder (phone alarm or watch).
 *
 * Reminders fire when you're away from home, which is exactly when the VPN
 * is down. Before this queue, the action failed with a toast and was lost.
 * Now it is saved to `filesDir/pending_task_actions.json`, tried right away
 * and, if the server can't be reached, sent by [PendingSyncWorker] (with
 * a network constraint and backoff) or as soon as the app sees the server
 * come back online. A 401 (this device was removed on the server) is not
 * about the action: it stays, and goes once the phone is paired again.
 */
object TaskActionQueue {
    private const val TAG = "TaskActionQueue"
    private const val FILE_NAME = "pending_task_actions.json"

    /** Give up on the immediate attempt quickly; the queue retries later. */
    private const val IMMEDIATE_TIMEOUT_MS = 6_000L

    private val fileLock = Any()
    private val flushMutex = Mutex()
    /** One action of a task at a time: a Done still trying must not land after its Undo. */
    private val taskLocks = ConcurrentHashMap<String, Mutex>()
    private val scope = CoroutineScope(SupervisorJob() + Dispatchers.IO)

    data class Action(
        val id: String,
        val taskId: String,
        /** "status" (payload: {status}), "snooze" (payload: snooze body), "update" (payload: changed fields) or "delete". */
        val kind: String,
        val payload: JsonObject,
        val createdAt: Long
    )

    suspend fun complete(context: Context, taskId: String): SubmitResult = setStatus(context, taskId, "completed")

    suspend fun setStatus(context: Context, taskId: String, status: String): SubmitResult =
        submit(context, newAction(taskId, KIND_STATUS, buildJsonObject { put("status", status) }))

    suspend fun snooze(context: Context, taskId: String, snooze: TaskSnooze): SubmitResult =
        submit(context, newAction(taskId, KIND_SNOOZE, ApiJson.encodeToJsonElement(TaskSnooze.serializer(), snooze) as JsonObject))

    /**
     * Change some of a task's fields (`PUT /api/tasks/{id}` with only those
     * keys: title, description, priority, triggers, group_id…). Edits made in
     * the reminder editor while offline merge into one queued update.
     */
    suspend fun update(context: Context, taskId: String, fields: TaskChanges): SubmitResult =
        submit(context, newAction(taskId, KIND_UPDATE, ApiJson.encodeToJsonElement(TaskChanges.serializer(), fields) as JsonObject))

    /** Delete a task; one that is gone already counts as deleted. */
    suspend fun delete(context: Context, taskId: String): SubmitResult =
        submit(context, newAction(taskId, KIND_DELETE, JsonObject(emptyMap())))

    /** [delete] that goes on when the screen that asked is gone; [then] hears how it went. */
    fun deleteAsync(context: Context, taskId: String, then: (SubmitResult) -> Unit) {
        val app = context.applicationContext
        scope.launch { then(delete(app, taskId)) }
    }

    private fun newAction(taskId: String, kind: String, payload: JsonObject) =
        Action(UUID.randomUUID().toString(), taskId, kind, payload, System.currentTimeMillis())

    suspend fun submit(context: Context, action: Action): SubmitResult = withContext(Dispatchers.IO) {
        val app = context.applicationContext
        // Saved before it is tried, or waits for an earlier one: the screen may close, or the process die, in the middle.
        synchronized(fileLock) { write(app, merge(read(app), action)) }
        try {
            lockOf(action.taskId).withLock { submitNow(app, action) }
        } catch (e: CancellationException) {
            retryLater(app)
            throw e
        }
    }

    private fun lockOf(taskId: String): Mutex = taskLocks.getOrPut(taskId) { Mutex() }

    private suspend fun submitNow(app: Context, action: Action): SubmitResult {
        val queue = synchronized(fileLock) { read(app) }.filter { it.taskId == action.taskId }
        val older = queue.map { it.id }.takeWhile { it != action.id }
        // Sent by a flush while it waited for its turn, or a newer one took its place: nothing left to do here.
        if (older.size == queue.size) return SubmitResult.SENT
        val code = withTimeoutOrNull(IMMEDIATE_TIMEOUT_MS) { attempt(app, action) } ?: -1
        return when {
            code in 200..299 -> {
                settle(app, action, older + action.id)
                SubmitResult.SENT
            }
            code == UNAUTHORIZED -> SubmitResult.QUEUED
            isRetryable(code) -> {
                retryLater(app)
                SubmitResult.QUEUED
            }
            else -> {
                settle(app, action, listOf(action.id))
                Log.w(TAG, "Server rejected ${action.kind} for task ${action.taskId}: HTTP $code")
                SubmitResult.REJECTED
            }
        }
    }

    /** The server answered [action]: take what that settles out of the queued [ids]. An older edit's other fields stay, as does what came after. */
    private fun settle(app: Context, action: Action, ids: List<String>) {
        val left = synchronized(fileLock) {
            read(app).flatMap { if (it.id in ids) overtaken(listOf(it), action) else listOf(it) }.also { write(app, it) }
        }
        if (left.any { it.id == action.id }) retryLater(app)
    }

    private fun retryLater(app: Context) {
        runCatching { PendingSyncWorker.schedule(app) }.onFailure { Log.w(TAG, "Couldn't schedule the queue", it) }
    }

    /** Number of actions still waiting for the server. */
    fun pendingCount(context: Context): Int = synchronized(fileLock) { read(context).size }

    /** Fire-and-forget [flush], e.g. when the server comes back online. */
    fun flushAsync(context: Context) {
        val app = context.applicationContext
        if (pendingCount(app) == 0) return
        scope.launch { flush(app) }
    }

    /**
     * Send every queued action, oldest first. Returns how many still wait for
     * a server that couldn't take them (unreachable / server error), so that
     * trying again later helps; 0 when this phone must be paired again first,
     * and in the assistant sheet's process ([ServerConfig.inSheet]).
     */
    suspend fun flush(context: Context): Int = if (ServerConfig.inSheet()) 0 else flushMutex.withLock {
        val app = context.applicationContext
        val pending = synchronized(fileLock) { read(app) }
        if (pending.isEmpty()) return@withLock 0
        val done = mutableSetOf<String>()
        var unpaired = false
        for (queued in pending) {
            var action = queued
            val code = lockOf(queued.taskId).withLock {
                // Overtaken by a newer one meanwhile: it is no longer in the queue, or only what is left of it.
                action = synchronized(fileLock) { read(app).firstOrNull { it.id == queued.id } } ?: return@withLock null
                attempt(app, action).also { c ->
                    if (c != UNAUTHORIZED && !isRetryable(c)) synchronized(fileLock) { write(app, read(app).filter { it.id != action.id }) }
                }
            } ?: continue
            if (code == UNAUTHORIZED) {
                Log.w(TAG, "This device is not paired any more; keeping ${pending.size - done.size} action(s)")
                unpaired = true
                break
            }
            if (!isRetryable(code)) {
                if (code !in 200..299) Log.w(TAG, "Dropping ${action.kind} for ${action.taskId}: HTTP $code")
                done += action.id
            } else {
                // Still unreachable: the rest would fail the same way.
                break
            }
        }
        synchronized(fileLock) {
            // Re-read: new actions may have been queued while we were sending.
            val remaining = read(app).filter { it.id !in done }
            write(app, remaining)
            if (done.isNotEmpty()) Log.i(TAG, "Sent ${done.size} queued reminder action(s), ${remaining.size} left")
            if (unpaired) 0 else remaining.size
        }
    }

    /** HTTP status of one attempt, or -1 when the server couldn't be reached. */
    private suspend fun attempt(context: Context, action: Action): Int = try {
        val config = ServerConfig.load(context)
        val api = config.api()
        if (!config.isConfigured) UNAUTHORIZED else when (action.kind) {
            KIND_STATUS -> api.tasks.updateCode(action.taskId, TaskChanges(status = action.payload.text("status") ?: "completed"))
            KIND_SNOOZE -> api.tasks.snoozeCode(action.taskId, due(ApiJson.decodeFromJsonElement(TaskSnooze.serializer(), action.payload), System.currentTimeMillis() - action.createdAt))
            KIND_UPDATE -> api.tasks.updateCode(action.taskId, ApiJson.decodeFromJsonElement(TaskChanges.serializer(), action.payload))
            KIND_DELETE -> api.tasks.deleteCode(action.taskId).let { if (it == 404) 200 else it }
            else -> 400
        }
    } catch (e: CancellationException) {
        throw e
    } catch (e: Exception) {
        // IOException (VPN down) or a missing/invalid server URL.
        Log.w(TAG, "Reminder action not delivered: ${e.message}")
        -1
    }

    /** The server counts [snooze]'s minutes from when it hears of it: what is left of them [ageMs] after the tap. */
    private fun due(snooze: TaskSnooze, ageMs: Long): TaskSnooze =
        snooze.copy(minutes = snooze.minutes?.let { maxOf(1, it - (maxOf(0, ageMs) / 60_000).toInt()) })

    internal fun isRetryable(code: Int): Boolean = code == -1 || code == 408 || code == 429 || code >= 500

    /**
     * Add [action] to the queue. The latest decision about a task wins:
     * completing replaces an earlier queued snooze and vice versa, and a
     * delete everything before it. Field
     * updates merge into one (newer values win) placed after everything else,
     * so they still apply on top of an earlier snooze.
     */
    internal fun merge(queue: List<Action>, action: Action): List<Action> {
        if (action.kind == KIND_UPDATE) {
            val earlier = queue.firstOrNull { it.taskId == action.taskId && it.kind == KIND_UPDATE }
            val payload = JsonObject(earlier?.payload.orEmpty() + action.payload)
            return queue.filter { it !== earlier } + action.copy(payload = payload)
        }
        return queue.filter { it.taskId != action.taskId || (it.kind == KIND_UPDATE && action.kind != KIND_DELETE) } + action
    }

    /**
     * The queue once the server took [action] directly: nothing older about the
     * same thing may come after it, neither a done or snooze of the same task
     * nor the fields it set (a snooze sets the triggers, and an edit of the
     * triggers replaces a snooze).
     */
    internal fun overtaken(queue: List<Action>, action: Action): List<Action> {
        val fields = when (action.kind) {
            KIND_UPDATE -> action.payload.keys
            KIND_SNOOZE -> setOf("triggers")
            KIND_STATUS -> setOf("status")
            else -> emptySet()
        }
        return queue.mapNotNull { queued ->
            if (queued.taskId != action.taskId) queued
            else if (action.kind == KIND_DELETE) null
            else if (queued.kind != KIND_UPDATE) queued.takeIf { action.kind == KIND_UPDATE && (if (queued.kind == KIND_SNOOZE) "triggers" else "status") !in fields }
            else queued.copy(payload = JsonObject(queued.payload - fields)).takeIf { it.payload.isNotEmpty() }
        }
    }

    fun clear(context: Context) = synchronized(fileLock) { write(context, emptyList()) }

    private fun file(context: Context) = File(context.filesDir, FILE_NAME)

    private fun read(context: Context): List<Action> = try {
        val f = file(context)
        if (!f.exists()) emptyList() else decode(f.readText())
    } catch (e: Exception) {
        Log.e(TAG, "Couldn't read the reminder action queue", e)
        emptyList()
    }

    private fun write(context: Context, actions: List<Action>) {
        val f = file(context)
        if (actions.isEmpty()) {
            f.delete()
            return
        }
        val tmp = File(f.parentFile, "$FILE_NAME.tmp")
        tmp.writeText(encode(actions))
        if (!tmp.renameTo(f)) {
            f.writeText(tmp.readText())
            tmp.delete()
        }
    }

    /** One queued action as `pending_task_actions.json` keeps it. */
    @Serializable
    private data class StoredAction(
        val id: String = "",
        val taskId: String = "",
        val kind: String = "",
        val payload: JsonObject = JsonObject(emptyMap()),
        val createdAt: Long = 0
    )

    internal fun encode(actions: List<Action>): String =
        ApiJson.encodeToString(ListSerializer(StoredAction.serializer()), actions.map { StoredAction(it.id, it.taskId, it.kind, it.payload, it.createdAt) })

    internal fun decode(text: String): List<Action> =
        ApiJson.decodeFromString(LenientListSerializer(StoredAction.serializer()), text)
            .map { Action(it.id, it.taskId, it.kind, it.payload, it.createdAt) }
            .filter { it.id.isNotEmpty() && it.taskId.isNotEmpty() }

    private const val UNAUTHORIZED = 401
    private const val KIND_STATUS = "status"
    private const val KIND_SNOOZE = "snooze"
    private const val KIND_UPDATE = "update"
    private const val KIND_DELETE = "delete"
}
