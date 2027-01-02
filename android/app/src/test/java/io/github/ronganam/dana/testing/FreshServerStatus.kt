package io.github.ronganam.dana.testing

import io.github.ronganam.dana.data.network.ServerStatus
import io.github.ronganam.dana.data.network.ServerStatusMonitor
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.runBlocking

/**
 * Back to the monitor's untouched state: it is one object for the whole JVM, so a test that pointed it
 * at its own server does this at its end. A check still running is waited for: its result would count for the next test.
 */
@Suppress("UNCHECKED_CAST")
fun freshServerStatus() {
    val cls = ServerStatusMonitor::class.java
    cls.getDeclaredField("baseUrl").apply { isAccessible = true }.set(null, null)
    runBlocking { ServerStatusMonitor.checkNow().join() }
    (cls.getDeclaredField("_status").apply { isAccessible = true }.get(null) as MutableStateFlow<ServerStatus>).value = ServerStatus()
}
