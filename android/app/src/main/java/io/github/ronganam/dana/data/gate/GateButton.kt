package io.github.ronganam.dana.data.gate

import android.content.Context
import android.util.Log
import com.google.android.gms.wearable.Wearable
import io.github.ronganam.dana.data.network.HomeException
import io.github.ronganam.dana.data.network.ServerConfig
import io.github.ronganam.dana.protocol.WatchGate
import io.github.ronganam.dana.protocol.WearPaths
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.Job
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch

/**
 * The gate button on the watch, from this side: it goes out to every connected watch, a press opens the gate through
 * the server (`POST /api/ha/pinned/toggle`, always to open), and while it shows the gate itself is read every few
 * seconds, so one opened any other way, or closed again, changes what the watch says.
 */
object GateButton {
    private const val TAG = "GateButton"
    private const val PREFIX = "gate:"
    private const val POLL_MS = 3_000L
    /** After a press Home Assistant may still say "closed" for a moment. */
    private const val SETTLE_MS = 5_000L
    /** A press on a button older than this opens nothing. */
    private const val PRESS_MS = 10 * 60_000L

    private val scope = CoroutineScope(SupervisorJob() + Dispatchers.IO)
    private var showing: WatchGate? = null
    private var poll: Job? = null
    private var pressing = false
    private var openedAt = 0L

    /** Called when the gate opened, however it was. */
    @Volatile var onOpened: () -> Unit = {}

    @Synchronized
    fun show(context: Context) {
        val app = context.applicationContext
        val gate = GateSettings.gate(app) ?: return
        val now = System.currentTimeMillis()
        openedAt = 0
        tell(app, WatchGate(PREFIX + now, gate.name, until = now + GateRide.SHOWN_MS))
        poll?.cancel()
        poll = scope.launch {
            while (true) {
                delay(POLL_MS)
                read(app, gate)
            }
        }
    }

    @Synchronized
    fun over(context: Context) {
        poll?.cancel()
        poll = null
        val s = showing ?: return
        showing = null
        send(context.applicationContext, WearPaths.GATE_DONE, WatchGate(s.id))
    }

    /** The button of [id] was pressed on the watch. */
    fun pressed(context: Context, id: String) {
        val app = context.applicationContext
        val gate = GateSettings.gate(app) ?: return
        val now = System.currentTimeMillis()
        val made = id.removePrefix(PREFIX).toLongOrNull() ?: return
        if (!GateSettings.on(app) || now - made !in 0..PRESS_MS) return
        synchronized(this) {
            if (pressing) return
            pressing = true
            // A press can outlive the process that showed the button: it still counts.
            tell(app, (showing ?: WatchGate(id, gate.name, until = made + GateRide.SHOWN_MS)).copy(state = WatchGate.OPENING, text = ""))
        }
        scope.launch {
            val failed = try {
                ServerConfig.load(app).api().home.toggle(gate.entityId, on = true)
                null
            } catch (e: HomeException) {
                e.message.orEmpty()
            } catch (e: Exception) {
                Log.w(TAG, "Couldn't open the gate", e)
                "Your phone couldn't reach Dana."
            }
            synchronized(this@GateButton) {
                pressing = false
                val s = showing?.takeIf { it.id == id } ?: return@launch
                if (failed != null) tell(app, s.copy(state = WatchGate.FAILED, text = failed)) else opened(app, s)
            }
        }
    }

    private suspend fun read(app: Context, gate: GateChoice) {
        val state = try {
            ServerConfig.load(app).api().home.state(gate.entityId)?.state
        } catch (e: CancellationException) {
            throw e
        } catch (e: Exception) {
            return
        }
        synchronized(this) {
            val s = showing ?: return
            if (pressing) return
            when (state) {
                "open", "opening" -> if (s.state != WatchGate.OPEN) opened(app, s)
                "closed" -> if (s.state == WatchGate.OPEN && System.currentTimeMillis() - openedAt > SETTLE_MS) tell(app, s.copy(state = WatchGate.ASK))
            }
        }
    }

    private fun opened(app: Context, s: WatchGate) {
        openedAt = System.currentTimeMillis()
        tell(app, s.copy(state = WatchGate.OPEN, text = ""))
        onOpened()
    }

    private fun tell(app: Context, gate: WatchGate) {
        val g = gate.copy(at = maxOf(System.currentTimeMillis(), (showing?.at ?: 0) + 1))
        showing = g
        send(app, WearPaths.GATE, g)
    }

    private fun send(app: Context, path: String, gate: WatchGate) {
        val bytes = gate.encode().toByteArray()
        Wearable.getNodeClient(app).connectedNodes.addOnSuccessListener { nodes ->
            if (nodes.isEmpty()) Log.i(TAG, "No watch for $path")
            nodes.forEach { node ->
                Wearable.getMessageClient(app).sendMessage(node.id, path, bytes)
                    .addOnFailureListener { Log.w(TAG, "Couldn't send $path", it) }
            }
        }.addOnFailureListener { Log.d(TAG, "Couldn't list watches: ${it.message}") }
    }
}
