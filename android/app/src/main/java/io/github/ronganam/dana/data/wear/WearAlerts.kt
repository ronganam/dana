package io.github.ronganam.dana.data.wear

import android.content.Context
import android.os.Handler
import android.os.Looper
import android.util.Log
import com.google.android.gms.wearable.CapabilityClient
import com.google.android.gms.wearable.Wearable
import io.github.ronganam.dana.BuildConfig
import io.github.ronganam.dana.protocol.WatchAlert
import io.github.ronganam.dana.protocol.WearPaths
import java.util.concurrent.atomic.AtomicBoolean

/** An alert that must not be missed ([io.github.ronganam.dana.push.LiveAlert]) on the watch too: it buzzes and shows it by itself. */
object WearAlerts {
    private const val TAG = "WearAlerts"
    /** A watch that hasn't taken the alert by then gets the bridged notification. */
    private const val TOLD_MS = 2_000L

    /**
     * Start [alert] on every connected watch. [told], once, on the main thread: whether one took it whose app
     * rings for it (an older watch app doesn't know the message).
     */
    fun ring(context: Context, alert: WatchAlert, told: (Boolean) -> Unit) {
        if (BuildConfig.KIOSK || BuildConfig.TV) return told(false)
        val app = context.applicationContext
        val main = Handler(Looper.getMainLooper())
        val answered = AtomicBoolean()
        fun answer(rings: Boolean) {
            if (answered.compareAndSet(false, true)) main.post { told(rings) }
        }
        main.postDelayed({ answer(false) }, TOLD_MS)
        val able = Wearable.getCapabilityClient(app).getCapability(WatchAlert.CAPABILITY, CapabilityClient.FILTER_REACHABLE)
        send(app, WearPaths.ALERT, alert, nobody = { answer(false) }) { node ->
            able.addOnSuccessListener { info -> answer(info.nodes.any { it.id == node }) }
                .addOnFailureListener { answer(false) }
        }
    }

    /** The alert of [id] was answered on the phone, or is over. */
    fun over(context: Context, id: String) {
        if (BuildConfig.KIOSK || BuildConfig.TV) return
        send(context.applicationContext, WearPaths.ALERT_DONE, WatchAlert(id))
    }

    private fun send(app: Context, path: String, alert: WatchAlert, nobody: () -> Unit = {}, took: (node: String) -> Unit = {}) {
        val bytes = alert.encode().toByteArray()
        Wearable.getNodeClient(app).connectedNodes
            .addOnSuccessListener { nodes ->
                if (nodes.isEmpty()) nobody()
                nodes.forEach { node ->
                    Wearable.getMessageClient(app).sendMessage(node.id, path, bytes)
                        .addOnSuccessListener { took(node.id) }
                        .addOnFailureListener { e -> Log.w(TAG, "Couldn't send $path to ${node.displayName}", e) }
                }
            }
            .addOnFailureListener { e -> Log.d(TAG, "Couldn't list watches for $path: ${e.message}"); nobody() }
    }
}
