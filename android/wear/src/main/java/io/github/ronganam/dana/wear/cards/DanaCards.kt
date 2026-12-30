package io.github.ronganam.dana.wear.cards

import io.github.ronganam.dana.protocol.WearPaths
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.content.ComponentName
import android.content.Context
import android.content.Intent
import android.util.Log
import androidx.core.content.edit
import com.google.android.gms.wearable.DataEvent
import com.google.android.gms.wearable.DataEventBuffer
import io.github.ronganam.dana.protocol.WatchAgenda
import io.github.ronganam.dana.wear.tasks.ReminderOutbox
import io.github.ronganam.dana.wear.tiles.CalendarTileService
import io.github.ronganam.dana.wear.tiles.TasksTileService
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import androidx.core.app.NotificationCompat
import androidx.wear.tiles.TileService
import androidx.wear.watchface.complications.datasource.ComplicationDataSourceUpdateRequester
import io.github.ronganam.dana.wear.MainActivity
import io.github.ronganam.dana.wear.complications.InboxComplicationService
import io.github.ronganam.dana.wear.complications.ShoppingComplicationService
import io.github.ronganam.dana.wear.complications.WaitingComplicationService
import io.github.ronganam.dana.wear.face.FaceComplicationService
import io.github.ronganam.dana.wear.live.WatchWaiting
import io.github.ronganam.dana.wear.shopping.WatchShopping
import io.github.ronganam.dana.wear.tiles.ShoppingTileService
import io.github.ronganam.dana.wear.tiles.TodayTileService
import io.github.ronganam.dana.wear.tiles.WaitingTileService
import com.google.android.gms.wearable.CapabilityInfo
import com.google.android.gms.wearable.MessageEvent
import com.google.android.gms.wearable.WearableListenerService
import io.github.ronganam.dana.protocol.DanaSnapshot
import io.github.ronganam.dana.protocol.ReminderTaken
import io.github.ronganam.dana.protocol.WatchAlert
import io.github.ronganam.dana.protocol.WatchApproval
import io.github.ronganam.dana.protocol.WatchGate
import io.github.ronganam.dana.protocol.WatchMoment
import io.github.ronganam.dana.protocol.WearCard
import io.github.ronganam.dana.wear.alert.WatchAlerts
import io.github.ronganam.dana.wear.gate.WatchGates
import io.github.ronganam.dana.wear.live.ApprovalAlert
import io.github.ronganam.dana.wear.moment.WatchMoments
import io.github.ronganam.dana.wear.R

/**
 * Phone → watch Dana cards (see the phone's `data/wear/WearCards.kt`):
 *
 *   /wear/dana_card        {kind, title, subtitle, lines[], ref}  → one notification per kind (`caller`, `meeting`, `briefing`; `dana_reply` bridges from the phone by itself and is never duplicated here)
 *   /wear/dana_card_clear  {kind}                                → removes it (call ended)
 *   /wear/dana_approval    a request made here that waits for an OK → a buzz and its card ([ApprovalAlert])
 *   /wear/dana_gate        the gate is close, or what became of it → the big button ([WatchGates]); /wear/dana_gate_done takes it away
 *   /wear/dana_moment      something answered with one press → a buzz and its card ([WatchMoments]); /wear/dana_moment_done takes it away
 *   /wear/dana_snapshot    trimmed widget snapshot, also as the data item /dana_snapshot → Today / Waiting / Shopping tiles, complications, the Shopping and Live / Waiting screens, the Ongoing Activity
 */
class DanaCardListenerService : WearableListenerService() {

    override fun onMessageReceived(event: MessageEvent) {
        super.onMessageReceived(event)
        val text = String(event.data)
        when (event.path) {
            WearPaths.CARD -> WearCard.decode(text)?.let { showCard(this, it) } ?: Log.w(TAG, "Bad payload on ${event.path}")
            WearPaths.CARD_CLEAR -> WearCard.decode(text)?.let { notificationManager(this).cancel(notificationId(it.kind)) }
                ?: Log.w(TAG, "Bad payload on ${event.path}")
            WearPaths.APPROVAL_ASKED -> WatchApproval.decode(text)?.let { ApprovalAlert.asked(this, it) } ?: Log.w(TAG, "Bad payload on ${event.path}")
            WearPaths.ALERT -> WatchAlert.decode(text)?.let { WatchAlerts.ring(this, it) } ?: Log.w(TAG, "Bad payload on ${event.path}")
            WearPaths.ALERT_DONE -> WatchAlert.decode(text)?.let { WatchAlerts.over(this, it.id) } ?: Log.w(TAG, "Bad payload on ${event.path}")
            WearPaths.GATE -> WatchGate.decode(text)?.let { WatchGates.said(this, it) } ?: Log.w(TAG, "Bad payload on ${event.path}")
            WearPaths.GATE_DONE -> WatchGate.decode(text)?.let { WatchGates.over(this, it.id) } ?: Log.w(TAG, "Bad payload on ${event.path}")
            WearPaths.MOMENT -> WatchMoment.decode(text)?.let { WatchMoments.said(this, it) } ?: Log.w(TAG, "Bad payload on ${event.path}")
            WearPaths.MOMENT_DONE -> WatchMoment.decode(text)?.let { WatchMoments.over(this, it.id) } ?: Log.w(TAG, "Bad payload on ${event.path}")
            WearPaths.REMINDER_TAKEN -> ReminderTaken.decode(text)?.let { ReminderOutbox.taken(this, it) } ?: Log.w(TAG, "Bad payload on ${event.path}")
            WearPaths.SNAPSHOT -> DanaSnapshot.decode(text)?.let { SnapshotStore.save(this, it) } ?: Log.w(TAG, "Bad payload on ${event.path}")
        }
    }

