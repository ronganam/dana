package io.github.ronganam.dana.data.network

import kotlinx.coroutines.CompletableDeferred
import kotlinx.coroutines.async
import kotlinx.coroutines.awaitAll
import kotlinx.coroutines.runBlocking
import kotlinx.coroutines.withTimeout
import okhttp3.mockwebserver.MockResponse
import okhttp3.mockwebserver.MockWebServer
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Assert.fail
import org.junit.Test
import java.util.concurrent.TimeUnit
import java.util.concurrent.atomic.AtomicInteger

/** Identical reads at the same moment share one request; Now's GETs use it. */
class SharedRequestsTest {

    @Test
    fun callersAtTheSameMomentShareOneFetchAndTheNextCallFetchesAgain() = runBlocking {
        val calls = AtomicInteger()
        val gate = CompletableDeferred<Unit>()
        val answers = (1..4).map {
            async { SharedRequests.shared("k1") { calls.incrementAndGet(); gate.await(); "answer" } }
        }
        while (calls.get() == 0) kotlinx.coroutines.delay(5)
        gate.complete(Unit)
        assertEquals(List(4) { "answer" }, answers.awaitAll())
        assertEquals(1, calls.get())
        assertEquals("again", SharedRequests.shared("k1") { calls.incrementAndGet(); "again" })
        assertEquals(2, calls.get())
    }

    @Test
    fun anErrorReachesEveryWaitingCallerAndOneLeavingDoesNotCancelTheOthers() = runBlocking {
        val gate = CompletableDeferred<Unit>()
        val leaving = async { SharedRequests.shared("k2") { gate.await(); "late" } }
        val staying = async { SharedRequests.shared("k2") { "never asked" } }
        kotlinx.coroutines.delay(20)
        leaving.cancel()
        gate.complete(Unit)
        assertEquals("late", withTimeout(5_000) { staying.await() })

        val gate2 = CompletableDeferred<Unit>()
        val failing = (1..2).map { async { runCatching { SharedRequests.shared<String>("k3") { gate2.await(); throw IllegalStateException("down") } } } }
        kotlinx.coroutines.delay(20)
        gate2.complete(Unit)
        failing.awaitAll().forEach { r -> assertTrue(r.exceptionOrNull() is IllegalStateException) }
    }

    @Test
    fun nowAskedThreeTimesAtOnceIsOneRequestToTheServer() {
        MockWebServer().use { server ->
            server.enqueue(MockResponse().setBody("""{"items":[]}""").setBodyDelay(300, TimeUnit.MILLISECONDS))
            server.enqueue(MockResponse().setBody("""{"items":[]}"""))
            server.start()
            val api = ApiService(server.url("").toString().trimEnd('/'), "device-token")
            val texts = runBlocking { (1..3).map { async { api.now.nowText() } }.awaitAll() }
            assertEquals(List(3) { """{"items":[]}""" }, texts)
            assertEquals(1, server.requestCount)
            runBlocking { api.now.nowText() }
            assertEquals(2, server.requestCount)
            if (server.takeRequest(1, TimeUnit.SECONDS)?.path != "/api/now") fail("not /api/now")
        }
    }
}
