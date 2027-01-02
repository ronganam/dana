package io.github.ronganam.dana.testing

import okhttp3.mockwebserver.Dispatcher
import okhttp3.mockwebserver.MockResponse
import okhttp3.mockwebserver.MockWebServer
import okhttp3.mockwebserver.RecordedRequest
import org.junit.rules.ExternalResource
import java.util.concurrent.CopyOnWriteArrayList
import java.util.concurrent.TimeUnit

/** A server on this machine for one test: [answer] says what each request gets, [asked] what came ("PUT /api/… body"). */
class LocalServer : ExternalResource() {
    private val server = MockWebServer()
    val asked = CopyOnWriteArrayList<String>()
    /** The token of each request in [asked]. */
    val tokens = CopyOnWriteArrayList<String>()
    @Volatile var answer: (path: String) -> MockResponse = { MockResponse().setBody("{}") }
    val url: String get() = server.url("").toString().trimEnd('/')

    override fun before() {
        server.dispatcher = object : Dispatcher() {
            override fun dispatch(request: RecordedRequest): MockResponse {
                val path = request.path.orEmpty()
                val body = if (path.contains("voice_stream")) "" else request.body.readUtf8()
                tokens += request.getHeader("Authorization").orEmpty().removePrefix("Bearer ")
                asked += "${request.method} $path $body".trim()
                return answer(path)
            }
        }
        server.start()
    }

    override fun after() { runCatching { server.shutdown() } }

    companion object {
        fun status(code: Int) = MockResponse().setResponseCode(code).setBody("{}")
        fun after(ms: Long, body: String = "{}"): MockResponse = MockResponse().setBody(body).setHeadersDelay(ms, TimeUnit.MILLISECONDS)

        /** Wait until [done]; fails the test with [what] after [ms]. */
        fun until(what: String, ms: Long = 8_000, done: () -> Boolean) {
            val end = System.currentTimeMillis() + ms
            while (System.currentTimeMillis() < end) { if (done()) return; Thread.sleep(15) }
            throw AssertionError("Not within $ms ms: $what")
        }
    }
}
