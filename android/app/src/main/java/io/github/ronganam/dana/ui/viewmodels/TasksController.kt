package io.github.ronganam.dana.ui.viewmodels

import android.content.Context
import io.github.ronganam.dana.data.models.Task
import io.github.ronganam.dana.data.models.TaskGroup
import io.github.ronganam.dana.data.models.Triggers
import io.github.ronganam.dana.data.network.TaskChanges
import io.github.ronganam.dana.data.sync.SubmitResult
import io.github.ronganam.dana.data.sync.TaskActionQueue
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.flow.update
import kotlinx.coroutines.launch
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale
import java.util.TimeZone
import java.util.concurrent.ConcurrentHashMap

/** Tasks, task groups, list filters and zones (used by location triggers). */
class TasksController(private val ctx: ControllerContext, private val appContext: Context) {

    private val _tasks = MutableStateFlow<List<Task>>(emptyList())
    val tasks: StateFlow<List<Task>> = _tasks.asStateFlow()

    private val _isLoadingTasks = MutableStateFlow(false)
    val isLoadingTasks: StateFlow<Boolean> = _isLoadingTasks.asStateFlow()

    private val _taskGroups = MutableStateFlow<List<TaskGroup>>(emptyList())
    val taskGroups: StateFlow<List<TaskGroup>> = _taskGroups.asStateFlow()

    private val _isLoadingGroups = MutableStateFlow(false)
    val isLoadingGroups: StateFlow<Boolean> = _isLoadingGroups.asStateFlow()

    private val _selectedGroupFilter = MutableStateFlow<String?>(null)
    val selectedGroupFilter: StateFlow<String?> = _selectedGroupFilter.asStateFlow()

    private val _zones = MutableStateFlow<List<String>>(emptyList())
    val zones: StateFlow<List<String>> = _zones.asStateFlow()

    /** The user's saved places as the server lists them (`isHome` marks home). */
    private val _zoneItems = MutableStateFlow<List<io.github.ronganam.dana.data.models.ZoneItem>>(emptyList())
    val zoneItems: StateFlow<List<io.github.ronganam.dana.data.models.ZoneItem>> = _zoneItems.asStateFlow()

    /** Reminders deleted here: true once the server is told, until then Undo brings them back. */
    private val deleted = ConcurrentHashMap<String, Boolean>()

    /** The server's list, without what was deleted here (it may not know yet). */
    private fun show(list: List<Task>) {
        _tasks.value = list.filter { !deleted.containsKey(it.id) }
    }

    fun fetchTasks() {
        ctx.scope.launch {
            _isLoadingTasks.value = true
            try {
                ctx.load("Tasks") { ctx.api.tasks.tasks() }?.let(::show)
            } finally {
                _isLoadingTasks.value = false
            }
            fetchTaskGroups()
        }
    }

    fun updateTaskStatus(taskId: String, newStatus: String) {
        ctx.action("Couldn't update task") {
            ctx.api.tasks.update(taskId, TaskChanges(status = newStatus)).also { if (it) fetchTasks() }
        }
    }

    fun fetchTaskGroups() {
        ctx.scope.launch {
            _isLoadingGroups.value = true
            try {
                ctx.load("TaskGroups") { ctx.api.tasks.groups() }?.let { _taskGroups.value = it }
            } finally {
                _isLoadingGroups.value = false
            }
        }
    }

    fun setGroupFilter(groupId: String?) {
        _selectedGroupFilter.value = groupId
    }

    fun fetchZones() {
        ctx.scope.launch {
            val zones = ctx.load("Zones") { ctx.api.tasks.zones() }
            _zones.value = zones?.map { it.name } ?: listOf("Home")
            if (zones != null) _zoneItems.value = zones
        }
    }

    // ---------------------------------------------------------------------
    // Reminders screen (new shell): optimistic edits that save as you make
    // them, through the offline queue, with Undo where it makes sense.
    // ---------------------------------------------------------------------

    private var lastQueuedNotice = 0L

    private fun nowStamp(): String =
        SimpleDateFormat("yyyy-MM-dd HH:mm:ss", Locale.US).apply { timeZone = TimeZone.getTimeZone("UTC") }.format(Date())

    private fun applyLocal(taskId: String, change: (Task) -> Task) {
        _tasks.update { list -> list.map { if (it.id == taskId) change(it) else it } }
    }

    private suspend fun report(result: SubmitResult, failure: String) {
        when (result) {
            SubmitResult.SENT -> {}
            SubmitResult.QUEUED -> {
                // Once a minute is enough: every keystroke of a title edit can land here.
                if (System.currentTimeMillis() - lastQueuedNotice > 60_000) {
                    lastQueuedNotice = System.currentTimeMillis()
                    ctx.messages.post("Saved on the phone · it syncs when the server is back")
                }
            }
            SubmitResult.REJECTED -> {
                ctx.messages.post("$failure: the server rejected the request")
                ctx.load("Tasks") { ctx.api.tasks.tasks() }?.let(::show)
            }
        }
    }

