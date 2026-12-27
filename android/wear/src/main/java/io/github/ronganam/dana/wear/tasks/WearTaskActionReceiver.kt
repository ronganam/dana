package io.github.ronganam.dana.wear.tasks

import io.github.ronganam.dana.protocol.SnoozeRequest
import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent

class WearTaskActionReceiver : BroadcastReceiver() {

    override fun onReceive(context: Context, intent: Intent) {
        val action = intent.getStringExtra("action") ?: return
        val taskId = intent.getStringExtra("task_id") ?: return

        when (action) {
            "complete" -> ReminderOutbox.complete(context, taskId)
            "snooze" -> ReminderOutbox.snooze(context, SnoozeRequest(taskId, "time", minutes = intent.getIntExtra("snooze_minutes", 60)))
        }

        // Clears our notification and stops the phone's alarm too.
        WearReminderSync.handledOnWatch(context, taskId)
    }
}
