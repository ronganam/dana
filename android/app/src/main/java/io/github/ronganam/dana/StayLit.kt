package io.github.ronganam.dana

import android.view.WindowManager
import androidx.activity.ComponentActivity
import androidx.lifecycle.lifecycleScope
import kotlinx.coroutines.Job
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch

/**
 * Keeps the screen on for an alert's first minute. A locked phone that an
 * alert woke goes dark after about five seconds, before anyone could read it;
 * without an end, an alert nobody sees would light a pocket until handled.
 */
class StayLit(private val activity: ComponentActivity) {
    private var over: Job? = null

    /** An alert arrived: the minute starts (again). */
    fun start() {
        over?.cancel()
        activity.window.addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)
        over = activity.lifecycleScope.launch {
            delay(LIT_MS)
            activity.window.clearFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)
        }
    }

    companion object {
        const val LIT_MS = 60_000L
    }
}
