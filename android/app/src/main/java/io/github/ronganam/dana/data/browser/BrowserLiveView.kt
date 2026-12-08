package io.github.ronganam.dana.data.browser

import android.graphics.Bitmap
import android.graphics.BitmapFactory
import android.util.Log
import io.github.ronganam.dana.data.network.HttpClients
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.Job
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.launch
import kotlinx.serialization.json.JsonObject
import okhttp3.Request
import okhttp3.Response
import okhttp3.WebSocket
import okhttp3.WebSocketListener
import okio.ByteString
import java.util.concurrent.atomic.AtomicBoolean
import java.util.concurrent.atomic.AtomicReference

/**
 * One session's live view (server docs/browser.md → Live view WebSocket,
 * through Dana's `/api/browser/sessions/{id}/view`) on the shared OkHttp pool.
 * Binary messages are JPEG frames, decoded off the main thread; only the
 * newest is kept (frames that come while one decodes are dropped but the
 * last). Text messages go to [onMessage]. A dropped connection comes back
 * with backoff (1 s doubling to 15 s) until [stop] or a `closed` message.
 */
class BrowserLiveView(
    val sessionId: String,
    private val scope: CoroutineScope,
    private val request: () -> Request?,
    private val onMessage: (BrowserViewMessage) -> Unit
) {
    enum class Status { CONNECTING, LIVE, RETRYING, ENDED }

    private val _frame = MutableStateFlow<Bitmap?>(null)
    /** The newest frame. */
    val frame: StateFlow<Bitmap?> = _frame.asStateFlow()

    private val _status = MutableStateFlow(Status.CONNECTING)
    val status: StateFlow<Status> = _status.asStateFlow()

    private var socket: WebSocket? = null
    @Volatile private var generation = 0
    @Volatile private var stopped = false
    private var attempt = 0
    private var retry: Job? = null

    private val decoding = AtomicBoolean(false)
    private val pending = AtomicReference<ByteString?>(null)

    fun start() {
        stopped = false
        connect()
    }

    /** Close it for good. */
    fun stop() {
        stopped = true
        retry?.cancel()
        generation++
        socket?.close(1000, null)
        socket = null
    }

    /** Send one input message; false while not connected. */
    fun send(message: JsonObject): Boolean =
        _status.value == Status.LIVE && socket?.send(message.toString()) == true

    private fun connect() {
        if (stopped) return
        val req = request() ?: return
        val gen = ++generation
        _status.value = if (attempt == 0) Status.CONNECTING else Status.RETRYING
        socket = HttpClients.liveView.newWebSocket(req, Listener(gen))
    }

    private fun retryLater() {
        if (stopped || _status.value == Status.ENDED) return
        _status.value = Status.RETRYING
        val wait = (1000L shl attempt.coerceAtMost(4)).coerceAtMost(15_000L)
        attempt++
        retry?.cancel()
        retry = scope.launch {
            delay(wait)
            connect()
        }
    }

    private fun offer(bytes: ByteString) {
        pending.set(bytes)
        if (!decoding.compareAndSet(false, true)) return
        scope.launch(Dispatchers.Default) {
            do {
                while (true) {
                    val b = pending.getAndSet(null) ?: break
                    val array = b.toByteArray()
                    BitmapFactory.decodeByteArray(array, 0, array.size)?.let { _frame.value = it }
                }
                decoding.set(false)
            } while (pending.get() != null && decoding.compareAndSet(false, true))
        }
    }

    private inner class Listener(private val gen: Int) : WebSocketListener() {
        private val current get() = gen == generation && !stopped

        override fun onOpen(webSocket: WebSocket, response: Response) {
            if (!current) return
            attempt = 0
            _status.value = Status.LIVE
        }

        override fun onMessage(webSocket: WebSocket, text: String) {
            if (!current) return
            val m = BrowserApi.viewMessage(text) ?: return
            if (m is BrowserViewMessage.Closed) {
                _status.value = Status.ENDED
                webSocket.close(1000, null)
            }
            scope.launch { onMessage(m) }
        }

        override fun onMessage(webSocket: WebSocket, bytes: ByteString) {
            if (current) offer(bytes)
        }

        override fun onClosing(webSocket: WebSocket, code: Int, reason: String) {
            webSocket.close(1000, null)
        }

        override fun onClosed(webSocket: WebSocket, code: Int, reason: String) {
            if (current) retryLater()
        }

        override fun onFailure(webSocket: WebSocket, t: Throwable, response: Response?) {
            if (!current) return
            Log.w(TAG, "Live view of $sessionId dropped: ${response?.code ?: t.javaClass.simpleName}")
            // The session is gone or not the user's: no point trying again.
            if (response?.code == 404 || response?.code == 403) {
                _status.value = Status.ENDED
                scope.launch { onMessage(BrowserViewMessage.Closed(if (response.code == 404) "The session is closed" else "Not allowed")) }
                return
            }
            retryLater()
        }
    }

    private companion object {
        const val TAG = "BrowserLiveView"
    }
}
