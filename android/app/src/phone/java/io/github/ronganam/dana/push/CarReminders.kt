package io.github.ronganam.dana.push

import android.app.PendingIntent
import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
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
import io.github.ronganam.dana.car.CarLanguage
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
    suspend fun show(context: Context, reminders: List<RingingReminder>, at: Long): Boolean {
        if (reminders.isEmpty() || !CarPresence.projecting(context)) return false
        if (!NotificationManagerCompat.from(context).areNotificationsEnabled()) return false
        WearReminderBridge.forwardAlarms(context, reminders)
        reminders.forEach { r -> NeedRef(ReminderReceiver.needOf(r), at).let { Shade.post(context, null, r.taskId.hashCode(), build(context, r, it), it) } }
        scope.launch { say(context, reminders) }
        return true
    }

    /** Done, or again when the user parks; how it went, in one line. What the server refused stays where it was. */
    suspend fun act(context: Context, taskId: String, action: String): String {
        val app = context.applicationContext
        val words = CarLanguage.text(app)
        val result = if (action == DONE) TaskActionQueue.complete(app, taskId) else TaskActionQueue.snooze(app, taskId, TaskSnooze("car", action = "leave"))
        if (result == SubmitResult.REJECTED) return words(R.string.car_reminder_refused)
        ReminderReceiver.clear(app, taskId)
        WearReminderBridge.dismissOnWatch(app, taskId)
        CarData.gone(taskId)
        return words(if (result == SubmitResult.QUEUED) R.string.car_queued else if (action == DONE) R.string.car_done else R.string.car_parked_set)
    }

    private fun build(context: Context, r: RingingReminder, ref: NeedRef): android.app.Notification {
        val title = r.taskTitle
        val words = CarLanguage.text(context)
        val text = r.text?.trim()?.takeIf { it.isNotEmpty() } ?: words(R.string.car_reminder)
        // On the silent channel: Dana says it, and the car's card alerts by its own importance.
        return Shade.mark(Shade.builder(context, Shade.KNOW), ref, alert = true)
            .setContentTitle(title)
            .setContentText(text)
            .setCategory(NotificationCompat.CATEGORY_REMINDER)
            .setAutoCancel(true)
            .setContentIntent(PendingIntent.getActivity(context, r.taskId.hashCode(),
                Intent(context, MainActivity::class.java).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK), PendingIntent.FLAG_IMMUTABLE))
            .addAction(0, words(R.string.car_done), intent(context, DONE, r.taskId))
            .addAction(0, words(R.string.car_when_parked), intent(context, PARK, r.taskId))
            .extend(CarAppExtender.Builder()
                .setContentTitle(title)
                .setContentText(text)
                .setImportance(NotificationManagerCompat.IMPORTANCE_HIGH)
                .setContentIntent(CarLinks.driveIntent(context))
                .addAction(R.drawable.ic_car_check, words(R.string.car_done), intent(context, DONE, r.taskId))
                .addAction(R.drawable.ic_car_park, words(R.string.car_when_parked), intent(context, PARK, r.taskId))
                .build())
            .build()
    }

    private fun intent(context: Context, action: String, taskId: String): PendingIntent = PendingIntent.getBroadcast(
        context, 0, Intent(context, CarReminderReceiver::class.java).setAction(action).setData("dana-task://$taskId".toUri()),
        PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE,
    )

    /** Say them once over lowered music; not over a talk with Dana or a phone call (the card is there). */
    private suspend fun say(context: Context, reminders: List<RingingReminder>) {
        CarSpeaker.once(context, CarLanguage.text(context)(R.string.car_reminder) + ":\n" + reminders.take(3).joinToString("\n") { it.taskTitle.trimEnd('.') + "." })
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
