package io.github.ronganam.dana.widgets

import io.github.ronganam.dana.data.sync.TaskActionQueue
import io.github.ronganam.dana.data.network.text
import io.github.ronganam.dana.data.network.ServerConfig
import android.content.Context
import android.util.Log
import androidx.work.CoroutineWorker
import androidx.work.ExistingPeriodicWorkPolicy
import androidx.work.ExistingWorkPolicy
import androidx.work.NetworkType
import androidx.work.OneTimeWorkRequestBuilder
import androidx.work.PeriodicWorkRequestBuilder
import androidx.work.WorkManager
import androidx.work.WorkerParameters
import androidx.work.Constraints
import androidx.glance.appwidget.GlanceAppWidget
import androidx.glance.appwidget.updateAll
import kotlinx.coroutines.CancellationException
import io.github.ronganam.dana.DanaCards
import kotlinx.coroutines.async
import kotlinx.coroutines.coroutineScope
import kotlinx.coroutines.withTimeoutOrNull
import kotlinx.coroutines.launch
import io.github.ronganam.dana.protocol.DanaSnapshot
import io.github.ronganam.dana.protocol.SnapshotEvent
import io.github.ronganam.dana.protocol.SnapshotPerson
import io.github.ronganam.dana.protocol.SnapshotSuggestion
import io.github.ronganam.dana.protocol.SnapshotTask
import io.github.ronganam.dana.protocol.WatchAgenda
import io.github.ronganam.dana.data.wear.WatchAgendas
import io.github.ronganam.dana.data.wear.WatchLiveBridge
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale
import java.util.concurrent.TimeUnit
import androidx.core.content.edit

/**
 * The snapshot the watch gets ([DanaSnapshot], prefs `widget_snapshot`), which the People widget reads too; the day's
 * widgets draw from [WidgetStore], the Shopping widget from `ShoppingSync`. [WidgetRefreshWorker] rebuilds it every 30
 * minutes, when the app opens, after a widget action, when a briefing push arrives and when the phone is paired anew or
 * unpaired ([WidgetRefreshWorker.reset]: the old pairing's snapshot is dropped first).
 */
object WidgetSnapshot {
    private const val KEY = "widget_snapshot"

    /** The stored snapshot; an empty one when there is none yet. */
    fun stored(context: Context): DanaSnapshot =
        DanaSnapshot.decode(ServerConfig.prefs(context).getString(KEY, null)) ?: DanaSnapshot()

    fun people(context: Context): List<WidgetPerson> =
        stored(context).people.map { WidgetPerson(it.id, it.name, it.initials, it.ago, it.phone, it.open, it.drifting) }

    fun save(context: Context, snapshot: DanaSnapshot, commit: Boolean = false) {
        ServerConfig.prefs(context).edit(commit = commit) { putString(KEY, snapshot.encode()) }
    }
}

data class WidgetPerson(val id: String, val name: String, val initials: String, val ago: String, val phone: String, val open: Int, val drifting: Boolean)

class WidgetRefreshWorker(context: Context, params: WorkerParameters) : CoroutineWorker(context, params) {

    override suspend fun doWork(): Result {
        KeptStore.refreshAll(applicationContext.also { WidgetStore.load(it) })
        val ok = runCatching { build(applicationContext) }.onFailure { Log.w(TAG, "Widget refresh failed", it) }.isSuccess
        DanaWidgetsImpl.updateAll(applicationContext)
        return if (ok) Result.success() else Result.retry()
    }

