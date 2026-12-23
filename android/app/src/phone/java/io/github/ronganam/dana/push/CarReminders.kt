package io.github.ronganam.dana.push

import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.media.AudioFocusRequest
import android.media.AudioManager
import android.os.Handler
import android.os.Looper
import android.util.Log
import androidx.car.app.notification.CarAppExtender
import androidx.core.app.NotificationCompat
import androidx.core.app.NotificationManagerCompat
import androidx.core.net.toUri
import io.github.ronganam.dana.MainActivity
import io.github.ronganam.dana.R
import io.github.ronganam.dana.ReminderReceiver
import io.github.ronganam.dana.RingingReminder
import io.github.ronganam.dana.car.CarData
import io.github.ronganam.dana.car.CarLinks
import io.github.ronganam.dana.car.CarPresence
import io.github.ronganam.dana.car.CarSpeaker
import io.github.ronganam.dana.data.network.TaskSnooze
import io.github.ronganam.dana.data.sync.SubmitResult
import io.github.ronganam.dana.data.sync.TaskActionQueue
import io.github.ronganam.dana.data.wear.WearReminderBridge
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.launch
import kotlinx.coroutines.withTimeout

/**
 * A reminder that rings while Android Auto shows on the car's screen: said once and shown there, with
 * Done and When I park, instead of the alarm and the full screen on a phone nobody may touch. It stays
 * in the phone's notifications, and the watch rings as always.
 */
object CarReminders {
    private const val TAG = "CarReminders"
    const val DONE = "io.github.ronganam.dana.car.DONE"
    const val PARK = "io.github.ronganam.dana.car.PARK"
    /** Longer than the screen a tap was on. */
    val scope = CoroutineScope(SupervisorJob() + Dispatchers.Main)

    /** Take [reminders] if the user is in the car; false: ring them the usual way. */
    suspend fun show(context: Context, reminders: List<RingingReminder>): Boolean {
        if (reminders.isEmpty() || !CarPresence.projecting(context)) return false
        val nm = context.getSystemService(NotificationManager::class.java)
        if (!NotificationManagerCompat.from(context).areNotificationsEnabled()) return false
        nm.createNotificationChannel(NotificationChannel(ReminderReceiver.QUIET_CHANNEL, context.getString(R.string.channel_reminders_quiet), NotificationManager.IMPORTANCE_LOW).apply {
            description = context.getString(R.string.channel_reminders_quiet_description)
        })
        WearReminderBridge.forwardAlarms(context, reminders)
        reminders.forEach { r -> nm.notify(r.taskId.hashCode(), build(context, r)) }
        scope.launch { say(context, reminders) }
        return true
    }

    /** Done, or again when the user parks; how it went, in one line. What the server refused stays where it was. */
    suspend fun act(context: Context, taskId: String, action: String): String {
        val app = context.applicationContext
        val result = if (action == DONE) TaskActionQueue.complete(app, taskId) else TaskActionQueue.snooze(app, taskId, TaskSnooze("car", action = "leave"))
        if (result == SubmitResult.REJECTED) return app.getString(R.string.car_reminder_refused)
        ReminderReceiver.clear(app, taskId)
        WearReminderBridge.dismissOnWatch(app, taskId)
        CarData.gone(taskId)
        return app.getString(if (result == SubmitResult.QUEUED) R.string.car_queued else if (action == DONE) R.string.car_done else R.string.car_parked_set)
    }

    private fun build(context: Context, r: RingingReminder): android.app.Notification {
        val title = r.taskTitle
        val text = r.text?.trim()?.takeIf { it.isNotEmpty() } ?: context.getString(R.string.car_reminder)
        return NotificationCompat.Builder(context, ReminderReceiver.QUIET_CHANNEL)
            .setSmallIcon(R.drawable.ic_launcher_monochrome)
            .setContentTitle(title)
            .setContentText(text)
            .setCategory(NotificationCompat.CATEGORY_REMINDER)
            .setAutoCancel(true)
            .setContentIntent(PendingIntent.getActivity(context, r.taskId.hashCode(),
                Intent(context, MainActivity::class.java).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK), PendingIntent.FLAG_IMMUTABLE))
            .addAction(0, context.getString(R.string.car_done), intent(context, DONE, r.taskId))
            .addAction(0, context.getString(R.string.car_when_parked), intent(context, PARK, r.taskId))
            .extend(CarAppExtender.Builder()
                .setContentTitle(title)
                .setContentText(text)
                .setImportance(NotificationManagerCompat.IMPORTANCE_HIGH)
                .setContentIntent(CarLinks.driveIntent(context))
                .addAction(R.drawable.ic_car_check, context.getString(R.string.car_done), intent(context, DONE, r.taskId))
                .addAction(R.drawable.ic_car_park, context.getString(R.string.car_when_parked), intent(context, PARK, r.taskId))
                .build())
            .build()
    }

    private fun intent(context: Context, action: String, taskId: String): PendingIntent = PendingIntent.getBroadcast(
        context, 0, Intent(context, CarReminderReceiver::class.java).setAction(action).setData("dana-task://$taskId".toUri()),
        PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE,
    )

    /** Say them once over lowered music; not over a talk with Dana or a phone call (the card is there). */
    private suspend fun say(context: Context, reminders: List<RingingReminder>) {
        if (CarPresence.talking) return
        val audio = context.getSystemService(AudioManager::class.java)
        val speaker = CarSpeaker(context)
        // The user starts talking to Dana, or a call comes in: the card is enough.
        val focus = AudioFocusRequest.Builder(AudioManager.AUDIOFOCUS_GAIN_TRANSIENT_MAY_DUCK).setAudioAttributes(CarSpeaker.ATTRIBUTES)
            .setOnAudioFocusChangeListener({ change -> if (change < 0) speaker.stop() }, Handler(Looper.getMainLooper())).build()
        if (audio.requestAudioFocus(focus) != AudioManager.AUDIOFOCUS_REQUEST_GRANTED) { speaker.shutdown(); return }
        try {
            speaker.say(context.getString(R.string.car_reminder) + ":\n" + reminders.take(3).joinToString("\n") { it.taskTitle.trimEnd('.') + "." })
            speaker.drain()
        } finally {
            speaker.shutdown()
            audio.abandonAudioFocusRequest(focus)
        }
    }

    internal fun handle(context: Context, intent: Intent, done: () -> Unit) {
        val taskId = intent.data?.host.orEmpty()
        val action = intent.action.orEmpty()
        CoroutineScope(SupervisorJob() + Dispatchers.IO).launch {
            try {
                if (taskId.isNotEmpty() && (action == DONE || action == PARK)) withTimeout(9_000) { act(context, taskId, action) }
            } catch (e: Exception) {
                Log.w(TAG, "Reminder action failed", e)
            } finally {
                done()
            }
        }
    }
}

/** Done / When I park on a reminder's card in the car. */
class CarReminderReceiver : BroadcastReceiver() {
    override fun onReceive(context: Context, intent: Intent) {
        val pending = goAsync()
        CarReminders.handle(context.applicationContext, intent) { pending.finish() }
    }
}
