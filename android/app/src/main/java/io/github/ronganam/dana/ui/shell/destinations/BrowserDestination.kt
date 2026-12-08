package io.github.ronganam.dana.ui.shell.destinations

import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.lifecycle.Lifecycle
import androidx.lifecycle.LifecycleEventObserver
import androidx.lifecycle.compose.LocalLifecycleOwner
import io.github.ronganam.dana.data.sync.LiveRefresh
import io.github.ronganam.dana.ui.screens.browser.BrowserList
import io.github.ronganam.dana.ui.screens.browser.BrowserStage
import io.github.ronganam.dana.ui.shell.Destination
import io.github.ronganam.dana.ui.shell.LocalShellLayout
import io.github.ronganam.dana.ui.shell.ShellLayout
import io.github.ronganam.dana.ui.viewmodels.MainViewModel
import io.github.ronganam.dana.ui.viewmodels.Place

/**
 * Browser (More → Browser, with the `browser` add-on; android/docs/browser.md).
 * It takes over More and is [Destination.wide]: unfolded, the list (sessions,
 * recent tasks, Profiles and defaults) sits beside the open session's stage
 * (the first one that needs the user, else runs, is opened by itself); on
 * the cover the list, and an open session full screen (Back returns to the
 * list). The lists follow the server while the screen shows; the live view
 * runs while it is in front.
 */
@Composable
fun rememberBrowserDestination(viewModel: MainViewModel): Destination {
    val bc = viewModel.browserController
    val shell = viewModel.shellController
    val stacked = LocalShellLayout.current == ShellLayout.STACKED
    val openId by bc.openId.collectAsState()
    val overview by bc.overview.collectAsState()
    val focus by shell.browserFocus.collectAsState()

    LaunchedEffect(bc) { bc.live() }
    // A push of kind "browser" (a task ended, asks or needs you): read where things stand.
    LaunchedEffect(bc) { LiveRefresh.pings.collect { if (it == "browser") bc.refresh() } }
    // Opened by the live activity, a push or the chat's Watch: the session that needs you.
    LaunchedEffect(focus) { bc.focusRequest(focus) }
    // Unfolded, the stage is never empty when something runs.
    var picked by remember { mutableStateOf(false) }
    LaunchedEffect(overview != null, stacked) {
        val o = overview
        if (!stacked && o != null && !picked && openId == null) {
            picked = true
            (o.active() ?: o.sessions.firstOrNull())?.let { bc.open(it.id) }
        }
    }
    // The live view only while the screen is in front.
    val lifecycle = LocalLifecycleOwner.current.lifecycle
    DisposableEffect(lifecycle) {
        val observer = LifecycleEventObserver { _, event ->
            when (event) {
                Lifecycle.Event.ON_START -> bc.resume()
                Lifecycle.Event.ON_STOP -> bc.pause()
                else -> Unit
            }
        }
        lifecycle.addObserver(observer)
        if (lifecycle.currentState.isAtLeast(Lifecycle.State.STARTED)) bc.resume()
        onDispose {
            lifecycle.removeObserver(observer)
            bc.pause()
        }
    }

    return Destination(
        place = Place.MORE,
        picked = stacked && openId != null,
        onBack = { bc.closeView() },
        list = { BrowserList(bc, if (stacked) null else openId) },
        stage = if (stacked) ({ BrowserStage(bc, onBack = { bc.closeView() }) }) else ({ BrowserStage(bc, onBack = null) }),
        title = "Browser",
        wide = true
    )
}