    companion object {
        private const val TAG = "WidgetRefresh"

        private suspend fun <T> safe(block: suspend () -> T): T? = withTimeoutOrNull(12_000) { runCatching { block() }.getOrNull() }

        suspend fun build(context: Context) = coroutineScope {
            val api = ServerConfig.load(context).api()
            // Reminder actions that wait for the server go first, so what is read knows of them.
            if (TaskActionQueue.pendingCount(context) > 0) safe { TaskActionQueue.flush(context) }
            val readAt = System.currentTimeMillis()
            val briefing = async { safe { api.people.briefingToday() } }
            val tasks = async { safe { api.tasks.tasks() } }
            val sugg = async { safe { api.calls.suggestions("pending", "all") } }
            val people = async { safe { api.people.people("pinned") } }
            val inbox = async { safe { api.notifications.list("active", limit = 1).second } }
            val day = async { safe { WidgetStore.heard(context, api.now.nowText()) } }
            val summaries = async { safe { api.notifications.summaries() } }
            // The shopping list goes through the same cache and queue as the Shopping screen.
            val shopping = async { safe { io.github.ronganam.dana.data.shopping.ShoppingSync.get(context).refresh() } }
            val events = async { safe { api.tasks.calendarEvents() } }

            var o = WidgetSnapshot.stored(context)
            val today = SimpleDateFormat("yyyy-MM-dd", Locale.US).format(Date())

            o = briefing.await()?.let { b ->
                DanaCards.storeBriefingQuietly(context, b)
                o.copy(briefingHeadline = b.headline, briefingPoints = b.points)
            } ?: if (o.briefingDate != today) o.copy(briefingHeadline = null, briefingPoints = emptyList()) else o
            o = o.copy(briefingDate = today)

            tasks.await()?.let { list ->
                val open = list.filter { it.status == "needs_action" }
                val ranked = open.sortedWith(compareBy(
                    { t -> t.dueDate?.take(10)?.let { if (it <= today) 0 else 1 } ?: 2 },
                    { t -> when (t.priority) { "urgent" -> 0; "high" -> 1; "medium" -> 2; else -> 3 } },
                    { t -> t.dueDate ?: "9999" },
                ))
                o = o.copy(tasks = ranked.take(6).map { t ->
                    val due = t.dueDate?.take(10)
                    SnapshotTask(t.id, t.title, when {
                        due == null -> ""
                        due < today -> "overdue"
                        due == today -> "today"
                        else -> due.substring(5)
                    })
                })
            }
            sugg.await()?.let { list ->
                o = o.copy(
                    suggestionCount = list.size,
                    suggestions = list.take(3).map { s ->
                        SnapshotSuggestion(s.id, s.payload.text("title").orEmpty(), if (s.sourceType == "notification") "notification" else "call")
                    }
                )
            }
            people.await()?.let { list ->
                val shown = list.filter { it.pinned }.ifEmpty { list }.take(6)
                o = o.copy(people = shown.map { p ->
                    SnapshotPerson(
                        id = p.id, name = p.name, initials = p.initials, ago = p.stats.lastContactAgo,
                        phone = p.phones.firstOrNull()?.let { "+$it" } ?: "", open = p.openTasks, drifting = p.stats.drifting
                    )
                })
            }
            val now = day.await()
            // The same count as the app's Messages badge: the conversations waiting for an answer.
            inbox.await()?.let { c -> o = o.copy(inboxNeeds = now?.notifications?.people ?: c.needsYou, inboxActive = c.active) }
            summaries.await()?.let { s -> o = o.copy(inboxPoints = s.overall?.points.orEmpty().take(3)) }
            shopping.await()
            o = io.github.ronganam.dana.data.shopping.ShoppingSnapshot.apply(o, io.github.ronganam.dana.data.shopping.ShoppingSync.get(context).shown())
            events.await()?.let { list ->
                o = o.copy(events = todaysEvents(list).take(4).map { SnapshotEvent(it.first, it.second) })
            }
            // What could not be read stays as the watch has it: it lets go by itself of what has passed.
            val had = o.agenda ?: WatchAgenda()
            o = o.copy(agenda = WatchAgenda(
                events = events.await()?.let { WatchAgendas.events(it, java.time.ZonedDateTime.now()) } ?: had.events,
                reminders = tasks.await()?.let { WatchAgendas.reminders(it, java.time.ZonedDateTime.now()) } ?: had.reminders,
                glances = now?.let { WatchAgendas.glances(it.glances) } ?: had.glances,
                readAt = if (tasks.await() != null) readAt else had.readAt,
            ))
            o = o.copy(updatedAt = System.currentTimeMillis())
            WidgetSnapshot.save(context, o)
            // What is live and waiting goes with it, and the day's points.
            safe { io.github.ronganam.dana.data.wear.WatchLiveBridge.refresh(context, send = false, read = now) }
            io.github.ronganam.dana.data.wear.WearCards.sendSnapshot(context, o)
        }

        /** Today's events that haven't ended, as (HH:mm | "all day", title), in the phone's zone. */
        fun todaysEvents(events: List<io.github.ronganam.dana.data.models.CalendarEvent>): List<Pair<String, String>> {
            val zone = java.time.ZoneId.systemDefault()
            val now = java.time.ZonedDateTime.now(zone)
            val today = now.toLocalDate()
            fun parse(s: String): java.time.ZonedDateTime? = runCatching {
                java.time.OffsetDateTime.parse(s.replace("Z", "+00:00")).atZoneSameInstant(zone)
            }.getOrNull()
            return events.mapNotNull { e ->
                val start = e.start.orEmpty()
                val title = e.title
                if (start.length <= 10) {
                    if (start == today.toString()) "all day" to title else null
                } else {
                    val s = parse(start) ?: return@mapNotNull null
                    val end = parse(e.end.orEmpty()) ?: s
                    if (s.toLocalDate() != today || end.isBefore(now)) null
                    else "%02d:%02d".format(s.hour, s.minute) to title
                }
            }.sortedBy { if (it.first == "all day") "" else it.first }
        }

        fun schedule(context: Context) {
            val wm = WorkManager.getInstance(context)
            wm.enqueueUniquePeriodicWork(
                "dana_widgets", ExistingPeriodicWorkPolicy.KEEP,
                PeriodicWorkRequestBuilder<WidgetRefreshWorker>(30, TimeUnit.MINUTES)
                    .setConstraints(Constraints.Builder().setRequiredNetworkType(NetworkType.CONNECTED).build())
                    .build()
            )
        }

        /** A new pairing (or none): an empty snapshot drawn at once, then a fresh read when paired. */
        fun reset(context: Context) {
            WidgetSnapshot.save(context, DanaSnapshot(), commit = true)
            WatchLiveBridge.forget(context)
            WidgetStore.forget(context)
            io.github.ronganam.dana.push.Shade.forget(context)
            ShoppingWidgetSync.changed(context)
            kotlinx.coroutines.CoroutineScope(kotlinx.coroutines.Dispatchers.Default).launch { DanaWidgetsImpl.updateAll(context) }
            if (ServerConfig.load(context).isConfigured) refreshNow(context)
        }

        fun refreshNow(context: Context) {
            WorkManager.getInstance(context).enqueueUniqueWork(
                "dana_widgets_now", ExistingWorkPolicy.REPLACE,
                OneTimeWorkRequestBuilder<WidgetRefreshWorker>().build()
            )
        }
    }
}

