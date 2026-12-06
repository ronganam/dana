package io.github.ronganam.dana.ui.screens.chat

import androidx.compose.runtime.Composable
import androidx.compose.ui.graphics.luminance
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableLongStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.lifecycle.Lifecycle
import androidx.lifecycle.LifecycleEventObserver
import androidx.lifecycle.compose.LocalLifecycleOwner
import io.github.ronganam.dana.data.chat.ThreadModel
import kotlinx.coroutines.delay

/**
 * How faint a message Dana no longer remembers is drawn ([TopicDivider] marks
 * where). Light mode keeps more: dark ink faded on a light surface falls
 * under a readable contrast sooner than light ink on a dark one.
 */
val FORGOTTEN_ALPHA: Float
    @Composable @androidx.compose.runtime.ReadOnlyComposable
    get() = if (isLightSurface()) 0.65f else 0.45f

/** The theme's background is light (light mode). */
@Composable
@androidx.compose.runtime.ReadOnlyComposable
internal fun isLightSurface(): Boolean =
    androidx.compose.material3.MaterialTheme.colorScheme.background.luminance() > 0.5f

/**
 * The time (epoch ms) to judge [memory] by: now, refreshed when the quiet gap
 * runs out and whenever the screen resumes (a timer doesn't run while the
 * phone sleeps).
 */
@Composable
fun rememberMemoryNow(memory: ThreadModel.Memory): Long {
    var now by remember { mutableLongStateOf(System.currentTimeMillis()) }
    val lifecycle = LocalLifecycleOwner.current.lifecycle
    DisposableEffect(lifecycle) {
        val observer = LifecycleEventObserver { _, event ->
            if (event == Lifecycle.Event.ON_RESUME) now = System.currentTimeMillis()
        }
        lifecycle.addObserver(observer)
        onDispose { lifecycle.removeObserver(observer) }
    }
    val expires = (memory as? ThreadModel.Memory.Known)?.expiresAtMs
    LaunchedEffect(memory) {
        now = System.currentTimeMillis()
        if (expires != null && expires > now) {
            delay(expires - now + 500)
            now = System.currentTimeMillis()
        }
    }
    return now
}
