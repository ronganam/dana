package io.github.ronganam.dana.car

import android.content.Context
import android.os.Handler
import android.os.Looper
import androidx.car.app.connection.CarConnection
import androidx.lifecycle.Observer
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.suspendCancellableCoroutine
import kotlinx.coroutines.withContext
import kotlinx.coroutines.withTimeoutOrNull
import kotlin.coroutines.resume

/**
 * Whether Android Auto projects from this phone now: Dana's car session is open, or
 * [CarConnection] says `PROJECTION` (asked once, up to 1.5 s, from anywhere: a receiver, a worker).
 */
object CarPresence {
    /** Dana's car session is running ([DanaCarSession]). */
    @Volatile var sessionOpen = false

    /** A talk with Dana is going on in the car ([CarTalk]): nothing else speaks over it. */
    @Volatile var talking = false

    suspend fun projecting(context: Context): Boolean {
        if (sessionOpen) return true
        return withContext(Dispatchers.Main) {
            withTimeoutOrNull(1_500) {
                suspendCancellableCoroutine { cont ->
                    val live = CarConnection(context.applicationContext).type
                    val observer = object : Observer<Int> {
                        override fun onChanged(value: Int) {
                            live.removeObserver(this)
                            if (cont.isActive) cont.resume(value == CarConnection.CONNECTION_TYPE_PROJECTION)
                        }
                    }
                    live.observeForever(observer)
                    cont.invokeOnCancellation { Handler(Looper.getMainLooper()).post { live.removeObserver(observer) } }
                }
            } ?: false
        }
    }
}