/** Drawing the widgets that are placed. */
object DanaWidgetsImpl {
    private const val TAG = "DanaWidgets"
    private val day = listOf(NowWidget(), DayWidget(), NeedsWidget(), NextWidget(), AskWidget(), PeopleWidget(), KeptWidget(), ShoppingWidget())

    private suspend fun draw(context: Context, widgets: List<GlanceAppWidget>) {
        for (w in widgets) runCatching { w.updateAll(context) }.onFailure { if (it is CancellationException) throw it; Log.w(TAG, "${w.javaClass.simpleName} not drawn", it) }
    }

    /** Everything that has the day, or its colours, in it. */
    suspend fun updateDay(context: Context) = draw(context, day)
    suspend fun updateKept(context: Context) = draw(context, listOf(KeptWidget()))
    suspend fun updateAll(context: Context) { WidgetStore.load(context); draw(context, day) }

    /** Whether any widget is on a home screen: without one the clock is not worth following. */
    fun anyDay(context: Context): Boolean {
        val m = android.appwidget.AppWidgetManager.getInstance(context) ?: return false
        return m.getInstalledProvidersForPackage(context.packageName, null).any { m.getAppWidgetIds(it.provider).isNotEmpty() }
    }

    /** What the picker shows of each widget (Android 15 and later), made once per version of the app. */
    suspend fun previews(context: Context) {
        if (android.os.Build.VERSION.SDK_INT < 35) return
        val prefs = ServerConfig.prefs(context)
        if (prefs.getInt("widget_previews", 0) == io.github.ronganam.dana.BuildConfig.VERSION_CODE) return
        val manager = androidx.glance.appwidget.GlanceAppWidgetManager(context)
        val receivers = listOf(InboxWidgetReceiver::class, TodayWidgetReceiver::class, WaitingWidgetReceiver::class, NextWidgetReceiver::class, KeptWidgetReceiver::class)
        val ok = receivers.all { r -> runCatching { manager.setWidgetPreviews(r) == androidx.glance.appwidget.GlanceAppWidgetManager.SET_WIDGET_PREVIEWS_RESULT_SUCCESS }.getOrDefault(false) }
        if (ok) prefs.edit { putInt("widget_previews", io.github.ronganam.dana.BuildConfig.VERSION_CODE) }
    }
}
