package io.github.ronganam.dana

import android.app.NotificationManager
import android.content.Context
import android.content.Intent
import android.media.Ringtone
import android.media.RingtoneManager
import android.os.Build
import android.os.Bundle
import android.os.VibrationEffect
import android.os.Vibrator
import android.util.Log
import android.view.WindowManager
import android.widget.Toast
import androidx.activity.ComponentActivity
import androidx.activity.compose.setContent
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.lifecycle.lifecycleScope
import io.github.ronganam.dana.data.wear.WearReminderBridge
import io.github.ronganam.dana.ui.theme.DanaTheme
import io.github.ronganam.dana.ui.theme.ThemeSettings
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.launch

/**
 * The reminder screen: one instance, over the lock screen, showing every
 * reminder that rings now ([RingingReminders]). Reminders reach it in its
 * intent ([ReminderReceiver.screenIntent]) and join the set, also while it is
 * up ([onNewIntent]). It plays one alarm for the set: an arrival while it
 * rings changes nothing, an arrival after the user silenced it is a short
 * buzz. It closes when the last reminder is handled.
 */
class ReminderActivity : ComponentActivity() {

    private var ringtone: Ringtone? = null
    private var vibrator: Vibrator? = null
    private var ringing = false
    private val set = RingingReminders
    private val lit = StayLit(this)

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)

        // Over the lock screen, and it stays locked: asking to unlock here
        // (requestDismissKeyguard) puts the password on top of the reminder.
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O_MR1) {
            setShowWhenLocked(true)
            setTurnScreenOn(true)
        } else {
            @Suppress("DEPRECATION")
            window.addFlags(
                WindowManager.LayoutParams.FLAG_SHOW_WHEN_LOCKED or
                WindowManager.LayoutParams.FLAG_TURN_SCREEN_ON
            )
        }

        lit.start()

        // A set that is not silenced rings (also after the activity was recreated).
        val ring = set.open(ReminderReceiver.reminders(intent), again = savedInstanceState != null)
        if (!set.silenced) startAlerts() else if (ring == Ring.BUZZ) buzz()

        // The last reminder was handled (here, on the watch or on the server): close.
        lifecycleScope.launch {
            set.reminders.collect { if (it.isEmpty() && !isFinishing) finish() }
        }

        ThemeSettings.load(applicationContext)
        setContent {
            DanaTheme {
                val reminders by set.reminders.collectAsState()
                RingingRemindersScreen(
                    reminders = reminders,
                    onComplete = ::complete,
                    onSnooze = ::snooze,
                    onDismiss = ::dismiss,
                    onQuiet = ::quiet,
                    onInteractionStateChanged = { interacting ->
                        if (interacting) pauseMainVibration() else resumeMainVibration()
                    }
                )
            }
        }
    }

    override fun onNewIntent(intent: Intent) {
        super.onNewIntent(intent)
        setIntent(intent)
        lit.start()
        when (set.join(ReminderReceiver.reminders(intent))) {
            Ring.START -> startAlerts()
            Ring.BUZZ -> buzz()
            Ring.NONE -> Unit
        }
    }

    /** Done: tell the server (queued when it is out of reach) and take the reminder off both devices. */
    private fun complete(taskId: String) {
        quiet()
        handled(taskId)
        val app = applicationContext
        actions.launch { Toast.makeText(app, ReminderActions.complete(app, taskId), Toast.LENGTH_LONG).show() }
        set.remove(taskId)
    }

    /** Snooze each of [taskIds] with [leaf]; one toast says how it went. */
    private fun snooze(taskIds: List<String>, leaf: MenuNode.Leaf) {
        quiet()
        val app = applicationContext
        Toast.makeText(app, getString(R.string.toast_snoozing, snoozeSentence(leaf)), Toast.LENGTH_SHORT).show()
        taskIds.forEach(::handled)
        actions.launch {
            taskIds.map { ReminderActions.snooze(app, it, leaf) }.distinct()
                .forEach { Toast.makeText(app, it, Toast.LENGTH_LONG).show() }
        }
        taskIds.forEach { set.remove(it) }
    }

    /**
     * Dismiss closes the screen. One reminder: its notification goes too. A
     * list ([keep]): they stay in the shade and on Now; the watch stops ringing
     * either way.
     */
    private fun dismiss(keep: Boolean) {
        stopAlerts()
        set.reminders.value.forEach {
            if (keep) WearReminderBridge.dismissOnWatch(this, it.taskId) else handled(it.taskId)
        }
        finish()
    }

    /** The user is handling the set: the alarm stops, and later arrivals only buzz. */
    private fun quiet() {
        stopAlerts()
        set.silence()
    }

    private fun startAlerts() {
        if (ringing) return
        ringing = true
        try {
            val alarmUri = RingtoneManager.getDefaultUri(RingtoneManager.TYPE_ALARM)
                ?: RingtoneManager.getDefaultUri(RingtoneManager.TYPE_RINGTONE)
            ringtone = RingtoneManager.getRingtone(applicationContext, alarmUri)
            ringtone?.play()

            vibrator = getSystemService(Vibrator::class.java)
            vibrator?.vibrate(VibrationEffect.createWaveform(ALARM_PATTERN, 0))
        } catch (e: Exception) {
            Log.e("ReminderActivity", "Failed to start ringtone or vibrator", e)
        }
    }

    private fun stopAlerts() {
        ringing = false
        try {
            ringtone?.stop()
            vibrator?.cancel()
        } catch (e: Exception) {
            Log.e("ReminderActivity", "Failed to stop ringtone or vibrator", e)
        }
    }

    /** A reminder joined a silenced set: one short buzz. */
    private fun buzz() {
        try {
            getSystemService(Vibrator::class.java)?.vibrate(VibrationEffect.createOneShot(350, VibrationEffect.DEFAULT_AMPLITUDE))
        } catch (e: Exception) {
            Log.e("ReminderActivity", "Failed to buzz", e)
        }
    }

    private fun pauseMainVibration() {
        try {
            vibrator?.cancel()
        } catch (e: Exception) {
            Log.e("ReminderActivity", "Failed to pause vibrator", e)
        }
    }

    private fun resumeMainVibration() {
        if (!ringing) return
        try {
            vibrator?.vibrate(VibrationEffect.createWaveform(ALARM_PATTERN, 0))
        } catch (e: Exception) {
            Log.e("ReminderActivity", "Failed to resume vibrator", e)
        }
    }

    /** Handled here: clear the notification and stop the watch's alarm for this reminder. */
    private fun handled(taskId: String) {
        WearReminderBridge.dismissOnWatch(this, taskId)
        (getSystemService(Context.NOTIFICATION_SERVICE) as NotificationManager).cancel(taskId.hashCode())
    }

    /** Closing (Dismiss, Back, the last one handled) ends the set: the next reminder starts a new one. */
    override fun finish() {
        stopAlerts()
        set.clear()
        super.finish()
    }

    override fun onDestroy() {
        stopAlerts()
        super.onDestroy()
    }

    private companion object {
        val ALARM_PATTERN = longArrayOf(0, 1000, 500, 1000)

        /** Complete / snooze requests outlive the screen (it closes at once). */
        val actions = CoroutineScope(SupervisorJob() + Dispatchers.Main.immediate)
    }
}
