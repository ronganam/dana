package io.github.ronganam.dana.ui.screens

import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.outlined.ReceiptLong
import androidx.compose.material.icons.outlined.Call
import androidx.compose.material.icons.outlined.Dns
import androidx.compose.material.icons.outlined.Mic
import androidx.compose.material.icons.outlined.Notifications
import androidx.compose.material.icons.outlined.Palette
import androidx.compose.material.icons.outlined.Sensors
import androidx.compose.material.icons.outlined.SystemUpdate
import androidx.compose.material.icons.outlined.TaskAlt
import androidx.compose.material.icons.outlined.VisibilityOff
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.remember
import androidx.compose.ui.platform.LocalContext
import io.github.ronganam.dana.BuildConfig
import io.github.ronganam.dana.data.network.ServerConfig
import io.github.ronganam.dana.data.notifications.NotificationSettings
import io.github.ronganam.dana.data.pairing.PairedDevice
import io.github.ronganam.dana.data.sync.CallUploadSettings
import io.github.ronganam.dana.data.voice.DeviceSpeech
import io.github.ronganam.dana.push.PairAgain
import io.github.ronganam.dana.ui.screens.settings.AppRulePage
import io.github.ronganam.dana.ui.screens.settings.AppRulesPage
import io.github.ronganam.dana.ui.screens.settings.AssistantPage
import io.github.ronganam.dana.ui.screens.settings.CallsPage
import io.github.ronganam.dana.ui.screens.settings.ConnectedAppsPage
import io.github.ronganam.dana.ui.screens.settings.ConnectedAppsRow
import io.github.ronganam.dana.ui.screens.settings.DisplayPage
import io.github.ronganam.dana.ui.screens.settings.HiddenCardsPage
import io.github.ronganam.dana.ui.screens.settings.LinkRow
import io.github.ronganam.dana.ui.screens.settings.NotificationsPage
import io.github.ronganam.dana.ui.screens.settings.ServerPage
import io.github.ronganam.dana.ui.screens.settings.SettingsGroup
import io.github.ronganam.dana.ui.screens.settings.SettingsPageFrame
import io.github.ronganam.dana.ui.screens.settings.UpdatePage
import io.github.ronganam.dana.ui.theme.ThemeSettings
import io.github.ronganam.dana.ui.viewmodels.MainViewModel
import io.github.ronganam.dana.ui.viewmodels.SettingsPage

/**
 * Settings, the last row of the Library: its first screen is tonal groups of rows, each
 * with its state in words, linking to a sub-page ([SettingsPage], kept in
 * `ShellController.settingsPage` so fold/unfold keeps it; Back pops it
 * first, through the shell's `clearPick`). Signals, Dana's setup and What
 * Dana did are their own Library items, opened from here (Back returns here).
 */
@Composable
fun SettingsScreen(viewModel: MainViewModel, onBack: (() -> Unit)? = null, onOpenSignals: (() -> Unit)? = null, onOpenActions: (() -> Unit)? = null, onOpenSetup: (() -> Unit)? = null) {
    val shell = viewModel.shellController
    val toHub = { shell.openSettingsPage(null) }
    when (shell.settingsPage) {
        null -> SettingsHub(viewModel, onBack, onOpenSignals, onOpenActions, onOpenSetup)
        SettingsPage.SERVER -> ServerPage(viewModel, toHub)
        SettingsPage.NOTIFICATIONS -> NotificationsPage(viewModel, toHub) { shell.openSettingsPage(SettingsPage.APP_RULES) }
        SettingsPage.APP_RULES -> AppRulesPage(viewModel, { shell.openSettingsPage(SettingsPage.NOTIFICATIONS) }) { pkg ->
            shell.openSettingsPage(SettingsPage.APP_RULE, app = pkg)
        }
        SettingsPage.APP_RULE -> AppRulePage(viewModel, shell.settingsApp.orEmpty()) { shell.openSettingsPage(SettingsPage.APP_RULES) }
        SettingsPage.ASSISTANT -> AssistantPage(toHub)
        SettingsPage.CALLS -> CallsPage(toHub)
        SettingsPage.DISPLAY -> DisplayPage(toHub)
        SettingsPage.UPDATE -> UpdatePage(viewModel, toHub)
        SettingsPage.CONNECTED_APPS -> ConnectedAppsPage(viewModel, toHub)
        SettingsPage.HIDDEN_CARDS -> HiddenCardsPage(viewModel, toHub)
    }
}

