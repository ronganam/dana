package io.github.ronganam.dana.ui.viewmodels

import io.github.ronganam.dana.data.network.SuggestionEdits
import io.github.ronganam.dana.SuggestionsReceiver
import android.content.Context
import io.github.ronganam.dana.data.models.CallSuggestion
import io.github.ronganam.dana.data.models.InboxSummaries
import io.github.ronganam.dana.data.models.NotificationApp
import io.github.ronganam.dana.data.models.NotificationAround
import io.github.ronganam.dana.data.models.NotificationCounts
import io.github.ronganam.dana.data.models.PhoneNotification
import io.github.ronganam.dana.data.network.UndoOutcome
import io.github.ronganam.dana.data.notifications.DanaNotificationListener
import io.github.ronganam.dana.data.notifications.NotificationSettings
import io.github.ronganam.dana.data.notifications.NotificationSyncWorker
import io.github.ronganam.dana.data.notifications.Snoozer
import io.github.ronganam.dana.ui.screens.notifications.InboxModel
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.Job
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.launch
import androidx.core.content.edit

/**
 * The Inbox (the same product as the web Inbox, `InboxModel`): phone
 * notifications triaged by the server in views (Inbox · To clear · Snoozed ·
 * Dismissed · Your choices), every pending suggestion (from calls and
 * notifications) and the per-app rules. Every change is optimistic and
 * posts a message with Undo; dismissing in Dana also clears the
 * notification from the shade.
 */
