package io.github.ronganam.dana

import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent

/**
 * After a reboot or an app update: brings the notifications back (`Shade.sync`) and registers the geofences and the activity
 * transitions again (Android dropped them; `PhoneSignals.onBoot`). The
 * call-recordings scan is WorkManager's and comes back by itself.
 */
class BootReceiver : BroadcastReceiver() {
    override fun onReceive(context: Context, intent: Intent) {
        when (intent.action) {
            Intent.ACTION_BOOT_COMPLETED,
            Intent.ACTION_MY_PACKAGE_REPLACED -> Unit
            else -> return
        }
        io.github.ronganam.dana.push.Shade.restarted(context, updated = intent.action == Intent.ACTION_MY_PACKAGE_REPLACED)
        io.github.ronganam.dana.data.notifications.NotificationSyncWorker.syncNow(context)
        io.github.ronganam.dana.data.signals.PhoneSignals.onBoot(context)
    }
}
