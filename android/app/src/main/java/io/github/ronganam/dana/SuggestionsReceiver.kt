package io.github.ronganam.dana

import android.app.NotificationManager
import android.app.PendingIntent
import android.content.Context
import android.content.Intent
import android.os.Build
import android.provider.Settings
import android.util.Log
import androidx.core.app.NotificationCompat
import androidx.core.content.edit
import io.github.ronganam.dana.data.wear.WearMoments
import io.github.ronganam.dana.push.NeedRef
import io.github.ronganam.dana.push.Shade

/**
 * The server's `suggestions` push event (see [io.github.ronganam.dana.push.PhoneEvents])
 * when a call that just ended, or a fresh notification, produced suggestions.
 * Posts a notification that stays until they're handled and, when the phone
 * isn't busy, opens
 * [SuggestionsPopupActivity] right away.
 *
 * Opening a screen from the background needs "Display over other apps"
 * ([canPopUp]); without it (or during a call / Do Not Disturb) only the
 * notification shows, with a full-screen intent for the lock screen.
 */
object SuggestionsReceiver {
    private const val TAG = "SuggestionsPopup"

    /** Notification (kept until handled) + the pop-up when the phone is free. [onWatch]: the watch has a card for each, so nothing opens here. */
    fun show(context: Context, ids: List<String>, heading: String?, sourceKey: String, callId: String? = null, need: NeedRef? = null, onWatch: Boolean = false) {
        val nm = Shade.channels(context)
        val screen = SuggestionsPopupActivity.intent(context, ids, heading, callId, notificationKey = sourceKey)
        val pending = PendingIntent.getActivity(
            context, sourceKey.hashCode(), screen,
            PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE
        )
        val n = ids.size
        val busy = busy(context)
        // The screen opens by itself: the notification only keeps them from
        // being forgotten, so it arrives quietly (no heads-up over the screen).
        val popping = !busy && !onWatch && canPopUp(context)
        val what = context.resources.getQuantityString(R.plurals.suggestions_to_look_at, n, n)
        val builder = Shade.mark(Shade.builder(context), need, alert = !popping && !onWatch)
            .setLocalOnly(onWatch)
            .setContentTitle(heading?.takeIf { it.isNotBlank() } ?: what)
            .setContentText(what)
            .setPriority(if (popping || onWatch) NotificationCompat.PRIORITY_LOW else NotificationCompat.PRIORITY_HIGH)
            .setCategory(NotificationCompat.CATEGORY_REMINDER)
            .setContentIntent(pending)
            .addAction(0, context.getString(R.string.suggestions_look), pending)
            .setAutoCancel(false)
        if (!busy && !popping && !onWatch) builder.setFullScreenIntent(pending, true)
        remember(context, sourceKey.hashCode(), ids)
        Shade.post(context, null, sourceKey.hashCode(), builder.build(), need)
        if (popping) {
            try {
                context.startActivity(screen)
            } catch (e: Exception) {
                Log.w(TAG, "Couldn't open the pop-up; the notification stays", e)
            }
        }
    }

    private const val PREFS = "suggestion_notifications"

    private fun remember(context: Context, notifId: Int, ids: List<String>) {
        context.getSharedPreferences(PREFS, Context.MODE_PRIVATE).edit { putStringSet(notifId.toString(), ids.toSet()) }
    }

    /**
     * Drop the review notifications whose suggestions are all handled (accepted or
     * dismissed in the Inbox, the pop-up, the web...). [pendingIds] = still pending.
     */
    fun reconcile(context: Context, pendingIds: Set<String>) {
        WearMoments.suggestions(context, pendingIds)
        val prefs = context.getSharedPreferences(PREFS, Context.MODE_PRIVATE)
        val nm = context.getSystemService(Context.NOTIFICATION_SERVICE) as NotificationManager
        prefs.edit {
            for ((k, v) in prefs.all) {
                @Suppress("UNCHECKED_CAST")
                val ids = (v as? Set<String>) ?: continue
                if (ids.none { it in pendingIds }) {
                    k.toIntOrNull()?.let { nm.cancel(it) }
                    remove(k)
                }
            }
        }
    }

    /** "Display over other apps": lets Dana open a screen from the background, also on a locked phone. */
    fun canPopUp(context: Context): Boolean = Settings.canDrawOverlays(context)

    /**
     * Android 14+: "Full screen notifications", which opens the screen on a locked phone where [canPopUp] is off.
     * The system's installer turns it off with every update of an app that is not from a store (docs/permissions.md).
     */
    fun canUseFullScreen(context: Context): Boolean =
        if (Build.VERSION.SDK_INT >= 34) (context.getSystemService(Context.NOTIFICATION_SERVICE) as NotificationManager).canUseFullScreenIntent()
        else true

    /** On a call, or not to be disturbed: no screen opens by itself. */
    internal fun busy(context: Context): Boolean = inCall(context) || dnd(Shade.manager(context))

    /** On a phone or VoIP call (audio mode needs no permission, unlike the call state). */
    private fun inCall(context: Context): Boolean {
        val mode = (context.getSystemService(Context.AUDIO_SERVICE) as android.media.AudioManager).mode
        return mode == android.media.AudioManager.MODE_IN_CALL || mode == android.media.AudioManager.MODE_IN_COMMUNICATION
    }

    private fun dnd(nm: NotificationManager) = nm.currentInterruptionFilter.let {
        it != NotificationManager.INTERRUPTION_FILTER_ALL && it != NotificationManager.INTERRUPTION_FILTER_UNKNOWN
    }
}
