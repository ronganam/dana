package io.github.ronganam.dana.ui.screens.settings

import android.content.Intent
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.outlined.Hub
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.remember
import androidx.compose.ui.platform.LocalContext
import androidx.core.net.toUri
import io.github.ronganam.dana.data.connector.ConnectedApp
import io.github.ronganam.dana.data.connector.ConnectedApps
import io.github.ronganam.dana.data.connector.ConnectorState
import io.github.ronganam.dana.data.connector.ConnectorWords
import io.github.ronganam.dana.data.network.Me
import io.github.ronganam.dana.data.network.ServerConfig
import io.github.ronganam.dana.ui.theme.circuitColors
import io.github.ronganam.dana.ui.viewmodels.MainViewModel
import io.github.ronganam.dana.ui.viewmodels.SettingsPage
import java.time.ZonedDateTime

/**
 * Settings → Connected apps (server docs/connector.md): at the top, for an admin, the switch that
 * pauses every connected app at once (one sentence on what it does; while it is on, who turned it
 * on and when); then the apps by name, each with how it reaches Dana, when it was last used and
 * its state. Read-only: adding, changing and removing an app stay on the web page, which the last
 * row opens.
 */
@Composable
internal fun ConnectedAppsPage(viewModel: MainViewModel, onBack: () -> Unit) {
    val cc = viewModel.connectorController
    val apps by cc.apps.collectAsState()
    val state by cc.state.collectAsState()
    val failed by cc.failed.collectAsState()
    val busy by cc.busy.collectAsState()
    LaunchedEffect(Unit) { cc.load() }
    val context = LocalContext.current
    val myId = remember { Me.cached(context)?.id }
    val now = ZonedDateTime.now()
    SettingsPageFrame(SettingsPage.CONNECTED_APPS.title, onBack) {
        ConnectedAppsContent(
            apps, state, failed, busy, myId, now,
            onPause = cc::setPaused,
            onRetry = cc::load,
            onOpenWeb = {
                val url = ServerConfig.load(context).url.trimEnd('/') + "/#connector"
                runCatching { context.startActivity(Intent(Intent.ACTION_VIEW, url.toUri()).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)) }
            }
        )
    }
}

/** The page's groups, from its state alone (the debug preview draws it without a server). */
@Composable
internal fun ConnectedAppsContent(
    apps: ConnectedApps?,
    state: ConnectorState?,
    failed: Boolean,
    busy: Boolean,
    myId: String?,
    now: ZonedDateTime,
    onPause: (Boolean) -> Unit,
    onRetry: () -> Unit,
    onOpenWeb: () -> Unit,
) {
    val c = circuitColors
    val paused = state?.paused ?: apps?.paused ?: false
    // The switch: admins only (the state route answers them alone).
    if (state != null) SettingsGroup {
        item {
            SwitchRow("Pause all connected apps", paused, onChange = onPause, supporting = ConnectorWords.PAUSE_HELP, enabled = !busy)
        }
        ConnectorWords.pausedBy(state, myId, now)?.let { who ->
            item { ValueRow("Paused", who, supportingColor = c.warm) }
        }
    }
    if (state == null && paused) HelpText("An admin paused every connected app, so none can use Dana now.")
    if (apps == null && failed) SettingsGroup {
        item { ValueRow("Couldn't read your connected apps", "Check the connection.", action = { TonalAction("Try again", onRetry) }) }
    }
    if (apps != null) {
        if (apps.apps.isEmpty()) HelpText(ConnectorWords.NONE)
        else SettingsGroup("Apps") {
            apps.apps.forEach { app -> item(key = app.id) { AppRow(app, paused, now) } }
        }
        // The server lets apps over the internet only read: its one sentence, once, when there is such an app.
        apps.cloudReadsOnly?.takeIf { apps.apps.any { it.cloud } }?.let { HelpText(it) }
    }
    SettingsGroup {
        item { ValueRow("On the web", ConnectorWords.MANAGE_ON_WEB, action = { TonalAction("Open", onOpenWeb) }) }
    }
}

/** One app: its name, how it reaches Dana and when it was last used, its state at the end. */
@Composable
private fun AppRow(app: ConnectedApp, switchedOff: Boolean, now: ZonedDateTime) {
    val c = circuitColors
    val words = ConnectorWords.stateWords(app, switchedOff)
    ValueRow(app.name, ConnectorWords.appLine(app, now), action = {
        Text(words, style = MaterialTheme.typography.labelLarge, color = if (words == "On") c.accent else c.inkSoft)
    })
}

/** Settings' row (the hub lists it when [ConnectorController.shown]); warm while every app is paused. */
@Composable
internal fun ConnectedAppsRow(apps: ConnectedApps?, state: ConnectorState?, onOpen: () -> Unit) {
    val paused = state?.paused ?: apps?.paused ?: false
    LinkRow(SettingsPage.CONNECTED_APPS.title, ConnectorWords.hubLine(apps?.copy(paused = paused)), Icons.Outlined.Hub, warm = paused, onClick = onOpen)
}
