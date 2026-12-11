package io.github.ronganam.dana.wear.tasks

import io.github.ronganam.dana.protocol.ReminderHandled
import io.github.ronganam.dana.protocol.WearPaths
import android.app.NotificationManager
import android.content.Context
import android.util.Log
import com.google.android.gms.wearable.Wearable
import io.github.ronganam.dana.protocol.decodeOrNull
import kotlinx.serialization.builtins.ListSerializer
import kotlinx.serialization.builtins.serializer

/**
 * Watch half of the phone/watch reminder sync (phone side:
 * `WearReminderBridge`). Handling a reminder here takes it off the phone,
 * and the phone takes ours off when it is handled there; each also leaves
 * the watch's alarm screen ([WearRinging]).
 */
object WearReminderSync {
    /** Zones forwarded with the last alarm (JSON array of names). */
    const val PREFS = "wear_reminders"
    const val KEY_ZONES = "zones"

    fun zones(context: Context): List<String> {
        val raw = context.getSharedPreferences(PREFS, Context.MODE_PRIVATE).getString(KEY_ZONES, null)
        return raw?.let { ListSerializer(String.serializer()).decodeOrNull(it) }
            ?.takeIf { it.isNotEmpty() }
            ?: listOf("Home")
    }

    fun notificationId(taskId: String) = taskId.hashCode()

    /** The reminder was handled on the watch: clear it here and on the phone. */
    fun handledOnWatch(context: Context, taskId: String) {
        if (taskId.isEmpty()) return
        cancelNotification(context, taskId)
        WearRinging.remove(taskId)
        sendToPhone(context, WearPaths.REMINDER_HANDLED_ON_WATCH, ReminderHandled(taskId).encode())
    }

    /** The phone handled the reminder: take it off here. */
    fun closeLocally(context: Context, taskId: String) {
        cancelNotification(context, taskId)
        WearRinging.remove(taskId)
    }

    private fun cancelNotification(context: Context, taskId: String) {
        (context.getSystemService(Context.NOTIFICATION_SERVICE) as NotificationManager).cancel(notificationId(taskId))
    }

    fun sendToPhone(context: Context, path: String, payload: String) {
        val app = context.applicationContext
        Wearable.getNodeClient(app).connectedNodes
            .addOnSuccessListener { nodes ->
                val phoneId = nodes.firstOrNull()?.id ?: return@addOnSuccessListener
                Wearable.getMessageClient(app).sendMessage(phoneId, path, payload.toByteArray())
                    .addOnFailureListener { e -> Log.w("WearReminderSync", "Couldn't send $path", e) }
            }
    }
}