    /** The same snapshot as a data item: the one that arrives when the watch was out of reach. */
    override fun onDataChanged(events: DataEventBuffer) {
        for (event in events) {
            if (event.type != DataEvent.TYPE_CHANGED || event.dataItem.uri.path != WearPaths.SNAPSHOT_ITEM) continue
            event.dataItem.data?.let { DanaSnapshot.decode(String(it)) }?.let { SnapshotStore.save(this, it) }
        }
    }

    /** The phone is back in reach: what was done here meanwhile goes to it, and an old day is asked for again. */
    override fun onCapabilityChanged(info: CapabilityInfo) {
        if (info.name != WearPaths.PHONE_CAPABILITY || info.nodes.isEmpty()) return
        ReminderOutbox.flush(this)
        SnapshotStore.freshen(this, back = true)
    }

    companion object {
        private const val TAG = "DanaCards"

        private const val CHANNEL_CALLER = "dana_caller"
        private const val CHANNEL_CARDS = "dana_cards"

        fun notificationId(kind: String) = 7100 + (kind.hashCode() and 0xff)

        private fun notificationManager(context: Context) =
            context.getSystemService(Context.NOTIFICATION_SERVICE) as NotificationManager

        private fun ensureChannels(context: Context, nm: NotificationManager) {
            nm.createNotificationChannel(
                NotificationChannel(CHANNEL_CALLER, context.getString(R.string.channel_caller), NotificationManager.IMPORTANCE_HIGH).apply {
                    description = context.getString(R.string.channel_caller_description)
                    enableVibration(false) // the ringing phone already buzzes the watch
                }
            )
            nm.createNotificationChannel(
                NotificationChannel(CHANNEL_CARDS, context.getString(R.string.channel_cards), NotificationManager.IMPORTANCE_DEFAULT).apply {
                    description = context.getString(R.string.channel_cards_description)
                }
            )
        }

        fun showCard(context: Context, card: WearCard) {
            val kind = card.kind
            val title = card.title
            if (kind.isBlank() || title.isBlank()) return
            val subtitle = card.subtitle
            val lines = card.lines.filter { it.isNotBlank() }

            val nm = notificationManager(context)
            ensureChannels(context, nm)
            val open = PendingIntent.getActivity(
                context, notificationId(kind),
                Intent(context, MainActivity::class.java).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK),
                PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE
            )
            val style = NotificationCompat.InboxStyle().setBigContentTitle(title)
            if (subtitle.isNotBlank()) style.setSummaryText(subtitle)
            lines.forEach { style.addLine(it) }

            val caller = kind == "caller"
            val builder = NotificationCompat.Builder(context, if (caller) CHANNEL_CALLER else CHANNEL_CARDS)
                .setSmallIcon(android.R.drawable.ic_dialog_info)
                .setContentTitle(title)
                .setContentText(subtitle.ifBlank { lines.firstOrNull().orEmpty() })
                .setStyle(style)
                .setContentIntent(open)
                .setAutoCancel(true)
                .setOnlyAlertOnce(true)
                .setCategory(if (caller) NotificationCompat.CATEGORY_CALL else NotificationCompat.CATEGORY_REMINDER)
                .setPriority(if (caller) NotificationCompat.PRIORITY_HIGH else NotificationCompat.PRIORITY_DEFAULT)
            // A caller card the phone never clears (lost message) shouldn't linger.
            if (caller) builder.setTimeoutAfter(10 * 60 * 1000L)
            if (kind == "meeting") builder.setTimeoutAfter(30 * 60 * 1000L)
            try {
                nm.notify(notificationId(kind), builder.build())
            } catch (e: SecurityException) {
                Log.w(TAG, "Notification permission missing", e)
            }
        }
    }
}

/**
 * The phone's last snapshot ([DanaSnapshot]), read once per process and kept: the face alone asks for
 * it eight times in a row. What the watch shows of the day comes from [agenda], the same for the
 * face, the tiles and the Day.
 */
object SnapshotStore {
    private const val TAG = "SnapshotStore"
    private const val PREFS = "DanaWearPrefs"
    private const val KEY = "dana_snapshot"
    /** Older than this when the watch looks at it: the phone is asked for a new one, at most this often. */
    private const val STALE_MS = 40 * 60_000L
    private const val RETRY_MS = 60_000L

