package io.github.ronganam.dana.data.network

import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Deferred
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.async

/**
 * Identical reads asked at the same moment share one request, process-wide:
 * the screens, the watch bridge and every open activity may ask for the same
 * `/api/now` within the same second, and the server would compose it once per
 * request. A caller arriving while a request with the same key is in flight
 * waits for that one's answer (or its error); the next call after it ends asks
 * again. The request runs in its own scope, so a caller that goes away does not
 * cancel it for the others.
 */
object SharedRequests {
    private val scope = CoroutineScope(SupervisorJob() + Dispatchers.IO)
    private val inflight = HashMap<String, Deferred<Any?>>()

    @Suppress("UNCHECKED_CAST")
    suspend fun <T> shared(key: String, fetch: suspend () -> T): T {
        val deferred = synchronized(inflight) {
            inflight[key]?.takeIf { it.isActive } ?: scope.async { fetch() as Any? }.also { d ->
                inflight[key] = d
                d.invokeOnCompletion { synchronized(inflight) { if (inflight[key] === d) inflight.remove(key) } }
            }
        }
        return deferred.await() as T
    }
}
