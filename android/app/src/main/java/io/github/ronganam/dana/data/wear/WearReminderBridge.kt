package io.github.ronganam.dana.data.wear

import io.github.ronganam.dana.protocol.ReminderAlarm
import io.github.ronganam.dana.protocol.ReminderHandled
import io.github.ronganam.dana.protocol.WearPaths
import android.app.NotificationManager
import android.content.Context
import io.github.ronganam.dana.RingingReminder
import io.github.ronganam.dana.RingingReminders
import android.util.Log
import com.google.android.gms.wearable.Wearable
import io.github.ronganam.dana.data.network.Zones

/**
 * Keeps the phone and watch reminder alarms in step.
 *
 * Reminders reach the phone as a `reminder` push event
 * ([io.github.ronganam.dana.ReminderReceiver]); each one is sent to the watch
 * on [WearPaths.REMINDER_ALARM], and the watch collects them on its one alarm
 * screen. Handling a reminder on either device (complete, snooze or dismiss)
 * takes it off the other one too.
 */
object WearReminderBridge {
    private const val TAG = "WearReminderBridge"

    /** Ring [reminders] on the watch, in their order. */
    fun forwardAlarms(context: Context, reminders: List<RingingReminder>) {
        val app = context.applicationContext
        // Send right away with the zones we know, so the watch never rings late;
        // refresh the cache for next time in the background.
        val zones = Zones.cached(app)
        sendToWatches(app, WearPaths.REMINDER_ALARM, reminders.map { ReminderAlarm(it.taskId, it.taskTitle, it.priority, it.triggerType, zones).encode() })
        Zones.refresh(app)
    }

    /** The phone handled the reminder: take it off the watch. */
    fun dismissOnWatch(context: Context, taskId: String) {
        if (taskId.isEmpty()) return
        sendToWatches(context, WearPaths.REMINDER_HANDLED_ON_PHONE, listOf(ReminderHandled(taskId).encode()))
    }

    /** The watch handled the reminder: clear its notification and take it off the reminder screen. */
    fun dismissOnPhone(context: Context, taskId: String) {
        if (taskId.isEmpty()) return
        val nm = context.getSystemService(Context.NOTIFICATION_SERVICE) as NotificationManager
        nm.cancel(taskId.hashCode())
        RingingReminders.remove(taskId)
    }

    /** Each of [payloads] to every connected watch on [path], in order. */
    private fun sendToWatches(context: Context, path: String, payloads: List<String>) {
        val app = context.applicationContext
        Wearable.getNodeClient(app).connectedNodes
            .addOnSuccessListener { nodes ->
                if (nodes.isEmpty()) Log.d(TAG, "No watch connected for $path")
                nodes.forEach { node ->
                    payloads.forEach { payload ->
                        Wearable.getMessageClient(app).sendMessage(node.id, path, payload.toByteArray())
                            .addOnFailureListener { e -> Log.w(TAG, "Couldn't send $path to ${node.displayName}", e) }
                    }
                }
            }
            .addOnFailureListener { e -> Log.w(TAG, "Couldn't list watches for $path", e) }
    }
}
