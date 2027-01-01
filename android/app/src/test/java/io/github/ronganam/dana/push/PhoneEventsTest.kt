package io.github.ronganam.dana.push

import io.github.ronganam.dana.data.network.ServerConfig
import io.github.ronganam.dana.testing.FakeContext
import kotlinx.coroutines.runBlocking
import okhttp3.mockwebserver.Dispatcher
import okhttp3.mockwebserver.MockResponse
import okhttp3.mockwebserver.MockWebServer
import okhttp3.mockwebserver.RecordedRequest
import org.json.JSONArray
import org.json.JSONObject
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Before
import org.junit.Rule
import org.junit.Test
import org.junit.rules.TemporaryFolder
import java.util.concurrent.CopyOnWriteArrayList
import java.util.concurrent.TimeUnit

/** [PhoneEvents.catchUp] against a local server: what a run that is cut off leaves for the next one. */
class PhoneEventsTest {
    @get:Rule
    val tmp = TemporaryFolder()
    private val server = MockWebServer()
    private val asked = CopyOnWriteArrayList<String>()
    @Volatile private var delayMs = 0L
    @Volatile private var failing = ""

    @Before
    fun setUp() {
        server.dispatcher = object : Dispatcher() {
            override fun dispatch(request: RecordedRequest): MockResponse {
                val path = request.path.orEmpty()
                if (path.startsWith("/api/phone/events")) {
                    val after = Regex("after=(\\d+)").find(path)!!.groupValues[1].toInt()
                    return MockResponse().setBody(JSONObject().put("latest", 4).put("events", JSONArray().apply {
                        for (i in after + 1..4) put(JSONObject().put("seq", i).put("type", "notification_action")
                            .put("created_at", "2027-01-01T10:00:00Z").put("data", JSONObject().put("request_id", "request_$i")))
                    }).toString())
                }
                if (!path.contains("request_")) return MockResponse().setBody("{}")
                asked += path.substringAfterLast('/')
                if (failing.isNotEmpty() && path.endsWith(failing)) return MockResponse().setResponseCode(500)
                return MockResponse().setBody("{\"status\":\"done\"}").setHeadersDelay(delayMs, TimeUnit.MILLISECONDS)
            }
        }
        server.start()
    }

    @After
    fun tearDown() = server.shutdown()

    @Test
    fun `events a run had no time for stay for the next one`() = runBlocking {
        val context = FakeContext(tmp.newFolder())
        ServerConfig.save(context, server.url("").toString(), "robin")
        val prefs = ServerConfig.prefs(context)
        prefs.edit().putLong("push_last_seq", 0).apply()
        delayMs = 700
        assertFalse(PushPing(System::currentTimeMillis, {}, { PhoneEvents.catchUp(context) }, 1_000).run())
        assertEquals(1L, prefs.getLong("push_last_seq", -1))
        // The next run takes up the one that was cut off, and one the server fails on does not hold up the rest.
        delayMs = 0
        failing = "request_3"
        asked.clear()
        PhoneEvents.catchUp(context)
        assertEquals(listOf("request_2", "request_3", "request_4"), asked.toList())
        assertTrue(prefs.getLong("push_last_seq", -1) == 4L)
    }
}
