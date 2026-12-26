package io.github.ronganam.dana

import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.content.Context
import android.content.Intent
import android.util.Log
import androidx.core.app.NotificationCompat
import io.github.ronganam.dana.push.NeedRef
import io.github.ronganam.dana.push.Shade

/**
 * Task reminders from the server (`reminder` push event, see
 * [io.github.ronganam.dana.push.PhoneEvents]): rings the watch, posts one alarm
 * notification per task and opens the one [ReminderActivity] full screen with
 * all of them.
 */
object ReminderReceiver {

    private const val CHANNEL = "reminders_channel"

    /** The intent extra with the reminders that arrived together ([RingingReminder.encode]). */
    const val EXTRA_REMINDERS = "reminders"

    /** The server says the task was handled elsewhere: drop its notification and take it off the screen. */
    fun clear(context: Context, taskId: String) {
        (context.getSystemService(Context.NOTIFICATION_SERVICE) as NotificationManager).cancel(taskId.hashCode())
        Shade.drop(context, "$TASK$taskId")
        RingingReminders.remove(taskId)
    }

    /** The need [key] was handled in the shade: when it is a reminder that rings, it leaves the screen too. */
    fun handled(key: String) {
        if (key.startsWith(TASK)) RingingReminders.remove(key.removePrefix(TASK))
    }

    private const val TASK = "task:"

    /** What [reminder] is in the list of what needs the user. */
    fun needOf(reminder: RingingReminder): String = reminder.need ?: "$TASK${reminder.taskId}"

    /** A reminder the shade misses: only its notification, without a sound and without the screen. */
    fun postQuietly(context: Context, reminder: RingingReminder, ref: NeedRef) {
        channel(context)
        post(context, reminder, ref, quiet = true, fullScreen = false)
    }

    private fun channel(context: Context) {
        val nm = context.getSystemService(Context.NOTIFICATION_SERVICE) as NotificationManager
        nm.createNotificationChannel(
            NotificationChannel(CHANNEL, context.getString(R.string.channel_reminders), NotificationManager.IMPORTANCE_HIGH).apply {
                description = context.getString(R.string.channel_reminders_description)
                enableVibration(true)
                setShowBadge(true)
            }
        )
    }

    /** One notification per task; a tap opens the screen, where its reminder joins whatever still rings. */
    private fun post(context: Context, reminder: RingingReminder, ref: NeedRef, quiet: Boolean, fullScreen: Boolean) {
        val id = reminder.taskId.hashCode()
        val open = PendingIntent.getActivity(context, id, screenIntent(context, listOf(reminder)),
            PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE)
        val words = reminder.text?.takeIf { it.isNotBlank() }
        // One that only waits is with the others that need the user, not at the bottom with the silent ones.
        val b = Shade.mark(Shade.builder(context, if (quiet) Shade.NEEDS else CHANNEL), ref, alert = !quiet)
            .setContentTitle(reminder.taskTitle)
            .setContentText(words ?: context.getString(R.string.reminder))
            .setPriority(if (quiet) NotificationCompat.PRIORITY_LOW else NotificationCompat.PRIORITY_MAX)
            .setCategory(if (quiet) NotificationCompat.CATEGORY_REMINDER else NotificationCompat.CATEGORY_ALARM)
            .setContentIntent(open)
            .setAutoCancel(true)
        if (words != null) b.setStyle(NotificationCompat.BigTextStyle().bigText(words))
        if (reminder.triggerType != "watch") Shade.buttons(context, b, ref.key, Shade.usualActs(context, ref))
        if (fullScreen) b.setFullScreenIntent(open, true)
        Shade.post(context, null, id, b.build(), ref)
    }

    /** The intent that opens the reminder screen with [reminders] joining what rings. */
    fun screenIntent(context: Context, reminders: List<RingingReminder>): Intent =
        Intent(context, ReminderActivity::class.java).apply {
            putExtra(EXTRA_REMINDERS, RingingReminder.encode(reminders))
            flags = Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_SINGLE_TOP
        }

    /** The reminders an intent of [screenIntent] carries. */
    fun reminders(intent: Intent?): List<RingingReminder> = RingingReminder.decode(intent?.getStringExtra(EXTRA_REMINDERS))

    /** Reminders that ring at the same moment: one notification each, one screen for all. [at]: when the server said so. */
    fun show(context: Context, reminders: List<RingingReminder>, at: Long = System.currentTimeMillis()) {
        if (reminders.isEmpty()) return
        Log.i("ReminderReceiver", "Triggering ${reminders.size} reminder(s): ${reminders.joinToString { it.taskId }}")

        // Ring the watch too; handling one on either device takes it off both.
        io.github.ronganam.dana.data.wear.WearReminderBridge.forwardAlarms(context, reminders)

        channel(context)
        // The reminder screen opens by itself and plays the alarm on its own,
        // so the notifications only stay in the shade: no heads-up over it.
        val popping = android.provider.Settings.canDrawOverlays(context)
        fun post(reminder: RingingReminder, quiet: Boolean) =
            post(context, reminder, NeedRef(needOf(reminder), at), quiet, fullScreen = !quiet)
        reminders.forEach { post(it, quiet = popping) }

        try {
            context.startActivity(screenIntent(context, reminders))
        } catch (e: Exception) {
            Log.e("ReminderReceiver", "Failed to start ReminderActivity directly", e)
            if (popping) reminders.forEach { post(it, quiet = false) }
        }
    }
}
