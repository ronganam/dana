package io.github.ronganam.dana.wear.debug

import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.os.Handler
import android.os.Looper
import android.util.Base64
import android.util.Log
import androidx.core.content.edit
import io.github.ronganam.dana.protocol.DanaSnapshot
import io.github.ronganam.dana.protocol.WearPaths
import io.github.ronganam.dana.protocol.WatchAlert
import io.github.ronganam.dana.protocol.WatchApproval
import io.github.ronganam.dana.protocol.WatchGate
import io.github.ronganam.dana.protocol.WatchMoment
import io.github.ronganam.dana.protocol.WearTaskItem
import io.github.ronganam.dana.wear.alert.WatchAlerts
import io.github.ronganam.dana.wear.cards.SnapshotStore
import io.github.ronganam.dana.wear.gate.WatchGates
import io.github.ronganam.dana.wear.live.ApprovalAlert
import io.github.ronganam.dana.wear.live.WatchWaiting
import io.github.ronganam.dana.wear.moment.WatchMoments

/**
 * Debug builds only: sample data for the Tasks and assistant screens on a
 * watch with no phone (emulators can't pair), to look at and measure them.
 * Off until [DebugSampleReceiver] gives it something:
 *
 *   adb -s <watch> shell am broadcast -n io.github.ronganam.dana/.wear.debug.DebugSampleReceiver \
 *       --es tasks_b64 <base64 JSON list of tasks, or "off">  --es reply_b64 <base64 reply frame>
 *
 * `asked_b64` (a `WatchApproval`) is a request that waits for an OK, as the phone tells it;
 * `alert_b64` (a `WatchAlert`) an alert that must not be missed (without `until`: it is over).
 * `gate_b64` (a `WatchGate`) the gate button (without `until`: it is over).
 * `moment_b64` (a `WatchMoment`) a card that is answered with one press (without `title`: it is over).
 * `snapshot_b64` (a `DanaSnapshot`) is everything the phone keeps on the watch.
 * `tasks_b64` stands in for the phone's [WearPaths.GET_TASKS] answer (Done
 * and Snooze then act on that list); `reply_b64` is handed to the assistant
 * screen as if the phone had sent it on the send-message answer path.
 */
object DebugSamples {
    private const val PREFS = "debug_samples"
    private val main = Handler(Looper.getMainLooper())
    private var threadFeed: ((path: String, json: String) -> Unit)? = null

    /** The sample tasks, or null when none are set (the phone is asked). */
    fun tasks(context: Context): List<WearTaskItem>? =
        context.getSharedPreferences(PREFS, Context.MODE_PRIVATE).getString("tasks", null)?.let { WearTaskItem.decodeList(it) }

    /** Done / Snooze on a sample task: it leaves the sample list. */
    fun removeTask(context: Context, id: String) {
        val left = tasks(context)?.filter { it.id != id } ?: return
        setTasks(context, WearTaskItem.encodeList(left))
    }

    internal fun setTasks(context: Context, json: String?) {
        context.getSharedPreferences(PREFS, Context.MODE_PRIVATE).edit { putString("tasks", json) }
    }

    /** The assistant screen's ViewModel takes sample frames here while it lives (null detaches). */
    fun attachThread(feed: ((path: String, json: String) -> Unit)?) {
        threadFeed = feed
    }

    internal fun sendReply(json: String) {
        main.post { threadFeed?.invoke(WearPaths.response(WearPaths.SEND_MESSAGE), json) ?: Log.w("DebugSamples", "No assistant screen") }
    }
}

/** Debug builds only: drives [DebugSamples] from adb (see there). */
class DebugSampleReceiver : BroadcastReceiver() {
    override fun onReceive(context: Context, intent: Intent) {
        val app = context.applicationContext
        fun text(b64: String) = String(Base64.decode(b64, Base64.DEFAULT))
        intent.getStringExtra("tasks_b64")?.let { DebugSamples.setTasks(app, if (it == "off") null else text(it)) }
        intent.getStringExtra("asked_b64")?.let { WatchApproval.decode(text(it))?.let { a -> ApprovalAlert.asked(app, a) } }
        intent.getStringExtra("alert_b64")?.let { WatchAlert.decode(text(it))?.let { a -> if (a.until == 0L) WatchAlerts.over(app, a.id) else WatchAlerts.ring(app, a) } }
        intent.getStringExtra("gate_b64")?.let { WatchGate.decode(text(it))?.let { g -> if (g.until == 0L) WatchGates.over(app, g.id) else WatchGates.said(app, g) } }
        intent.getStringExtra("moment_b64")?.let { WatchMoment.decode(text(it))?.let { m -> if (m.title.isBlank()) WatchMoments.over(app, m.id) else WatchMoments.said(app, m) } }
        intent.getStringExtra("snapshot_b64")?.let { DanaSnapshot.decode(text(it))?.let { s -> SnapshotStore.save(app, s); WatchWaiting.onSnapshot(app, s) } }
        intent.getStringExtra("reply_b64")?.let { DebugSamples.sendReply(text(it)) }
        Log.i("DebugSamples", "tasks=${DebugSamples.tasks(app)?.size ?: "off"}")
    }
}
