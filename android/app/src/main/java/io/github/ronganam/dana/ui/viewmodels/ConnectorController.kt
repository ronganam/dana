package io.github.ronganam.dana.ui.viewmodels

import io.github.ronganam.dana.data.connector.ConnectedApps
import io.github.ronganam.dana.data.connector.ConnectorState
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.launch

/**
 * Settings → Connected apps (server docs/connector.md, "Connected apps", "The switch"): the
 * user's apps, read-only, and for an admin the one switch that pauses every app at once
 * (`PUT /api/connector/state`). Settings shows its row only when [shown]: the user has an app or
 * is an admin (the state route answers them only). Turning the switch tells [onPausedChanged],
 * so a held call's card on Now and in the sheet follows at once.
 */
class ConnectorController(
    private val ctx: ControllerContext,
    private val onPausedChanged: (Boolean) -> Unit,
) {
    private val _apps = MutableStateFlow<ConnectedApps?>(null)
    /** The apps and the switch; null until read (or on a server without the connector). */
    val apps: StateFlow<ConnectedApps?> = _apps

    private val _state = MutableStateFlow<ConnectorState?>(null)
    /** The switch with who changed it (admins only; null for a member). */
    val state: StateFlow<ConnectorState?> = _state

    private val _failed = MutableStateFlow(false)
    /** The last read failed (the page says so and offers Try again). */
    val failed: StateFlow<Boolean> = _failed

    private val _busy = MutableStateFlow(false)
    /** The switch is on its way to the server. */
    val busy: StateFlow<Boolean> = _busy

    /** Whether Settings lists Connected apps: the user has an app, or may turn the switch. */
    fun shown(apps: ConnectedApps?, state: ConnectorState?): Boolean = state != null || apps?.apps?.isNotEmpty() == true

    /** Read the apps and, for an admin, the switch. */
    fun load() {
        ctx.scope.launch {
            var ok = true
            val apps = ctx.load("Connector") { ctx.api.connector.apps() }.also { if (it == null) ok = false }
            val state = ctx.load("ConnectorState") { ctx.api.connector.state() }
            if (apps != null) _apps.value = apps
            if (state != null) _state.value = state
            _failed.value = !ok
            (state?.paused ?: apps?.paused)?.let(onPausedChanged)
        }
    }

    /** Turn the switch: [paused] stops every connected app at once, and turning it off brings them back. */
    fun setPaused(paused: Boolean) {
        if (_busy.value) return
        val before = _state.value
        val beforeApps = _apps.value
        // At once on the page; put back if the server says no.
        _state.value = before?.copy(paused = paused)
        _apps.value = beforeApps?.copy(paused = paused)
        _busy.value = true
        ctx.scope.launch {
            try {
                val now = ctx.api.connector.setPaused(paused)
                _state.value = now
                _apps.value = _apps.value?.copy(paused = now.paused)
                onPausedChanged(now.paused)
                ctx.messages.post(if (now.paused) "Every connected app is paused." else "Connected apps can use Dana again.")
            } catch (e: CancellationException) {
                throw e
            } catch (e: Exception) {
                _state.value = before
                _apps.value = beforeApps
                ctx.messages.post("Couldn't ${if (paused) "pause" else "resume"} them: ${ctx.texts.reason(e)}")
            } finally {
                _busy.value = false
            }
        }
    }
}