class NotificationsController(
    private val ctx: ControllerContext,
    private val appContext: Context,
    /** Something was created from a suggestion (refresh reminders, call suggestions). */
    private val onSuggestionsChanged: () -> Unit
) {
    /** Notifications changed here (the overview's counts: the Inbox badge, Now). Set by the view model. */
    var onChanged: () -> Unit = {}

    private val _items = MutableStateFlow<List<PhoneNotification>>(emptyList())
    /** Active notifications (Inbox and To clear), newest first. */
    val items: StateFlow<List<PhoneNotification>> = _items.asStateFlow()

    private val _history = MutableStateFlow<List<PhoneNotification>>(emptyList())
    val history: StateFlow<List<PhoneNotification>> = _history.asStateFlow()

    private val _snoozed = MutableStateFlow<List<PhoneNotification>>(emptyList())
    /** Snoozed, soonest back first. */
    val snoozed: StateFlow<List<PhoneNotification>> = _snoozed.asStateFlow()

    private val _counts = MutableStateFlow(NotificationCounts())
    val counts: StateFlow<NotificationCounts> = _counts.asStateFlow()

    private val _suggestions = MutableStateFlow<List<CallSuggestion>>(emptyList())
    /** Pending suggestions from every source, newest first. */
    val suggestions: StateFlow<List<CallSuggestion>> = _suggestions.asStateFlow()

    private val _busy = MutableStateFlow<Set<String>>(emptySet())
    val busySuggestionIds: StateFlow<Set<String>> = _busy.asStateFlow()

    private val _loading = MutableStateFlow(false)
    val loading: StateFlow<Boolean> = _loading.asStateFlow()

    private val _loadedOnce = MutableStateFlow(false)
    val loadedOnce: StateFlow<Boolean> = _loadedOnce.asStateFlow()

    private val _failed = MutableStateFlow(false)
    /** The last fetch didn't reach the server (and nothing was loaded before). */
    val failed: StateFlow<Boolean> = _failed.asStateFlow()

    private val prefs = appContext.getSharedPreferences("inbox", Context.MODE_PRIVATE)

    private val _view = MutableStateFlow(InboxModel.viewOf(prefs.getString("view", null)))
    /** The open view (remembered, as the web keeps `ibx.view`). */
    val view: StateFlow<InboxModel.View> = _view.asStateFlow()

    private val _query = MutableStateFlow("")
    /** What the search field holds: the lists are the server's matches (`q`). */
    val query: StateFlow<String> = _query.asStateFlow()

    private val _summaries = MutableStateFlow(InboxSummaries())
    /** The Inbox briefing ("At a glance") + an AI summary per app. */
    val summaries: StateFlow<InboxSummaries> = _summaries.asStateFlow()
    private var summaryRecheck: Job? = null

    private val _apps = MutableStateFlow<List<NotificationApp>>(emptyList())
    /** Per-app counts and rules (`GET /api/notifications/apps`). */
    val apps: StateFlow<List<NotificationApp>> = _apps.asStateFlow()

    private val _accessGranted = MutableStateFlow(NotificationSettings.accessGranted(appContext))
    val accessGranted: StateFlow<Boolean> = _accessGranted.asStateFlow()

    private var pollJob: Job? = null
    private var searchJob: Job? = null

    /**
     * Ids that just left the active list here (done, snoozed) → when. A fetch
     * that was already on its way would bring them back for a moment; for a
     * while they stay out of what the server answers. Undo takes them out.
     */
    private val leaving = java.util.concurrent.ConcurrentHashMap<String, Long>()

    private fun leave(ids: Collection<String>) { val t = System.currentTimeMillis(); ids.forEach { leaving[it] = t } }
    private fun back(ids: Collection<String>) { ids.forEach { leaving.remove(it) } }
    private fun withoutLeaving(list: List<PhoneNotification>): List<PhoneNotification> {
        val cutoff = System.currentTimeMillis() - 15_000
        leaving.entries.removeIf { it.value < cutoff }
        return if (leaving.isEmpty()) list else list.filterNot { leaving.containsKey(it.id) }
    }

    fun setView(v: InboxModel.View) {
        _view.value = v
        prefs.edit { putString("view", v.id) }
        when (v) {
            InboxModel.View.DISMISSED -> fetchHistory()
            InboxModel.View.SNOOZED -> fetchSnoozed()
            else -> Unit
        }
    }

    /** Search: the server's matches a moment after typing stops. */
    fun setQuery(q: String) {
        if (q == _query.value) return
        _query.value = q
        searchJob?.cancel()
        searchJob = ctx.scope.launch {
            delay(300)
            fetch(sync = false)
        }
    }

    fun refreshAccess() {
        _accessGranted.value = NotificationSettings.accessGranted(appContext)
    }

    /** Active notifications + all pending suggestions (+ the open view's list). [sync] pushes the outbox first. */
    fun fetch(sync: Boolean = true) {
        refreshAccess()
        if (sync && _accessGranted.value) NotificationSyncWorker.syncNow(appContext)
        val q = _query.value.takeIf { it.isNotBlank() }
        ctx.scope.launch {
            _loading.value = true
            try {
                val page = ctx.load("Notifications") { ctx.api.notifications.list("active", query = q) }
                if (page != null) {
                    _items.value = withoutLeaving(page.first)
                    _counts.value = if (leaving.isEmpty()) page.second else recount(_items.value, page.second)
                    _loadedOnce.value = true
                    _failed.value = false
                } else if (!_loadedOnce.value) _failed.value = true
                when (_view.value) {
                    InboxModel.View.SNOOZED -> fetchSnoozed()
                    InboxModel.View.DISMISSED -> fetchHistory()
                    else -> Unit
                }
                fetchSummaries()
                ctx.load("InboxSuggestions") { ctx.api.calls.suggestions("pending", source = "all") }?.let {
                    _suggestions.value = it
                    SuggestionsReceiver.reconcile(appContext, it.map { s -> s.id }.toSet())
                }
            } finally {
                _loading.value = false
            }
        }
    }

    /** A rewrite running on the server shows up a few seconds later, not at the next 20 s poll. */
    private suspend fun fetchSummaries() {
        ctx.load("InboxSummaries") { ctx.api.notifications.summaries() }?.let { s ->
            _summaries.value = s
            if (s.refreshing && summaryRecheck?.isActive != true) {
                summaryRecheck = ctx.scope.launch {
                    repeat(3) {
                        delay(4_000)
                        val next = ctx.load("InboxSummaries") { ctx.api.notifications.summaries() } ?: return@launch
                        _summaries.value = next
                        if (!next.refreshing) return@launch
                    }
                }
            }
        }
    }

    private val _loose = MutableStateFlow<Map<String, PhoneNotification>>(emptyMap())
    /** Notifications opened from elsewhere (search, Money) that no list holds. */
    val loose: StateFlow<Map<String, PhoneNotification>> = _loose.asStateFlow()

    private val _around = MutableStateFlow<Map<String, NotificationAround>>(emptyMap())
    /** What the opened notifications' pages show around them. */
    val around: StateFlow<Map<String, NotificationAround>> = _around.asStateFlow()

    fun loadAround(id: String) {
        ctx.scope.launch { ctx.load("Notification") { ctx.api.notifications.around(id) }?.let { _around.value = _around.value + (id to it) } }
    }

    /** Load notification [id] for the detail when no list holds it. */
    fun loadOne(id: String) {
        if (id in _loose.value) return
        ctx.scope.launch {
            ctx.load("Notification") { ctx.api.notifications.get(id) }?.let { _loose.value = _loose.value + (id to it) }
        }
    }

    fun fetchHistory() {
        val q = _query.value.takeIf { it.isNotBlank() }
        ctx.scope.launch {
            ctx.load("NotificationHistory") { ctx.api.notifications.list("dismissed", query = q, limit = 200) }?.let { (list, _) ->
                _history.value = list
            }
        }
    }

    fun fetchSnoozed() {
        val q = _query.value.takeIf { it.isNotBlank() }
        ctx.scope.launch {
            ctx.load("SnoozedNotifications") { ctx.api.notifications.list("snoozed", query = q, limit = 300) }?.let { (list, counts) ->
                _snoozed.value = list.sortedBy { it.snoozedUntil ?: "" }
                if (q == null) _counts.value = counts
            }
        }
    }

    /** While the Inbox is on screen, new notifications and triage results show up by themselves. */
    fun startPolling() {
        if (pollJob?.isActive == true) return
        pollJob = ctx.scope.launch {
            while (true) {
                fetch()
                delay(20_000)
            }
        }
    }

    fun stopPolling() {
        pollJob?.cancel()
        pollJob = null
    }

    // --- Snooze -------------------------------------------------------------------

    private fun PhoneNotification.target() = Snoozer.Target(id, key, appName, title)

    /** Snooze [list] until [untilMillis] (optimistic). Returns an undo action. */
    fun snooze(list: List<PhoneNotification>, untilMillis: Long): () -> Unit {
        if (list.isEmpty()) return {}
        val ids = list.map { it.id }.toSet()
        val before = _items.value
        leave(ids)
        _items.value = before.filterNot { it.id in ids }
        _counts.value = recount(_items.value, _counts.value).let { it.copy(snoozed = it.snoozed + list.size) }
        ctx.scope.launch {
            try {
                Snoozer.snooze(appContext, ctx.api, list.map { it.target() }, untilMillis)
                onChanged()
            } catch (e: CancellationException) {
                throw e
            } catch (e: Exception) {
                back(ids)
                _items.value = (_items.value.filterNot { it.id in ids } + list).sortedByDescending { it.postedAt }
                _counts.value = recount(_items.value, _counts.value).let { it.copy(snoozed = (it.snoozed - list.size).coerceAtLeast(0)) }
                ctx.messages.post("Couldn't snooze: ${ctx.texts.reason(e)}")
            }
        }
        return { wake(list) }
    }

    /** Snooze one until [untilMillis], with "Snoozed until Tomorrow 08:00 · Undo". */
    fun snoozeOne(n: PhoneNotification, untilMillis: Long) {
        val undo = snooze(listOf(n), untilMillis)
        val iso = java.time.Instant.ofEpochMilli(untilMillis).atZone(java.time.ZoneId.systemDefault()).toOffsetDateTime().toString()
        ctx.messages.postUndoable("Snoozed until ${InboxModel.whenLabel(iso, System.currentTimeMillis())}", onUndo = undo)
    }

    /** Back in the Inbox now (undo / Wake now). */
    fun wake(list: List<PhoneNotification>) {
        if (list.isEmpty()) return
        val ids = list.map { it.id }.toSet()
        back(ids)
        _snoozed.value = _snoozed.value.filterNot { it.id in ids }
        _items.value = (_items.value.filterNot { it.id in ids } + list.map { it.copy(snoozedUntil = null) })
            .sortedByDescending { it.postedAt }
        _counts.value = recount(_items.value, _counts.value).let { it.copy(snoozed = (it.snoozed - list.size).coerceAtLeast(0)) }
        ctx.action("Couldn't wake it") {
            Snoozer.wake(appContext, ctx.api, ids.toList(), list.mapNotNull { it.key })
            onChanged()
            true
        }
    }

    // --- Dismiss / restore ----------------------------------------------------

    /**
     * Dismiss [ids] now (optimistic). Returns an undo action for the snackbar.
     * With [dismissSuggestions] their pending suggestions go too. [first]: told to the server before it.
     */
    fun dismiss(ids: Collection<String>, dismissSuggestions: Boolean = false, first: suspend () -> Unit = {}): () -> Unit {
        val idSet = ids.toSet()
        if (idSet.isEmpty()) return {}
        val before = _items.value
        val removed = before.filter { it.id in idSet } + _snoozed.value.filter { it.id in idSet }
        leave(idSet)
        _items.value = before.filterNot { it.id in idSet }
        _snoozed.value = _snoozed.value.filterNot { it.id in idSet }
        _counts.value = recount(_items.value, _counts.value)
        val suggestionsBefore = _suggestions.value
        if (dismissSuggestions) {
            _suggestions.value = suggestionsBefore.filterNot { it.fromNotification && it.sourceId in idSet }
        }
        idSet.forEach { id ->
            (appContext.getSystemService(Context.NOTIFICATION_SERVICE) as android.app.NotificationManager)
                .cancel("alert:$id".hashCode())
        }
        if (dismissSuggestions) reconcileSuggestionNotifications()
        ctx.scope.launch {
            try {
                first()
                val keys = ctx.api.notifications.setStatus(idSet.toList(), "dismissed", dismissSuggestions = dismissSuggestions)
                DanaNotificationListener.cancel(keys)
                onChanged()
            } catch (e: CancellationException) {
                throw e
            } catch (e: Exception) {
                back(idSet)
                _items.value = (_items.value + removed).sortedByDescending { it.postedAt }
                _suggestions.value = suggestionsBefore
                _counts.value = recount(_items.value, _counts.value)
                ctx.messages.post("Couldn't dismiss: ${ctx.texts.reason(e)}")
            }
        }
        return { restore(removed) }
    }

    /** "Done" on one notification: dismissed here and on the phone, with "Done · Undo". */
    fun done(n: PhoneNotification) {
        val undo = dismiss(listOf(n.id))
        ctx.messages.postUndoable("Done: ${io.github.ronganam.dana.ui.components.isolate(InboxModel.rowText(n).title)}", onUndo = undo)
    }

    /** "Clear all n" on To clear: everything Dana suggests clearing, with Undo. */
    fun clearAllSuggested() {
        val ids = _items.value.filter { it.bucket == "dismiss" }.map { it.id }
        if (ids.isEmpty()) return
        val undo = dismiss(ids)
        ctx.messages.postUndoable(if (ids.size == 1) "Cleared 1 notification" else "Cleared ${ids.size} notifications", onUndo = undo)
    }

    /** Back to the Inbox (a dismissed one). */
    fun restore(list: List<PhoneNotification>) {
        if (list.isEmpty()) return
        val ids = list.map { it.id }
        back(ids)
        _items.value = (_items.value.filterNot { it.id in ids } + list.map { it.copy(status = "active") })
            .sortedByDescending { it.postedAt }
        _history.value = _history.value.filterNot { it.id in ids }
        _counts.value = recount(_items.value, _counts.value)
        ctx.action("Couldn't restore") {
            ctx.api.notifications.setStatus(ids, "active")
            onChanged()
            true
        }
    }

    /** A reply went out through the shade: it's handled, so it leaves the Inbox (no Undo: the message is sent). */
    fun replied(n: PhoneNotification, text: String) {
        dismiss(listOf(n.id), first = { runCatching { DanaNotificationListener.cancel(ctx.api.notifications.replied(n.id, text)) }.onFailure { if (it is CancellationException) throw it } })
        ctx.messages.post("Sent")
    }

    private fun recount(list: List<PhoneNotification>, old: NotificationCounts) = old.copy(
        needsYou = list.count { it.bucket == "needs_you" },
        normal = list.count { it.bucket == "normal" },
        dismiss = list.count { it.bucket == "dismiss" },
        active = list.size
    )

    // --- Rules ------------------------------------------------------------------

    /** The stored rule of an app (`mute` | `important` | `alert` | null). */
    fun ruleOf(packageName: String): String? = _apps.value.firstOrNull { it.packageName == packageName }?.rule

    /**
     * How Dana treats [packageName] (`mute` | `important` | `alert` | `none`),
     * at once, with the server's words and Undo (the rule and the buckets it moved).
     */
    fun setRule(packageName: String, appName: String, action: String) {
        val before = _apps.value
        _apps.value = if (before.any { it.packageName == packageName })
            before.map { if (it.packageName == packageName) it.copy(rule = action.takeIf { a -> a != "none" }) else it }
        else before + NotificationApp(packageName, appName, 0, 0, 0, 0, action.takeIf { it != "none" })
        ctx.scope.launch {
            try {
                val r = ctx.api.notifications.changeRule(packageName, action)
                val label = InboxModel.ruleOf(action).label
                val message = r.message.takeIf { it.isNotBlank() && it != "Done" } ?: "$label for ${io.github.ronganam.dana.ui.components.isolate(appName)}"
                val undoId = r.undoId
                if (undoId != null) ctx.messages.postUndoable(message, onUndo = { undo(undoId) { fetchApps() } }) else ctx.messages.post(message)
            } catch (e: CancellationException) {
                throw e
            } catch (e: Exception) {
                _apps.value = before
                ctx.messages.post("Couldn't change that: ${ctx.texts.reason(e)}")
            }
            fetch(sync = false)
            fetchApps()
            onChanged()
        }
    }

    /** Settings → Apps: the rule without a message (the page shows the choice). */
    fun setAppRule(packageName: String, action: String) {
        ctx.action("Couldn't save the rule") {
            ctx.api.notifications.setRule(packageName, action).also { if (it) { fetchApps(); fetch(sync = false); onChanged() } }
        }
    }

    /** Server undo (`POST /api/undo/{id}`), then everything fresh. */
    private fun undo(undoId: String, then: () -> Unit = {}) {
        ctx.scope.launch {
            try {
                if (ctx.api.now.undo(undoId) == UndoOutcome.TOO_LATE) ctx.messages.post("Too late to undo that")
            } catch (e: CancellationException) {
                throw e
            } catch (e: Exception) {
                ctx.messages.post("Couldn't undo: ${ctx.texts.reason(e)}")
            }
            then()
            fetch(sync = false)
            onChanged()
        }
    }

    /** Stop capturing an app on this phone and forget what the server has from it. */
    fun stopCapturing(packageName: String) {
        NotificationSettings.deny(appContext, packageName)
        _items.value = _items.value.filterNot { it.packageName == packageName }
        _counts.value = recount(_items.value, _counts.value)
        ctx.action("Couldn't delete that app's notifications") {
            ctx.api.notifications.deleteForApp(packageName).also { if (it) { fetch(); fetchApps(); onChanged() } }
        }
    }

    fun fetchApps() {
        ctx.scope.launch { ctx.load("NotificationApps") { ctx.api.notifications.apps() }?.let { _apps.value = it } }
    }

    // --- Suggestions --------------------------------------------------------------

    private fun setBusy(id: String, busy: Boolean) {
        _busy.value = if (busy) _busy.value + id else _busy.value - id
    }

    fun acceptSuggestion(s: CallSuggestion, overrides: SuggestionEdits = SuggestionEdits.None) {
        if (s.id in _busy.value) return
        setBusy(s.id, true)
        ctx.scope.launch {
            try {
                val result = ctx.api.calls.accept(s.id, overrides)
                _suggestions.value = _suggestions.value.filterNot { it.id == s.id }
                dropEmbedded(setOf(s.id))
                reconcileSuggestionNotifications()
                val title = io.github.ronganam.dana.ui.components.isolate(s.title)
                ctx.messages.post(if (result.kind == "event") "Added $title to your calendar" else "Added $title")
                onSuggestionsChanged()
            } catch (e: CancellationException) {
                throw e
            } catch (e: Exception) {
                ctx.messages.post(ctx.texts.reason(e))
            } finally {
                setBusy(s.id, false)
            }
        }
    }

    fun dismissSuggestion(s: CallSuggestion) = dismissSuggestions(listOf(s))

    /** Bulk dismiss (optimistic, restored on failure). */
    fun dismissSuggestions(list: List<CallSuggestion>) {
        if (list.isEmpty()) return
        val ids = list.map { it.id }.toSet()
        val before = _suggestions.value
        _suggestions.value = before.filterNot { it.id in ids }
        dropEmbedded(ids)
        reconcileSuggestionNotifications()
        ctx.scope.launch {
            try {
                ctx.api.calls.dismissMany(ids.toList())
                ctx.messages.post(if (ids.size == 1) "Suggestion dismissed" else "${ids.size} suggestions dismissed")
                onSuggestionsChanged()
            } catch (e: CancellationException) {
                throw e
            } catch (e: Exception) {
                _suggestions.value = before
                ctx.messages.post("Couldn't dismiss: ${ctx.texts.reason(e)}")
            }
        }
    }

    private fun reconcileSuggestionNotifications() =
        SuggestionsReceiver.reconcile(appContext, _suggestions.value.map { it.id }.toSet())

    private fun dropEmbedded(ids: Set<String>) {
        _items.value = _items.value.map { n ->
            if (n.suggestions.any { it.id in ids }) n.copy(suggestions = n.suggestions.filterNot { it.id in ids }) else n
        }
    }
}
