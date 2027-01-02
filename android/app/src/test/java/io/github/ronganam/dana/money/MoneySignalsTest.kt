package io.github.ronganam.dana.money

import io.github.ronganam.dana.data.money.MoneySignals
import io.github.ronganam.dana.data.network.ServerConfig
import io.github.ronganam.dana.testing.FakeContext
import io.github.ronganam.dana.testing.LocalServer
import kotlinx.coroutines.runBlocking
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Rule
import org.junit.Test
import org.junit.rules.TemporaryFolder

class MoneySignalsTest {
    @get:Rule val tmp = TemporaryFolder()
    @get:Rule val server = LocalServer()

    @Test
    fun `a removed device's signals wait for the next pairing`() = runBlocking {
        val context = FakeContext(tmp.newFolder())
        ServerConfig.save(context, server.url, "robin")
        MoneySignals.add(context, MoneySignals.build("k", "com.example.bank", "Bank", "Card", "Coffee", 1L)!!)
        server.answer = { LocalServer.status(401) }
        assertTrue("nothing to gain from trying again soon", MoneySignals.drain(context, ServerConfig.load(context).api()))
        assertEquals(1, MoneySignals.size(context))
        server.answer = { LocalServer.status(400) }
        MoneySignals.drain(context, ServerConfig.load(context).api())
        assertEquals(0, MoneySignals.size(context))
    }
}
