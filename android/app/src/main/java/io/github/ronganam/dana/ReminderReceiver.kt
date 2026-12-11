package io.github.ronganam.dana

import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.content.Context
import android.content.Intent
import android.util.Log
import androidx.core.app.NotificationCompat
import io.github.ronganam.dana.R

/**
 * Task reminders from the server (`reminder` push event, see
 * [io.github.ronganam.dana.push.PhoneEvents]): rings the watch, posts one alarm
 * notification per task and opens the one [ReminderActivity] full screen with
 * all of them.
 */
object ReminderReceiver {

    const val QUIET_CHANNEL = "reminders_quiet"
    private const val CHANNEL = "reminders_channel"

    /** The intent extra with the reminders that arrived together ([RingingReminder.encode]). */
    const val EXTRA_REMINDERS = "reminders"

    /** The server says the task was handled elsewhere: drop its notification and take it off the screen. */
    fun clear(context: Context, taskId: String) {
        (context.getSystemService(Context.NOTIFICATION_SERVICE) as NotificationManager).cancel(taskId.hashCode())
        RingingReminders.remove(taskId)
    }

    /** The intent that opens the reminder screen with [reminders] joining what rings. */
    fun screenIntent(context: Context, reminders: List<RingingReminder>): Intent =
        Intent(context, ReminderActivity::class.java).apply {
            putExtra(EXTRA_REMINDERS, RingingReminder.encode(reminders))
            flags = Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_SINGLE_TOP
        }

    /** The reminders an intent of [screenIntent] carries. */
    fun reminders(intent: Intent?): List<RingingReminder> = RingingReminder.decode(intent?.getStringExtra(EXTRA_REMINDERS))

    /** Reminders that ring at the same moment: one notification each, one screen for all. */
    fun show(context: Context, reminders: List<RingingReminder>) {
        if (reminders.isEmpty()) return
        Log.i("ReminderReceiver", "Triggering ${reminders.size} reminder(s): ${reminders.joinToString { it.taskId }}")

        // Ring the watch too; handling one on either device takes it off both.
        io.github.ronganam.dana.data.wear.WearReminderBridge.forwardAlarms(context, reminders)

        val notificationManager = context.getSystemService(Context.NOTIFICATION_SERVICE) as NotificationManager
        notificationManager.createNotificationChannel(
            NotificationChannel(CHANNEL, context.getString(R.string.channel_reminders), NotificationManager.IMPORTANCE_HIGH).apply {
                description = context.getString(R.string.channel_reminders_description)
                enableVibration(true)
                setShowBadge(true)
            }
        )
        notificationManager.createNotificationChannel(
            NotificationChannel(QUIET_CHANNEL, context.getString(R.string.channel_reminders_quiet), NotificationManager.IMPORTANCE_LOW).apply {
                description = context.getString(R.string.channel_reminders_quiet_description)
            }
        )

        // The reminder screen opens by itself and plays the alarm on its own,
        // so the notifications only stay in the shade: no heads-up over it.
        val popping = android.provider.Settings.canDrawOverlays(context)
        // One notification per task; each opens the screen, where its reminder joins whatever still rings.
        fun post(reminder: RingingReminder, quiet: Boolean) {
            val open = PendingIntent.getActivity(
                context, reminder.taskId.hashCode(), screenIntent(context, listOf(reminder)),
                PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE
            )
            val notification = NotificationCompat.Builder(context, if (quiet) QUIET_CHANNEL else CHANNEL)
                .setSmallIcon(android.R.drawable.ic_lock_idle_alarm)
                .setContentTitle(reminder.taskTitle)
                .setContentText("Task Reminder")
                .setPriority(if (quiet) NotificationCompat.PRIORITY_LOW else NotificationCompat.PRIORITY_MAX)
                .setCategory(NotificationCompat.CATEGORY_ALARM)
                .setContentIntent(open)
                .setAutoCancel(true)
                .apply { if (!quiet) setFullScreenIntent(open, true) }
                .build()
            notificationManager.notify(reminder.taskId.hashCode(), notification)
        }
        reminders.forEach { post(it, quiet = popping) }

        try {
            context.startActivity(screenIntent(context, reminders))
        } catch (e: Exception) {
            Log.e("ReminderReceiver", "Failed to start ReminderActivity directly", e)
            if (popping) reminders.forEach { post(it, quiet = false) }
        }
    }
}