@Composable
private fun SettingsHub(viewModel: MainViewModel, onBack: (() -> Unit)?, onOpenSignals: (() -> Unit)?, onOpenActions: (() -> Unit)?, onOpenSetup: (() -> Unit)?) {
    val context = LocalContext.current
    val shell = viewModel.shellController
    val config = viewModel.serverConfig
    val access by viewModel.notificationsController.accessGranted.collectAsState()
    val update by viewModel.appUpdateInfo.collectAsState()
    val pairAgain = remember(config) { PairAgain.needed(context) }
    // Re-read when coming back from a sub-page.
    val page = shell.settingsPage
    val live = remember(page) { ServerConfig.prefs(context).getBoolean(DeviceSpeech.PREF_KEY, true) }
    val recordings = remember(page) { CallUploadSettings.enabled(context) }
    val captured = remember(page) { NotificationSettings.enabled(context) }
    val phone = !BuildConfig.KIOSK && !BuildConfig.TV
    // Connected apps: listed when the user has one, or may pause them all (an admin).
    val nowPayload by viewModel.nowController.payload.collectAsState()
    val connector = viewModel.connectorController
    val connectedApps by connector.apps.collectAsState()
    val connectorState by connector.state.collectAsState()
    LaunchedEffect(page) { if (page == null) connector.load() }
    SettingsPageFrame("Settings", onBack) {
        SettingsGroup("This phone") {
            item {
                LinkRow(
                    SettingsPage.SERVER.title,
                    if (pairAgain) "Pair this phone again" else serverHost(config.url),
                    Icons.Outlined.Dns,
                    warm = pairAgain
                ) { shell.openSettingsPage(SettingsPage.SERVER) }
            }
            item {
                LinkRow(
                    SettingsPage.NOTIFICATIONS.title,
                    when {
                        !access -> "Notification access is off"
                        !captured -> "Not sending notifications to Dana"
                        else -> "Capturing · pop-ups · push"
                    },
                    Icons.Outlined.Notifications,
                    warm = !access
                ) { shell.openSettingsPage(SettingsPage.NOTIFICATIONS) }
            }
            item {
                LinkRow(SettingsPage.ASSISTANT.title, "Live transcription ${if (live) "on" else "off"}", Icons.Outlined.Mic) {
                    shell.openSettingsPage(SettingsPage.ASSISTANT)
                }
            }
            item {
                LinkRow(
                    SettingsPage.CALLS.title,
                    if (recordings) "Watching for recordings · caller card" else "Recordings off · caller card",
                    Icons.Outlined.Call
                ) { shell.openSettingsPage(SettingsPage.CALLS) }
            }
            if (onOpenSignals != null && phone) item {
                LinkRow("Signals", "Waking up, the car, places, sleep", Icons.Outlined.Sensors, onClick = onOpenSignals)
            }
        }
        SettingsGroup("App") {
            item {
                LinkRow(SettingsPage.DISPLAY.title, "${ThemeSettings.mode.label} theme", Icons.Outlined.Palette) {
                    shell.openSettingsPage(SettingsPage.DISPLAY)
                }
            }
            item {
                val u = update
                LinkRow(
                    SettingsPage.UPDATE.title,
                    if (u != null) "Version ${io.github.ronganam.dana.ui.screens.settings.shortVersion(u.versionName)} is ready to install" else "Version ${io.github.ronganam.dana.ui.screens.settings.shortVersion(BuildConfig.VERSION_NAME)}",
                    Icons.Outlined.SystemUpdate
                ) { shell.openSettingsPage(SettingsPage.UPDATE) }
            }
        }
        val showConnector = connector.shown(connectedApps, connectorState)
        SettingsGroup("Dana") {
            if (onOpenSetup != null) item {
                val toFix = nowPayload?.setup.orEmpty().size
                LinkRow(
                    "Dana's setup",
                    when (toFix) { 0 -> "What Dana checks on your server"; 1 -> "1 thing to fix"; else -> "$toFix things to fix" },
                    Icons.Outlined.TaskAlt, warm = toFix > 0, onClick = onOpenSetup
                )
            }
            if (onOpenActions != null) item {
                LinkRow("What Dana did", "What it did on its own and every approval", Icons.AutoMirrored.Outlined.ReceiptLong, onClick = onOpenActions)
            }
            item {
                LinkRow(SettingsPage.HIDDEN_CARDS.title, "What you took off your day, to bring back", Icons.Outlined.VisibilityOff) {
                    shell.openSettingsPage(SettingsPage.HIDDEN_CARDS)
                }
            }
            if (showConnector) item {
                ConnectedAppsRow(connectedApps, connectorState) { shell.openSettingsPage(SettingsPage.CONNECTED_APPS) }
            }
        }
    }
}

/** "https://dana.example.org/" → "dana.example.org" (the Server row's state line). */
internal fun serverHost(url: String): String = url.substringAfter("://").trimEnd('/').ifBlank { "Not paired" }

/** "Paired as Pixel 8, Robin's device": the device's name on the Devices page and whose it is. */
internal fun pairedAsText(device: PairedDevice?): String {
    val name = device?.name?.ifBlank { null } ?: "this phone"
    val user = device?.userName.orEmpty()
    return if (user.isBlank()) "Paired as $name" else "Paired as $name, $user's device"
}