    /**
     * Change some fields of a reminder: [local] updates the list right away,
     * [fields] go to `PUT /api/tasks/{id}` (queued when the server can't be reached).
     */
    fun edit(taskId: String, fields: TaskChanges, failure: String = "Couldn't save the reminder", local: (Task) -> Task) {
        // The server's `moment` is stale once the reminder changes here: the local rule (the same) decides until the next fetch.
        applyLocal(taskId) { local(it).copy(updatedAt = nowStamp(), moment = null) }
        ctx.scope.launch { report(TaskActionQueue.update(appContext, taskId, fields), failure) }
    }

    /** Complete / reopen with "Undo". */
    fun setDone(taskId: String, done: Boolean, undoable: Boolean = true) {
        val status = if (done) "completed" else "needs_action"
        val title = _tasks.value.firstOrNull { it.id == taskId }?.title?.takeIf { it.isNotBlank() }
        applyLocal(taskId) { it.copy(status = status, updatedAt = nowStamp()) }
        ctx.scope.launch {
            report(TaskActionQueue.setStatus(appContext, taskId, status), "Couldn't update the reminder")
        }
        if (undoable) {
            ctx.messages.postUndoable(
                when {
                    title == null -> if (done) "Done" else "Back on the list"
                    done -> "Done: ${io.github.ronganam.dana.ui.components.quoted(title)}"
                    else -> "Back on the list: ${io.github.ronganam.dana.ui.components.quoted(title)}"
                },
                onUndo = { setDone(taskId, !done, undoable = false) })
        }
    }

    /**
     * Snooze for [minutes] (`POST /api/tasks/{id}/snooze`, queued offline): the
     * reminder comes back then, its snoozes counted; "Snoozed until 21:40".
     */
    fun snooze(taskId: String, minutes: Int = 60) {
        val at = java.time.LocalDateTime.now().plusMinutes(minutes.toLong()).withSecond(0).withNano(0)
        val triggers = Triggers(time = io.github.ronganam.dana.ui.screens.reminders.formatTrigger(at))
        applyLocal(taskId) { it.copy(triggers = triggers, snoozeCount = it.snoozeCount + 1, updatedAt = nowStamp(), moment = null) }
        ctx.scope.launch { report(TaskActionQueue.snooze(appContext, taskId, io.github.ronganam.dana.data.network.TaskSnooze(minutes = minutes)), "Couldn't snooze the reminder") }
        ctx.messages.post("Snoozed until ${at.format(java.time.format.DateTimeFormatter.ofPattern("HH:mm"))}")
    }

    /** Set the reminder's triggers; [undoLabel] shows "Moved to …" with Undo (drops on the day strip). */
    fun setTriggers(taskId: String, triggers: Triggers, undoLabel: String? = null) {
        val before = _tasks.value.firstOrNull { it.id == taskId }?.triggers ?: Triggers()
        edit(taskId, TaskChanges(triggers = triggers)) { it.copy(triggers = triggers) }
        if (undoLabel != null) {
            ctx.messages.postUndoable(undoLabel, onUndo = {
                edit(taskId, TaskChanges(triggers = before)) { it.copy(triggers = before) }
            })
        }
    }

    /**
     * Delete with Undo: the reminder leaves the list at once and is deleted on
     * the server when the Undo message goes away, or the app leaves the screen
     * ([sendDeletes]).
     */
    fun deleteWithUndo(taskId: String) {
        val list = _tasks.value
        val index = list.indexOfFirst { it.id == taskId }
        if (index < 0) return
        val task = list[index]
        deleted[taskId] = false
        _tasks.value = list.filter { it.id != taskId }
        ctx.messages.postUndoable(
            task.title.takeIf { it.isNotBlank() }?.let { "Deleted ${io.github.ronganam.dana.ui.components.quoted(it)}" } ?: "Deleted",
            onUndo = {
                if (!deleted.remove(taskId, false)) ctx.messages.post("Too late to undo that")
                else _tasks.update { cur ->
                    if (cur.any { it.id == taskId }) cur
                    else cur.toMutableList().apply { add(index.coerceAtMost(size), task) }
                }
            },
            onTimeout = { sendDelete(taskId) }
        )
    }

    /** The app leaves the screen: nobody is left to press Undo, and the message may never go away by itself. */
    fun sendDeletes() = deleted.keys.forEach(::sendDelete)

    private fun sendDelete(taskId: String) {
        if (!deleted.replace(taskId, false, true)) return
        TaskActionQueue.deleteAsync(appContext, taskId) { result ->
            if (result == SubmitResult.REJECTED) deleted.remove(taskId)
            ctx.scope.launch { report(result, "Couldn't delete the reminder") }
        }
    }

    /** "+ Add a reminder": create it, then [onCreated] with its id (to open it in the editor). */
    fun quickAdd(title: String, groupId: String?, onCreated: (String) -> Unit) {
        ctx.action("Couldn't add the reminder") {
            val id = ctx.api.tasks.createReturningId(title, groupId)
            ctx.load("Tasks") { ctx.api.tasks.tasks() }?.let(::show)
            if (id != null) onCreated(id)
            id != null
        }
    }
}
