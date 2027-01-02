package io.github.ronganam.dana.ui.viewmodels

import android.content.Context
import android.util.Log
import io.github.ronganam.dana.ReminderReceiver
import io.github.ronganam.dana.data.models.ActResult
import io.github.ronganam.dana.data.models.HiddenCard
import io.github.ronganam.dana.data.models.NowAction
import io.github.ronganam.dana.data.models.NowHidden
import io.github.ronganam.dana.data.models.NowItem
import io.github.ronganam.dana.data.models.NowPayload
import io.github.ronganam.dana.data.models.PastEntry
import io.github.ronganam.dana.data.models.QuietEntry
import io.github.ronganam.dana.data.network.UndoOutcome
import io.github.ronganam.dana.data.network.NowApi
import io.github.ronganam.dana.data.notifications.DanaNotificationListener
import io.github.ronganam.dana.data.notifications.Snoozer
import io.github.ronganam.dana.ui.screens.now.ItemDraft
import io.github.ronganam.dana.ui.screens.now.NowModel
import io.github.ronganam.dana.ui.screens.now.PendingRemovals
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.Job
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import kotlinx.serialization.json.JsonObject
import java.io.File

/**
 * The day (`GET /api/now`): its line, the cards that need a decision, quiet
 * suggestions, the notification counts and the lede.
 *
 * - The last answer is kept in memory and on disk (`filesDir/now_cache.json`),
 *   so the screen is never blank, also when the server is away.
 * - Acting is optimistic: the row disappears at once ([PendingRemovals]), the
 *   action goes to `POST /api/now/act`, the reply's `message` shows with Undo
 *   when there is an `undo_id`, and the queue is fetched again. A failure
 *   brings the row back and says why.
 * - Notification side effects happen here too: dismissed keys are cancelled in
 *   the shade, snoozed ones snoozed there (and back on Undo).
 */
