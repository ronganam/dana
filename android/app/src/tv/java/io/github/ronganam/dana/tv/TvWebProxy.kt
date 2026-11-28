package io.github.ronganam.dana.tv

import android.util.Log
import androidx.webkit.ProxyConfig
import androidx.webkit.ProxyController
import androidx.webkit.WebViewFeature
import java.io.InputStream
import java.io.OutputStream
import java.net.InetAddress
import java.net.InetSocketAddress
import java.net.ServerSocket
import java.net.Socket
import java.net.URI
import java.util.concurrent.Executor
import java.util.concurrent.Executors
import java.util.concurrent.ThreadFactory

/**
 * Gives the dashboard's WebView the same host lookup as the rest of the app ([LanDns]).
 *
 * The WebView resolves names through the system, and a router with DNS rebind
 * protection answers nothing for a server on the LAN, so the page never loads.
 * A WebView can't take a resolver, but it can take a proxy: this is a tiny one on
 * 127.0.0.1 that resolves with [LanDns] and then only relays bytes. HTTPS (and
 * WebSockets) go through `CONNECT`, so TLS stays end to end with the real
 * hostname and certificate checks are unchanged; plain `http://` is forwarded
 * one request per connection.
 */
object TvWebProxy {
    private const val TAG = "TvWebProxy"
    private const val HEAD_MAX = 32 * 1024
    private const val CONNECT_TIMEOUT_MS = 10_000

    @Volatile private var port = 0
    @Volatile private var applied = false

    private val pool = Executors.newCachedThreadPool(object : ThreadFactory {
        private var n = 0
        override fun newThread(r: Runnable) = Thread(r, "dana-web-proxy-${n++}").apply { isDaemon = true }
    })
    private val main = Executor { android.os.Handler(android.os.Looper.getMainLooper()).post(it) }

    /**
     * Starts the proxy (once), points every WebView of the app at it, then runs
     * [onReady] on the main thread: right away when it is already set, or when this
     * WebView can't take a proxy (then pages load with the system's DNS).
     */
    @Synchronized
    fun apply(onReady: () -> Unit) {
        if (!WebViewFeature.isFeatureSupported(WebViewFeature.PROXY_OVERRIDE)) {
            Log.w(TAG, "This WebView can't use a proxy; loading with the system's DNS")
            onReady()
            return
        }
        if (applied) { onReady(); return }
        val p = runCatching { start() }.getOrElse {
            Log.e(TAG, "Couldn't start the local proxy", it)
            onReady()
            return
        }
        val config = ProxyConfig.Builder()
            .addProxyRule("127.0.0.1:$p")
            // Loopback stays direct; everything else is resolved by LanDns.
            .addBypassRule("127.0.0.1")
            .build()
        ProxyController.getInstance().setProxyOverride(config, main) {
            applied = true
            Log.i(TAG, "WebView proxy on 127.0.0.1:$p")
            onReady()
        }
    }

    private fun start(): Int {
        if (port != 0) return port
        val server = ServerSocket(0, 50, InetAddress.getByName("127.0.0.1"))
        port = server.localPort
        Thread({
            while (true) {
                val client = runCatching { server.accept() }.getOrNull() ?: continue
                pool.execute { handle(client) }
            }
        }, "dana-web-proxy").apply { isDaemon = true }.start()
        return port
    }

    private fun handle(client: Socket) {
        var upstream: Socket? = null
        try {
            client.soTimeout = 30_000
            val input = client.getInputStream()
            val (head, extra) = readHead(input) ?: return client.close()
            val text = String(head, Charsets.ISO_8859_1)
            val requestLine = text.substringBefore("\r\n")
            val parts = requestLine.split(' ')
            if (parts.size < 3) return client.close()
            val (method, target) = parts[0] to parts[1]

            if (method.equals("CONNECT", ignoreCase = true)) {
                val host = target.substringBeforeLast(':').trim('[', ']')
                val port = target.substringAfterLast(':').toIntOrNull() ?: 443
                upstream = open(host, port)
                client.getOutputStream().apply { write("HTTP/1.1 200 Connection Established\r\n\r\n".toByteArray()); flush() }
                if (extra.isNotEmpty()) upstream.getOutputStream().write(extra)
            } else {
                // A plain-http request in absolute form: send it in origin form, one request per connection.
                val uri = URI(target)
                val host = uri.host ?: return client.close()
                val port = if (uri.port > 0) uri.port else 80
                upstream = open(host, port)
                val path = (uri.rawPath?.ifEmpty { null } ?: "/") + (uri.rawQuery?.let { "?$it" } ?: "")
                val headers = text.substringAfter("\r\n").split("\r\n")
                    .filter { it.isNotEmpty() && !it.startsWith("Proxy-", true) && !it.startsWith("Connection:", true) }
                val rewritten = buildString {
                    append("$method $path ${parts[2]}\r\n")
                    headers.forEach { append(it).append("\r\n") }
                    append("Connection: close\r\n\r\n")
                }
                upstream.getOutputStream().apply { write(rewritten.toByteArray(Charsets.ISO_8859_1)); write(extra); flush() }
            }
            client.soTimeout = 0
            relay(client, upstream)
        } catch (e: Exception) {
            Log.d(TAG, "Proxy connection ended: ${e.javaClass.simpleName} ${e.message}")
            runCatching {
                if (upstream == null) client.getOutputStream().write("HTTP/1.1 502 Bad Gateway\r\nContent-Length: 0\r\n\r\n".toByteArray())
            }
            runCatching { client.close() }
            runCatching { upstream?.close() }
        }
    }

    private fun open(host: String, port: Int): Socket {
        val address = LanDns.lookup(host).first()
        return Socket().apply {
            tcpNoDelay = true
            connect(InetSocketAddress(address, port), CONNECT_TIMEOUT_MS)
        }
    }

    /** The request head (through the blank line) and whatever bytes came after it. */
    private fun readHead(input: InputStream): Pair<ByteArray, ByteArray>? {
        val buf = ByteArray(HEAD_MAX)
        var len = 0
        while (len < buf.size) {
            val n = input.read(buf, len, buf.size - len)
            if (n <= 0) return null
            len += n
            for (i in maxOf(3, len - n)..<len) {
                if (buf[i - 3] == '\r'.code.toByte() && buf[i - 2] == '\n'.code.toByte() &&
                    buf[i - 1] == '\r'.code.toByte() && buf[i] == '\n'.code.toByte()
                ) return buf.copyOfRange(0, i + 1) to buf.copyOfRange(i + 1, len)
            }
        }
        return null
    }

    /** Copies both ways until either side closes. */
    private fun relay(a: Socket, b: Socket) {
        val back = pool.submit { pipe(b.getInputStream(), a.getOutputStream()); runCatching { a.shutdownOutput() } }
        pipe(a.getInputStream(), b.getOutputStream())
        runCatching { b.shutdownOutput() }
        runCatching { back.get() }
        runCatching { a.close() }
        runCatching { b.close() }
    }

    private fun pipe(from: InputStream, to: OutputStream) {
        val buf = ByteArray(16 * 1024)
        try {
            while (true) {
                val n = from.read(buf)
                if (n < 0) break
                to.write(buf, 0, n)
                to.flush()
            }
        } catch (_: Exception) {
        }
    }
}