    private var read = false
    private var last: DanaSnapshot? = null
    @Volatile private var askedAt = 0L
    private val _agenda = MutableStateFlow<WatchAgenda?>(null)

    /** The last snapshot; null before the phone sent one. */
    @Synchronized
    fun load(context: Context): DanaSnapshot? {
        if (!read) {
            last = DanaSnapshot.decode(context.getSharedPreferences(PREFS, Context.MODE_PRIVATE).getString(KEY, null))
            read = true
            _agenda.value = shown(context, last)
        }
        return last
    }

    /** The coming days without the reminders handled here a moment ago; null before the phone sent any. */
    fun agenda(context: Context): StateFlow<WatchAgenda?> {
        load(context)
        return _agenda.asStateFlow()
    }

    private fun shown(context: Context, s: DanaSnapshot?): WatchAgenda? {
        val agenda = s?.agenda ?: return null
        val hidden = ReminderOutbox.hidden(context)
        // Not when it was read: that alone changes nothing on the screen.
        return agenda.copy(reminders = agenda.reminders.filter { it.id !in hidden }, readAt = 0)
    }

    /** A new snapshot from the phone: stored, then what shows a part of it that changed follows. */
    fun save(context: Context, snapshot: DanaSnapshot) {
        val had: DanaSnapshot?
        val dayChanged: Boolean
        synchronized(this) {
            had = load(context)
            if (!snapshot.replaces(had, System.currentTimeMillis())) return
            store(context, snapshot)
            ReminderOutbox.settle(context, snapshot)
            dayChanged = publish(context)
        }
        ReminderOutbox.flush(context)
        WatchShopping.onSnapshot(context, snapshot)
        if (snapshot.shopping != had?.shopping || snapshot.shoppingCount != had?.shoppingCount || snapshot.shoppingCanEdit != had?.shoppingCanEdit) shoppingChanged(context)
        WatchWaiting.onSnapshot(context, snapshot)
        if (snapshot.inboxNeeds != had?.inboxNeeds) complication(context, InboxComplicationService::class.java)
        if (dayChanged || snapshot.briefingHeadline != had?.briefingHeadline || snapshot.briefingDate != had?.briefingDate) refreshDay(context)
    }

    @Synchronized
    private fun store(context: Context, snapshot: DanaSnapshot) {
        last = snapshot
        read = true
        context.getSharedPreferences(PREFS, Context.MODE_PRIVATE).edit { putString(KEY, snapshot.encode()) }
    }

    /** A reminder was handled (or taken back) on the watch: gone from the face and the tiles before the phone says so. */
    fun remindersChanged(context: Context) {
        if (publish(context)) refreshDay(context)
    }

    /** [agenda] from the last snapshot and what was handled here; true when it changed. One at a time, or an older one could win. */
    @Synchronized
    private fun publish(context: Context): Boolean {
        val agenda = shown(context, load(context))
        val changed = agenda != _agenda.value
        _agenda.value = agenda
        return changed
    }

    /** What is looked at now may be old (the phone was away, or is [back]): ask for the day again, quietly. */
    fun freshen(context: Context, back: Boolean = false) {
        val now = System.currentTimeMillis()
        synchronized(this) {
            if (now - (load(context)?.let { it.agenda?.readAt?.takeIf { at -> at > 0 } ?: it.updatedAt } ?: 0L) < STALE_MS || (!back && now - askedAt in 0 until STALE_MS)) return
            askedAt = now
        }
        // Not in reach: the next look asks again.
        WatchWaiting.requestFresh(context) { askedAt = now - STALE_MS + RETRY_MS }
    }

    /** Drop one suggestion locally right after Accept / Dismiss, before the phone's next snapshot. */
    fun removeSuggestion(context: Context, id: String) {
        synchronized(this) {
            val o = load(context) ?: return
            val kept = o.suggestions.filter { it.id != id }
            if (kept.size == o.suggestions.size) return
            store(context, o.copy(suggestions = kept, suggestionCount = (o.suggestionCount - 1).coerceAtLeast(0)))
        }
        tile(context, WaitingTileService::class.java)
    }

    /** What is left to buy changed. */
    fun shoppingChanged(context: Context) {
        tile(context, ShoppingTileService::class.java)
        complication(context, ShoppingComplicationService::class.java)
    }

    /** The face's parts and the tiles of the day. */
    private fun refreshDay(context: Context) {
        tile(context, TodayTileService::class.java)
        tile(context, CalendarTileService::class.java)
        tile(context, TasksTileService::class.java)
        FaceComplicationService.refresh(context)
    }

    private fun tile(context: Context, cls: Class<out TileService>) {
        runCatching { TileService.getUpdater(context).requestUpdate(cls) }.onFailure { Log.d(TAG, "Tile update request failed: ${it.message}") }
    }

    private fun complication(context: Context, cls: Class<*>) {
        runCatching { ComplicationDataSourceUpdateRequester.create(context, ComponentName(context, cls)).requestUpdateAll() }
            .onFailure { Log.d(TAG, "Complication update request failed: ${it.message}") }
    }
}