class NowController(
    private val ctx: ControllerContext,
    private val appContext: Context,
    /** Something changed elsewhere because of an action (reminders, suggestions, notifications). */
    private val onChanged: (kind: String) -> Unit
) {
    private val _payload = MutableStateFlow<NowPayload?>(null)
    /** The last answer from the server (or the disk cache until the first one). */
    val payload: StateFlow<NowPayload?> = _payload.asStateFlow()

    private val _fresh = MutableStateFlow(false)
    /** True once an answer came from the server in this process (false = showing the cache). */
    val fresh: StateFlow<Boolean> = _fresh.asStateFlow()

    private val _loading = MutableStateFlow(false)
    val loading: StateFlow<Boolean> = _loading.asStateFlow()

    private val _failed = MutableStateFlow(false)
    /** The last refresh failed (server unreachable or erroring). */
    val failed: StateFlow<Boolean> = _failed.asStateFlow()

    private val _updatedAt = MutableStateFlow<Long?>(null)
    /** When the shown answer came from the server (epoch ms; the cache file's time until the first answer). */
    val updatedAt: StateFlow<Long?> = _updatedAt.asStateFlow()

    private val pending = PendingRemovals()
    private val _hidden = MutableStateFlow<Set<String>>(emptySet())
    /** Rows (and quiet entries) acted on and hidden until the server agrees. */
    val hidden: StateFlow<Set<String>> = _hidden.asStateFlow()

    private val _hiddenCards = MutableStateFlow<NowHidden?>(null)
    /** What the owner took off the Day (Settings → Hidden cards), each with Bring back; null until [loadHidden]. */
    val hiddenCards: StateFlow<NowHidden?> = _hiddenCards.asStateFlow()

    /** Read the hidden cards (`GET /api/now/hidden`). */
    fun loadHidden() {
        ctx.scope.launch { ctx.load("Hidden") { ctx.api.now.hidden() }?.let { _hiddenCards.value = it } }
    }

    private val _drafts = MutableStateFlow<Map<String, ItemDraft>>(emptyMap())
    /** The owner's choice / check picks per card (kept across fold/unfold). */
    val drafts: StateFlow<Map<String, ItemDraft>> = _drafts.asStateFlow()

    private val _live = MutableStateFlow<List<io.github.ronganam.dana.data.models.LiveActivity>>(emptyList())
    /**
     * What is going on (`GET /api/live` with each refresh, then every `live`
     * push and action answer the shade gets through [io.github.ronganam.dana.push.LiveActivities.updates]).
     */
    val live: StateFlow<List<io.github.ronganam.dana.data.models.LiveActivity>> = _live.asStateFlow()

    /** A live activity's `server` button (Approve / Deny) pressed on Now: the shade and Now follow the answer. */
    fun actLive(id: String, action: String) {
        ctx.scope.launch {
            io.github.ronganam.dana.push.LiveActivities.act(appContext, id, action)
            refresh()
        }
    }

    /** Loaded with every refresh after the queue (the jobs list for "Dana is on it"); its failures stay its own. */
    var alsoLoad: (suspend () -> Unit)? = null

    /** Whose day this is: another user's pairing deletes the copy ([AccountData]). */
    private val account = io.github.ronganam.dana.data.pairing.AccountData.generation
    private val cacheFile = File(appContext.filesDir, "now_cache.json")
    private var refreshJob: Job? = null
    private var pollJob: Job? = null
    private var refreshAgain = false

    init {
        ctx.scope.launch { io.github.ronganam.dana.push.LiveActivities.updates.collect { _live.value = it } }
        ctx.scope.launch {
            val cached = withContext(Dispatchers.IO) {
                runCatching { if (cacheFile.exists()) NowApi.parse(cacheFile.readText()) else null }.getOrNull()
            }
            if (cached != null && _payload.value == null) {
                _payload.value = cached
                if (_updatedAt.value == null) _updatedAt.value = withContext(Dispatchers.IO) { cacheFile.lastModified().takeIf { it > 0 } }
            }
        }
    }

    /** Put reminder [id] into free time at [at] (with Undo), then read the day again with it there. */
    fun place(id: String, title: String, at: java.time.LocalDateTime, tasks: TasksController) {
        val time = at.format(java.time.format.DateTimeFormatter.ofPattern("HH:mm"))
        tasks.setTriggers(
            id, io.github.ronganam.dana.data.models.Triggers(time = io.github.ronganam.dana.ui.screens.reminders.formatTrigger(at)),
            undoLabel = "${io.github.ronganam.dana.ui.components.quoted(title)} at $time"
        )
        ctx.scope.launch { kotlinx.coroutines.delay(900); refresh() }
    }

    // --- Loading ------------------------------------------------------------------------

    /** Fetch the queue. A refresh asked for while one runs runs again after it. */
    fun refresh() {
        if (refreshJob?.isActive == true) {
            refreshAgain = true
            return
        }
        refreshJob = ctx.scope.launch {
            do {
                refreshAgain = false
                val token = pending.refreshStarted()
                _loading.value = true
                try {
                    val askedAt = System.currentTimeMillis()
                    val raw = ctx.api.now.nowText()
                    val parsed = NowApi.parse(raw)
                    _payload.value = parsed
                    io.github.ronganam.dana.push.IdeasShade.inStep(appContext, parsed, askedAt)
                    io.github.ronganam.dana.ui.theme.ThemeSettings.follow(appContext, parsed.line?.moment?.tone)
                    _fresh.value = true
                    _failed.value = false
                    _updatedAt.value = System.currentTimeMillis()
                    pending.refreshed(token)
                    publishHidden()
                    withContext(Dispatchers.IO) { runCatching { io.github.ronganam.dana.data.pairing.AccountData.keep(account) { cacheFile.writeText(raw) } } }
                    // What is going on: its own call, so a failure leaves the last list (the queue already loaded).
                    try {
                        _live.value = ctx.api.live.list()
                    } catch (e: CancellationException) {
                        throw e
                    } catch (e: Exception) {
                        Log.w("Now", "Live load failed: $e")
                    }
                    alsoLoad?.invoke()
                } catch (e: CancellationException) {
                    throw e
                } catch (e: Exception) {
                    Log.w("Now", "Load failed: $e")
                    _failed.value = true
                } finally {
                    _loading.value = false
                }
            } while (refreshAgain)
        }
    }

    /**
     * While Now is on screen: refresh now and every 60 s (the server answers
     * from its DB, no model call). The screen stops it when it leaves or the
     * app goes to the background, so nothing polls there.
     */
    fun startPolling() {
        if (pollJob?.isActive == true) return
        pollJob = ctx.scope.launch {
            while (true) {
                refresh()
                delay(POLL_MS)
            }
        }
    }

    fun stopPolling() {
        pollJob?.cancel()
        pollJob = null
    }

    /** A one-line message from the screen (a reply that couldn't be sent, an app that wouldn't open). */
    fun notice(text: String) = ctx.messages.post(text)

    private fun publishHidden() {
        _hidden.value = pending.ids
    }

    // --- Drafts (choices / checks) ----------------------------------------------------------

    fun pickChoice(itemId: String, key: String, index: Int) {
        val d = _drafts.value[itemId] ?: ItemDraft()
        _drafts.value = _drafts.value + (itemId to d.copy(choices = d.choices + (key to index)))
    }

    fun toggleCheck(item: NowItem, key: String, index: Int) {
        val d = _drafts.value[item.id] ?: ItemDraft()
        val block = NowModel.checkBlocks(item).firstOrNull { it.key == key } ?: return
        val current = NowModel.checkedIndexes(block, d)
        val next = if (index in current) current - index else current + index
        _drafts.value = _drafts.value + (item.id to d.copy(checks = d.checks + (key to next)))
    }

    /** The answers Dana prepared (on the Open loops card, and each loop's own on its page), as the user edits and sends them. */
    val replies = DraftsController(ctx, onDone = { cardId, result ->
        pending.add(cardId)
        pending.finished(cardId)
        publishHidden()
        if (result != null) announce(result) {
            pending.restore(cardId)
            publishHidden()
        }
        onChanged(LOOPS)
        if (cardId.startsWith("notif:")) onChanged("notification")
        refresh()
    }, onMoved = {
        onChanged(LOOPS)
        refresh()
    })

    /** The replies Dana suggests to a notification being looked at (its card here, its page in Messages). */
    val suggested = SuggestedReplies(ctx, onAnswered = { onChanged(LOOPS); onChanged("notification"); refresh() })

    // --- Acting -------------------------------------------------------------------------------

    /**
     * Do [action] on [item] (a server action; client ones are the screen's job).
     * [isPrimary]: the choices / checks the owner picked go with it.
     * [onFailed]: the row came back (so the screen can re-select it).
     */
    fun act(item: NowItem, action: NowAction, isPrimary: Boolean, onFailed: () -> Unit = {}) {
        // A connected app's request is approved only on its card in the chat, never from Now's page.
        if (action.action == "approve" && item.asker.isNotBlank()) {
            ctx.messages.post("Open it and read it all to approve it.")
            return
        }
        val args = NowModel.argsFor(item, action, _drafts.value[item.id], isPrimary)
        send(item.id, action.action, args, item, onFailed)
    }

    /** "Add" / "×" on a quiet suggestion. */
    fun actQuiet(entry: QuietEntry, action: NowAction) {
        send(entry.id, action.action, action.args, null) {}
    }

    private val _undoing = MutableStateFlow<Set<String>>(emptySet())
    /** Entries of the day so far being taken back or answered ([PastEntry.back], an answer's id); their buttons are gone meanwhile. */
    val undoing: StateFlow<Set<String>> = _undoing.asStateFlow()

    /** An entry's way back: its Undo (`POST /api/undo/{id}`) or its act ("Not done", `POST /api/now/act`). */
    fun undoEntry(entry: PastEntry) {
        val id = entry.back ?: return
        val act = entry.act
        settle(id) {
            if (entry.undo != null) ctx.messages.post(
                when (ctx.api.now.undo(entry.undo.id)) {
                    UndoOutcome.DONE -> "Undone"
                    UndoOutcome.TOO_LATE -> "Too late to undo that"
                }
            ) else if (act != null) announce(ctx.api.now.act(act.id, act.action)) {}
        }
    }

    /** One of the answers of something Dana noticed ("Useful", "Less like this"). */
    fun answerEntry(answer: PastEntry.Act) = settle(answer.id) { announce(ctx.api.now.act(answer.id, answer.action)) {} }

    /** Run what an entry of the day so far offers; its buttons are gone meanwhile ([undoing]). */
    private fun settle(id: String, block: suspend () -> Unit) {
        if (id in _undoing.value) return
        _undoing.value += id
        ctx.scope.launch {
            try {
                block()
                onChanged("undo")
            } catch (e: CancellationException) {
                throw e
            } catch (e: Exception) {
                ctx.messages.post(reason(e))
            } finally {
                _undoing.value -= id
            }
            refresh()
        }
    }

    /** "Bring back" a hidden card (or "Show all" on a kind seen fewer of: its `fewer:<kind>` row), with Undo. */
    fun restoreHidden(card: HiddenCard) {
        val before = _hiddenCards.value
        _hiddenCards.value = before?.copy(items = before.items.filter { it.id != card.id })
        ctx.scope.launch {
            try {
                announce(ctx.api.now.restoreHidden(card.id)) {}
                onChanged(card.kind)
            } catch (e: CancellationException) {
                throw e
            } catch (e: Exception) {
                _hiddenCards.value = before
                ctx.messages.post(reason(e))
            }
            loadHidden()
            refresh()
        }
    }

    /**
     * "Fewer like this" on [kind] ([on]): Now shows one card of that kind at a
     * time; off again ("Show all") from the hidden list. With Undo.
     */
    fun fewer(kind: String, on: Boolean) {
        val before = _hiddenCards.value
        if (!on) _hiddenCards.value = before?.copy(fewer = before.fewer.filter { it.kind != kind })
        ctx.scope.launch {
            try {
                announce(ctx.api.now.fewer(kind, on)) {}
            } catch (e: CancellationException) {
                throw e
            } catch (e: Exception) {
                _hiddenCards.value = before
                ctx.messages.post(reason(e))
            }
            loadHidden()
            refresh()
        }
    }

    /**
     * A reply was sent from the phone (notification item): take the row out
     * and dismiss it in Dana (and the shade), without an Undo — a sent message
     * can't be unsent.
     */
    fun replied(item: NowItem, who: String?, text: String) {
        val id = item.notification?.id ?: return
        pending.add(item.id)
        publishHidden()
        ctx.scope.launch {
            try {
                val keys = ctx.api.notifications.replied(id, text)
                pending.finished(item.id)
                DanaNotificationListener.cancel(keys)
                cancelAlert(id)
            } catch (e: CancellationException) {
                throw e
            } catch (e: Exception) {
                pending.finished(item.id)  // sent anyway; the next refresh decides
            }
            ctx.messages.post(if (who.isNullOrBlank()) "Sent" else "Sent to $who")
            onChanged("notification")
            refresh()
        }
    }

    private fun send(id: String, action: String, args: JsonObject, item: NowItem?, onFailed: () -> Unit) {
        pending.add(id)
        publishHidden()
        ctx.scope.launch {
            try {
                val r = ctx.api.now.act(id, action, args)
                pending.finished(id)
                if (item != null) applyOnPhone(item, action, r)
                announce(r) {
                    pending.restore(id)
                    publishHidden()
                    if (item != null) undoOnPhone(item, action, r)
                }
                onChanged(item?.kind ?: "suggestion")
            } catch (e: CancellationException) {
                throw e
            } catch (e: Exception) {
                pending.restore(id)
                publishHidden()
                onFailed()
                ctx.messages.post(reason(e))
            }
            refresh()
        }
    }

    /** The confirmation, with Undo when the server can undo it. */
    private fun announce(r: ActResult, beforeRefresh: () -> Unit) {
        val undoId = r.undoId
        if (undoId == null) {
            ctx.messages.post(r.message)
            return
        }
        ctx.messages.postUndoable(r.message, onUndo = {
            ctx.scope.launch {
                try {
                    when (ctx.api.now.undo(undoId)) {
                        UndoOutcome.DONE -> beforeRefresh()
                        UndoOutcome.TOO_LATE -> ctx.messages.post("Too late to undo that")
                    }
                } catch (e: CancellationException) {
                    throw e
                } catch (e: Exception) {
                    ctx.messages.post(reason(e))
                }
                onChanged("undo")
                refresh()
            }
        })
    }

    /** Shade and alarm side effects of a done action. */
    private fun applyOnPhone(item: NowItem, action: String, r: ActResult) {
        if (r.cancelKeys.isNotEmpty()) DanaNotificationListener.cancel(r.cancelKeys)
        val n = item.notification
        if (n != null && action == "dismiss") cancelAlert(n.id)
        if (n != null && r.snoozeKeys.isNotEmpty()) {
            val until = r.snoozeKeys.values.max()
            Snoozer.applyOnPhone(appContext, listOf(Snoozer.Target(n.id, n.key, n.app ?: "Notification", item.title)), r.snoozeKeys, until)
        }
        // A reminder that was done / moved: its alarm notification goes (the server's push does it too).
        if (item.id.startsWith("task:") && action in setOf("done", "snooze", "schedule")) {
            ReminderReceiver.clear(appContext, item.id.removePrefix("task:"))
        }
    }

    private fun undoOnPhone(item: NowItem, action: String, r: ActResult) {
        val n = item.notification ?: return
        if (r.snoozeKeys.isNotEmpty() || action == "snooze") Snoozer.undoOnPhone(appContext, listOf(n.id), r.snoozeKeys.keys)
    }

    private fun cancelAlert(notificationId: String) {
        (appContext.getSystemService(Context.NOTIFICATION_SERVICE) as android.app.NotificationManager)
            .cancel("alert:$notificationId".hashCode())
    }

    companion object {
        const val POLL_MS = 60_000L
        /** The kind of the Open loops card, and what [onChanged] hears when a prepared answer went. */
        private const val LOOPS = "loops"
    }

    private fun reason(e: Exception): String =
        if (e is io.github.ronganam.dana.data.network.ApiException && e.code != 401 && e.code != 403) e.message ?: ctx.texts.reason(e)
        else ctx.texts.reason(e)
}
