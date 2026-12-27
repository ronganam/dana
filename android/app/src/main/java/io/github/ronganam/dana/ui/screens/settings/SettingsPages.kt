package io.github.ronganam.dana.ui.screens.settings

import androidx.compose.material.icons.outlined.Tune
import android.content.Intent
import android.content.pm.PackageManager
import android.provider.Settings
import android.widget.Toast
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.LinearProgressIndicator
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Slider
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableFloatStateOf
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableLongStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.res.stringResource
import androidx.core.content.edit
import androidx.core.net.toUri
import io.github.ronganam.dana.BuildConfig
import io.github.ronganam.dana.R
import io.github.ronganam.dana.data.network.ServerConfig
import io.github.ronganam.dana.data.notifications.NotificationExtractor
import io.github.ronganam.dana.data.notifications.NotificationSettings
import io.github.ronganam.dana.data.pairing.DevicePairing
import io.github.ronganam.dana.data.sync.CallUploadSettings
import io.github.ronganam.dana.data.sync.PastRecordings
import io.github.ronganam.dana.data.sync.RecordingScans
import io.github.ronganam.dana.data.sync.RecordingsFolder
import io.github.ronganam.dana.data.update.UpdateManager
import io.github.ronganam.dana.data.voice.DeviceSpeech
import io.github.ronganam.dana.push.PairAgain
import io.github.ronganam.dana.ui.components.circuit.GroupRow
import io.github.ronganam.dana.ui.screens.pairedAsText
import io.github.ronganam.dana.ui.theme.ThemeMode
import io.github.ronganam.dana.ui.theme.ThemeSettings
import io.github.ronganam.dana.ui.theme.circuitColors
import io.github.ronganam.dana.ui.viewmodels.MainViewModel
import kotlinx.coroutines.launch

/** Re-reads [read] whenever the screen comes back (from a system settings page). */
@Composable
private fun OnResume(read: () -> Unit) {
    val lifecycle = androidx.lifecycle.compose.LocalLifecycleOwner.current.lifecycle
    DisposableEffect(lifecycle) {
        val obs = androidx.lifecycle.LifecycleEventObserver { _, e -> if (e == androidx.lifecycle.Lifecycle.Event.ON_RESUME) read() }
        lifecycle.addObserver(obs)
        onDispose { lifecycle.removeObserver(obs) }
    }
}

// --- Server & pairing ------------------------------------------------------------------------

/** The server this phone is paired with and its device on the Devices page; Pair again, Unpair. */
@Composable
internal fun ServerPage(viewModel: MainViewModel, onBack: () -> Unit) {
    val config = viewModel.serverConfig
    val context = LocalContext.current
    val device = remember(config) { DevicePairing.device(context) }
    // Signed in with a token of no device (set up before pairing): the events feed said so (PairAgain).
    val pairAgain = remember(config) { PairAgain.needed(context) }
    val warmSurface = circuitColors.warmSurface
    var confirmUnpair by remember { mutableStateOf(false) }
    SettingsPageFrame("Server & pairing", onBack) {
        if (pairAgain) SettingsGroup {
            item(color = warmSurface) {
                BlockRow {
                    Text(stringResource(R.string.pair_again_title), style = MaterialTheme.typography.titleMedium, color = circuitColors.warm)
                    Text(stringResource(R.string.pair_again_text), style = MaterialTheme.typography.bodyMedium, color = circuitColors.ink)
                    FilledAction("Pair again", onClick = { viewModel.pairingController.pairAgain() })
                }
            }
        }
        SettingsGroup {
            item { ValueRow(config.url, pairedAsText(device)) }
            if (!pairAgain) item {
                ValueRow("Pair again", "With a new code from the web Devices page.", action = { TonalAction("Pair again", onClick = { viewModel.pairingController.pairAgain() }) })
            }
            item {
                ValueRow("Unpair", "Remove this phone from your Dana.", action = { QuietAction("Unpair", onClick = { confirmUnpair = true }, destructive = true) })
            }
        }
    }
    if (confirmUnpair) {
        AlertDialog(
            onDismissRequest = { confirmUnpair = false },
            title = { Text("Unpair this phone?") },
            text = { Text("It is removed from Dana's Devices page and stops reaching ${config.url}. Pair it again with a new code.") },
            confirmButton = {
                TextButton(onClick = { confirmUnpair = false; viewModel.pairingController.unpair() }) {
                    Text("Unpair", color = MaterialTheme.colorScheme.error)
                }
            },
            dismissButton = { TextButton(onClick = { confirmUnpair = false }) { Text("Keep it paired") } }
        )
    }
}

// --- Notifications -------------------------------------------------------------------

/** Capture for Messages (access, on/off, sensitive apps, the apps' rules), pop-ups and push. */
@Composable
internal fun NotificationsPage(viewModel: MainViewModel, onBack: () -> Unit, onOpenApps: () -> Unit) {
    val context = LocalContext.current
    val controller = viewModel.notificationsController
    val access by controller.accessGranted.collectAsState()
    val apps by controller.apps.collectAsState()
    var enabled by remember { mutableStateOf(NotificationSettings.enabled(context)) }
    var skipSensitive by remember { mutableStateOf(NotificationSettings.skipSensitive(context)) }
    LaunchedEffect(Unit) { controller.refreshAccess(); controller.fetchApps() }
    OnResume { controller.refreshAccess() }

    SettingsPageFrame(io.github.ronganam.dana.ui.viewmodels.SettingsPage.NOTIFICATIONS.title, onBack) {
        SettingsGroup("Messages") {
            item {
                ValueRow(
                    "Notification access",
                    if (access) "On" else "Off: Dana can't see your notifications.",
                    supportingColor = if (access) androidx.compose.ui.graphics.Color.Unspecified else circuitColors.warm,
                    action = {
                        if (access) QuietAction("Manage", onClick = { NotificationSettings.openAccessSettings(context) })
                        else TonalAction("Allow", onClick = { NotificationSettings.openAccessSettings(context) })
                    }
                )
            }
            item {
                SwitchRow(
                    "Send notifications to Dana", enabled, { enabled = it; NotificationSettings.setEnabled(context, it) },
                    supporting = "Sorted into what needs you and what's noise. Nothing is cleared on its own."
                )
            }
            item {
                SwitchRow(
                    "Skip banking and authenticator apps", skipSensitive,
                    { skipSensitive = it; NotificationSettings.setSkipSensitive(context, it) },
                    supporting = "One-time codes are always hidden. With Money on, bank apps go only to Money."
                )
            }
            item {
                LinkRow(
                    "Apps",
                    if (apps.isEmpty()) "How Dana treats each app"
                    else "${apps.size} ${if (apps.size == 1) "app" else "apps"} in the last 30 days",
                    icon = androidx.compose.material.icons.Icons.Outlined.Tune,
                    onClick = onOpenApps
                )
            }
        }
        PopUpGroup()
        if (!BuildConfig.KIOSK && !BuildConfig.TV) PushGroup()
    }
}

/** A stored per-app rule in the same three words as Messages' app page ([AppRule]: Always tell me / Let Dana decide / Keep quiet). */
internal fun ruleWords(rule: String?): String = io.github.ronganam.dana.ui.viewmodels.AppRule.ofAction(rule).label

/** The apps of the last 30 days with their rule (tap → one app's rule) and the apps never captured. */
@Composable
internal fun AppRulesPage(viewModel: MainViewModel, onBack: () -> Unit, onOpenApp: (String) -> Unit) {
    val context = LocalContext.current
    val controller = viewModel.notificationsController
    val apps by controller.apps.collectAsState()
    var denied by remember { mutableStateOf(NotificationSettings.deniedPackages(context).sorted()) }
    LaunchedEffect(Unit) { controller.fetchApps() }
    OnResume { denied = NotificationSettings.deniedPackages(context).sorted() }
    SettingsPageFrame(io.github.ronganam.dana.ui.viewmodels.SettingsPage.APP_RULES.title, onBack) {
        if (apps.isEmpty()) io.github.ronganam.dana.ui.screens.common.EmptyNote("No app has notified you in the last 30 days.")
        else SettingsGroup("Last 30 days") {
            apps.take(40).forEach { app ->
                item(key = app.packageName) {
                    GroupRow(
                        title = app.appName,
                        subtitle = "${ruleWords(app.rule)} · ${app.total} ${if (app.total == 1) "notification" else "notifications"}",
                        onClick = { onOpenApp(app.packageName) }
                    )
                }
            }
        }
        if (denied.isEmpty()) SettingsGroup("Never captured") {
            item { ValueRow("No app", "Stop capturing one on its page here or from a notification.") }
        }
        else SettingsGroup("Never captured") {
            removableRows(denied.map { it to NotificationExtractor.appName(context, it) }, "Capture again:") { pkg ->
                NotificationSettings.allow(context, pkg)
                denied = NotificationSettings.deniedPackages(context).sorted()
            }
        }
    }
}

/**
 * One app's rule as a single choice in Messages' three words ([AppRule]),
 * then Stop capturing as a separate destructive text action (with a confirm
 * step: the app stays listed under Never captured).
 */
@Composable
internal fun AppRulePage(viewModel: MainViewModel, packageName: String, onBack: () -> Unit) {
    val context = LocalContext.current
    val controller = viewModel.notificationsController
    val apps by controller.apps.collectAsState()
    val app = apps.firstOrNull { it.packageName == packageName }
    // The pick shows at once; the list catches up when the server has saved it.
    var picked by remember(packageName, app?.rule) { mutableStateOf(io.github.ronganam.dana.ui.viewmodels.AppRule.ofAction(app?.rule)) }
    var confirmStop by remember(packageName) { mutableStateOf(false) }
    val name = app?.appName ?: NotificationExtractor.appName(context, packageName)
    val handled = (app?.opened ?: 0) + (app?.swiped ?: 0)
    val stats = app?.let {
        "${it.total} ${if (it.total == 1) "notification" else "notifications"} in 30 days" +
            if (handled > 0) " · ${it.swiped * 100 / handled}% swiped away" else ""
    }
    SettingsPageFrame(name, onBack, supporting = stats) {
        SettingsGroup("How Dana treats it") {
            io.github.ronganam.dana.ui.viewmodels.AppRule.entries.forEach { rule ->
                item(key = rule) {
                    RadioRow(rule.label, selected = picked == rule, supporting = rule.sentence, onClick = {
                        picked = rule
                        controller.setAppRule(packageName, rule.serverAction)
                    })
                }
            }
        }
        SettingsGroup {
            item {
                ValueRow(
                    "Stop capturing", "Dana stops reading this app. It stays under Never captured.",
                    action = { QuietAction("Stop", destructive = true, onClick = { confirmStop = true }) }
                )
            }
        }
    }
    if (confirmStop) AlertDialog(
        onDismissRequest = { confirmStop = false },
        title = { Text("Stop capturing $name?") },
        text = { Text("Dana stops reading its notifications on this phone and forgets the ones it has.") },
        confirmButton = {
            TextButton(onClick = {
                confirmStop = false
                controller.stopCapturing(packageName)
                onBack()
            }) { Text("Stop capturing", color = MaterialTheme.colorScheme.error) }
        },
        dismissButton = { TextButton(onClick = { confirmStop = false }) { Text("Keep capturing") } }
    )
}

/**
 * The two system switches the pop-up screens need: "Display over other apps"
 * (open a screen while you're using the phone) and, on Android 14+, "Full
 * screen notifications" (turn the screen on over the lock screen).
 */
@Composable
private fun PopUpGroup() {
    val context = LocalContext.current
    var overlay by remember { mutableStateOf(io.github.ronganam.dana.SuggestionsReceiver.canPopUp(context)) }
    var fullScreen by remember { mutableStateOf(io.github.ronganam.dana.SuggestionsReceiver.canUseFullScreen(context)) }
    OnResume {
        overlay = io.github.ronganam.dana.SuggestionsReceiver.canPopUp(context)
        fullScreen = io.github.ronganam.dana.SuggestionsReceiver.canUseFullScreen(context)
    }
    fun open(action: String) = runCatching {
        context.startActivity(Intent(action, "package:${context.packageName}".toUri()).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK))
    }
    SettingsGroup("Pop-ups") {
        item {
            ValueRow(
                "While you use the phone",
                if (overlay) "New suggestions and urgent messages open a screen" else "Off: only a notification",
                action = if (overlay) null else ({ TonalAction("Allow", onClick = { open(Settings.ACTION_MANAGE_OVERLAY_PERMISSION) }) })
            )
        }
        item {
            ValueRow(
                "Over the lock screen",
                if (fullScreen) "Allowed" else "Off",
                action = if (!fullScreen && android.os.Build.VERSION.SDK_INT >= 34) ({
                    TonalAction("Allow", onClick = { open(Settings.ACTION_MANAGE_APP_USE_FULL_SCREEN_INTENT) })
                }) else null
            )
        }
    }
}

/**
 * How the server wakes the phone: the transport (UnifiedPush through a
 * distributor app, or FCM in a build with your own Firebase project), the
 * distributor, whether the server has this phone and when the last ping came.
 * Without a distributor it explains installing ntfy. Coming back here (from
 * installing ntfy, say) registers again.
 */
@Composable
private fun PushGroup() {
    val context = LocalContext.current
    var status by remember { mutableStateOf(io.github.ronganam.dana.push.PushSetup.status(context)) }
    OnResume {
        io.github.ronganam.dana.push.PushSetup.ensureRegistered(context, force = status?.registered != true)
        status = io.github.ronganam.dana.push.PushSetup.status(context)
    }
    // Registering answers asynchronously (the distributor, then the server): follow it while shown.
    LaunchedEffect(Unit) {
        while (true) {
            kotlinx.coroutines.delay(2_000)
            status = io.github.ronganam.dana.push.PushSetup.status(context)
        }
    }
    status?.let { s -> PushRows(s) }
}

/** What push looks like right now, as one plain row: its title, one line, and whether it needs the user (warm) or failed (error). */
internal data class PushWords(val title: String, val line: String, val tone: PushTone)

internal enum class PushTone { OK, NEEDS_YOU, FAILED }

/**
 * Push in one row per state: working (when the last ping came), waiting to
 * register, no distributor app (warm: install ntfy), or a real failure (the
 * error colour, with its reason). No transport jargon in the title.
 */
internal fun pushWords(unifiedPush: Boolean, distributor: String?, registered: Boolean, problem: String?, lastPing: String): PushWords = when {
    problem != null -> PushWords("Push isn't working", problem, PushTone.FAILED)
    unifiedPush && distributor == null -> PushWords("Push needs an app", "Install ntfy, then come back. Until then Dana checks about once an hour.", PushTone.NEEDS_YOU)
    !registered -> PushWords("Setting up push…", if (unifiedPush) "Through ${distributor}" else "Through Google", PushTone.OK)
    else -> PushWords("Push is on", (if (unifiedPush) "Through ${distributor}" else "Through Google") + " · last ping $lastPing", PushTone.OK)
}

@Composable
private fun PushRows(s: io.github.ronganam.dana.push.PushStatus) {
    val context = LocalContext.current
    val unifiedPush = s.transport == io.github.ronganam.dana.push.PushTransport.UNIFIEDPUSH
    val lastPing = if (s.lastPingAt == 0L) "never" else android.text.format.DateUtils.getRelativeTimeSpanString(
        s.lastPingAt, System.currentTimeMillis(), android.text.format.DateUtils.MINUTE_IN_MILLIS
    ).toString().replaceFirstChar { it.lowercase() }
    val w = pushWords(unifiedPush, s.distributor, s.registered, s.problem, lastPing)
    SettingsGroup("Push") {
        item {
            ValueRow(
                w.title, w.line,
                supportingColor = when (w.tone) {
                    PushTone.FAILED -> MaterialTheme.colorScheme.error
                    PushTone.NEEDS_YOU -> circuitColors.warm
                    PushTone.OK -> androidx.compose.ui.graphics.Color.Unspecified
                },
                action = if (unifiedPush && s.distributor == null) ({
                    TonalAction("Get ntfy", onClick = {
                        fun open(uri: String) = context.startActivity(Intent(Intent.ACTION_VIEW, uri.toUri()).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK))
                        try {
                            open(io.github.ronganam.dana.push.Distributors.NTFY_STORE)
                        } catch (_: android.content.ActivityNotFoundException) {
                            open(io.github.ronganam.dana.push.Distributors.NTFY_FDROID)
                        }
                    })
                }) else null
            )
        }
    }
}

// --- Assistant & voice -----------------------------------------------------------------------

@Composable
internal fun AssistantPage(onBack: () -> Unit) {
    val context = LocalContext.current
    val prefs = ServerConfig.prefs(context)
    var onPhone by remember { mutableStateOf(DeviceSpeech.isEnabled(context)) }
    SettingsPageFrame("Assistant & voice", onBack) {
        SettingsGroup {
            item {
                ValueRow(
                    "Default assistant",
                    "Long-press the power button to reach Dana.",
                    action = {
                        TonalAction("Set", onClick = {
                            try {
                                context.startActivity(Intent(Settings.ACTION_VOICE_INPUT_SETTINGS))
                            } catch (_: Exception) {
                                Toast.makeText(context, R.string.toast_couldnt_open_settings, Toast.LENGTH_SHORT).show()
                            }
                        })
                    }
                )
            }
            item {
                SwitchRow(
                    "Recognize speech on this phone", onPhone,
                    { onPhone = it; prefs.edit { putBoolean(DeviceSpeech.PREF_KEY, it) } },
                    supporting = "Off: your server turns speech into text. It handles mixed languages better and knows your people, rooms and projects."
                )
            }
        }
    }
}

// --- Calls: recordings and the caller card ---------------------------------------------------

/**
 * Call recordings: the master switch (off by default), the recordings folder
 * (picked with the Storage Access Framework), then auto-upload, length
 * threshold, Wi-Fi only, never-upload contacts, backlog; then the caller card.
 */
@Composable
internal fun CallsPage(onBack: () -> Unit) {
    val context = LocalContext.current
    var enabled by remember { mutableStateOf(CallUploadSettings.enabled(context)) }
    var folder by remember { mutableStateOf(if (RecordingsFolder.readable(context)) RecordingsFolder.displayName(context) else null) }
    var auto by remember { mutableStateOf(CallUploadSettings.autoUpload(context)) }
    var threshold by remember { mutableFloatStateOf(CallUploadSettings.thresholdSeconds(context).toFloat()) }
    var wifiOnly by remember { mutableStateOf(CallUploadSettings.wifiOnly(context)) }
    var skipped by remember { mutableStateOf(CallUploadSettings.skippedContacts(context).sorted()) }
    var callLogGranted by remember {
        mutableStateOf(context.checkSelfPermission(android.Manifest.permission.READ_CALL_LOG) == PackageManager.PERMISSION_GRANTED)
    }
    val backlog by remember { PastRecordings.status(context) }.collectAsState(initial = PastRecordings.Backlog.Idle)
    val permissionLauncher = rememberLauncherForActivityResult(ActivityResultContracts.RequestPermission()) { callLogGranted = it }
    // The folder the recorder writes to; picking one (re)starts the scans and asks for the call log.
    val folderLauncher = rememberLauncherForActivityResult(ActivityResultContracts.OpenDocumentTree()) { tree ->
        if (tree != null) {
            runCatching { RecordingsFolder.set(context, tree) }
                .onFailure { Toast.makeText(context, R.string.toast_folder_not_readable, Toast.LENGTH_LONG).show() }
        }
        folder = if (RecordingsFolder.readable(context)) RecordingsFolder.displayName(context) else null
        if (folder == null) {
            // No folder, nothing to watch.
            enabled = false
            CallUploadSettings.setEnabled(context, false)
        } else if (!callLogGranted) {
            permissionLauncher.launch(android.Manifest.permission.READ_CALL_LOG)
        }
        RecordingScans.schedule(context)
        RecordingScans.now(context)
    }

    SettingsPageFrame("Calls", onBack) {
        SettingsGroup("Call recordings") {
            item {
                SwitchRow("Watch for call recordings", enabled, {
                    enabled = it
                    CallUploadSettings.setEnabled(context, it)
                    if (!it) RecordingScans.stop(context)
                    else if (folder == null) folderLauncher.launch(RecordingsFolder.suggestedStart())
                    else {
                        RecordingScans.schedule(context)
                        RecordingScans.now(context)
                    }
                }, supporting = "Uploads what your dialer's recorder saves (Samsung, Xiaomi, OnePlus, Oppo), or share one to Dana.")
            }
            if (enabled) {
                item {
                    ValueRow(
                        "Recordings folder",
                        folder ?: "None: choose where your recorder saves",
                        supportingColor = if (folder == null) circuitColors.warm else androidx.compose.ui.graphics.Color.Unspecified,
                        action = {
                            TonalAction(if (folder == null) "Choose" else "Change", onClick = {
                                folderLauncher.launch(RecordingsFolder.tree(context) ?: RecordingsFolder.suggestedStart())
                            })
                        }
                    )
                }
                item {
                    SwitchRow("Upload calls automatically", auto, { auto = it; CallUploadSettings.setAutoUpload(context, it) },
                        supporting = "Transcribed and turned into suggestions. Short calls ask first.")
                }
                if (auto) item {
                    BlockRow {
                        Text("Ask first for calls under ${threshold.toInt()} s", style = MaterialTheme.typography.bodyLarge, color = circuitColors.ink)
                        Slider(
                            value = threshold,
                            onValueChange = { threshold = it },
                            onValueChangeFinished = { CallUploadSettings.setThresholdSeconds(context, threshold.toInt()) },
                            valueRange = 0f..60f,
                            steps = 11
                        )
                    }
                }
                item { SwitchRow("Wi-Fi only", wifiOnly, { wifiOnly = it; CallUploadSettings.setWifiOnly(context, it) }) }
                if (!callLogGranted) item {
                    ValueRow(
                        "Call log",
                        "Tells uploads who called and in which direction",
                        supportingColor = circuitColors.warm,
                        action = { TonalAction("Allow", onClick = { permissionLauncher.launch(android.Manifest.permission.READ_CALL_LOG) }) }
                    )
                }
            }
        }
        if (enabled) {
            if (skipped.isEmpty()) SettingsGroup("Never upload") {
                item { ValueRow("No one", "Add someone from a short call's prompt") }
            }
            else SettingsGroup("Never upload") {
                removableRows(skipped.map { it to it }, "Upload calls again with") { name ->
                    CallUploadSettings.removeSkipped(context, name)
                    skipped = CallUploadSettings.skippedContacts(context).sorted()
                }
            }
            PastRecordingsGroup(backlog)
        }
        if (!BuildConfig.KIOSK && !BuildConfig.TV) CallerCardGroup()
    }
}

/** "Upload past recordings": the backlog run's progress and Stop, or what the last run left, how far back, and the button. */
@Composable
private fun PastRecordingsGroup(backlog: PastRecordings.Backlog) {
    val context = LocalContext.current
    val status = when (backlog) {
        is PastRecordings.Backlog.Running -> when {
            backlog.total == 0 -> if (backlog.waiting) "Waiting for a connection…" else "Looking for past recordings…"
            backlog.waiting -> "Waiting for a connection · ${backlog.done} of ${backlog.total} done"
            else -> "Uploading past calls… ${(backlog.done + 1).coerceAtMost(backlog.total)} of ${backlog.total}"
        }
        is PastRecordings.Backlog.Finished -> when {
            backlog.stopped -> "Stopped: Dana was out of reach. ${backlog.uploaded} uploaded; uploading again continues from there."
            backlog.failed > 0 -> "${backlog.uploaded} uploaded · ${backlog.failed} couldn't be uploaded. Uploading again retries them."
            else -> "All recordings uploaded"
        }
        PastRecordings.Backlog.Idle -> "The ones already in the folder, oldest first"
    }
    var range by remember { mutableStateOf(CallUploadSettings.pastRange(context)) }
    var sinceMs by remember { mutableLongStateOf(CallUploadSettings.pastSinceMs(context)) }
    // "Since a date…": the system date picker, up to today; the run takes recordings from that day's start.
    fun pickDate() {
        val zone = java.time.ZoneId.systemDefault()
        val shown = if (sinceMs > 0) java.time.Instant.ofEpochMilli(sinceMs).atZone(zone).toLocalDate()
            else java.time.LocalDate.now().minusMonths(6)
        android.app.DatePickerDialog(context, { _, y, m, d ->
            sinceMs = java.time.LocalDate.of(y, m + 1, d).atStartOfDay(zone).toInstant().toEpochMilli()
            range = PastRecordings.Range.SINCE
            CallUploadSettings.setPastSinceMs(context, sinceMs)
            CallUploadSettings.setPastRange(context, range)
        }, shown.year, shown.monthValue - 1, shown.dayOfMonth).apply {
            datePicker.maxDate = System.currentTimeMillis()
        }.show()
    }
    val running = backlog is PastRecordings.Backlog.Running
    SettingsGroup("Past recordings") {
        item {
            ValueRow(
                "Upload past recordings", status,
                action = {
                    if (running) TonalAction("Stop", onClick = { PastRecordings.stop(context) })
                    else FilledAction("Upload", enabled = range != PastRecordings.Range.SINCE || sinceMs > 0, onClick = { PastRecordings.start(context, range, sinceMs) })
                }
            )
        }
        if (!running) PastRecordings.Range.entries.forEach { r ->
            item(key = r) {
                val label = if (r == PastRecordings.Range.SINCE && sinceMs > 0) "Since " + java.time.format.DateTimeFormatter.ofPattern("d MMM yyyy")
                    .format(java.time.Instant.ofEpochMilli(sinceMs).atZone(java.time.ZoneId.systemDefault())) else r.label
                RadioRow(label, selected = r == range, onClick = {
                    if (r == PastRecordings.Range.SINCE) pickDate()
                    else { range = r; CallUploadSettings.setPastRange(context, r) }
                })
            }
        }
    }
}

/** The floating card (and watch card) with what's going on with the person calling. */
@Composable
private fun CallerCardGroup() {
    val context = LocalContext.current
    var enabled by remember { mutableStateOf(io.github.ronganam.dana.callcard.CallerCards.enabled(context)) }
    var missing by remember { mutableStateOf(io.github.ronganam.dana.callcard.CallerCards.missing(context)) }
    val launcher = rememberLauncherForActivityResult(ActivityResultContracts.RequestMultiplePermissions()) {
        missing = io.github.ronganam.dana.callcard.CallerCards.missing(context)
    }
    // Re-check after coming back from the overlay settings screen.
    OnResume { missing = io.github.ronganam.dana.callcard.CallerCards.missing(context) }
    val perms = buildList {
        if ("phone state" in missing) add(android.Manifest.permission.READ_PHONE_STATE)
        if ("call log" in missing) add(android.Manifest.permission.READ_CALL_LOG)
    }
    SettingsGroup("Caller card") {
        item {
            SwitchRow(
                "Show who's calling", enabled,
                { enabled = it; io.github.ronganam.dana.callcard.CallerCards.setEnabled(context, it) },
                supporting = "A card over the call screen and on your watch: the last call, open items"
            )
        }
        if (enabled && missing.isNotEmpty()) item {
            ValueRow(
                "Still needed",
                missing.joinToString(", ").replaceFirstChar { it.uppercase() },
                supportingColor = circuitColors.warm,
                action = {
                    if (perms.isNotEmpty()) TonalAction("Allow", onClick = { launcher.launch(perms.toTypedArray()) })
                    else if ("display over other apps" in missing) TonalAction("Allow", onClick = {
                        runCatching { context.startActivity(Intent(Settings.ACTION_MANAGE_OVERLAY_PERMISSION, "package:${context.packageName}".toUri())) }
                    })
                }
            )
        }
        if (enabled && perms.isNotEmpty() && "display over other apps" in missing) item {
            ValueRow("Display over other apps", "The card floats over the call screen with it.", action = {
                TonalAction("Allow", onClick = {
                    runCatching { context.startActivity(Intent(Settings.ACTION_MANAGE_OVERLAY_PERMISSION, "package:${context.packageName}".toUri())) }
                })
            })
        }
    }
}

// --- Display & theme -------------------------------------------------------------------------

@Composable
internal fun DisplayPage(onBack: () -> Unit) {
    val context = LocalContext.current
    SettingsPageFrame("Display & theme", onBack) {
        SettingsGroup("Theme") {
            ThemeMode.entries.forEach { mode ->
                item(key = mode) {
                    RadioRow(
                        mode.label,
                        selected = ThemeSettings.mode == mode,
                        supporting = when (mode) {
                            ThemeMode.DAY -> "Light by day, dark at night"
                            ThemeMode.SYSTEM -> "Follows the phone"
                            ThemeMode.LIGHT -> "Always light"
                            ThemeMode.DARK -> "Always dark"
                        },
                        onClick = { ThemeSettings.set(context, mode) }
                    )
                }
            }
        }
    }
}

// --- App update ------------------------------------------------------------------------------

/** "10.10.0" → "10.10" (a patch of 0 left out); other versions as they are. */
internal fun shortVersion(v: String): String = v.removeSuffix(".0").takeIf { it.count { c -> c == '.' } >= 1 } ?: v

/**
 * The update row in words: "Version 10.10" and "Up to date" / "Checking…" /
 * "Couldn't check: the server didn't answer." / "10.11 is ready" /
 * "Downloading 10.11… 40%". Never a build number or a script.
 */
internal fun updateWords(current: String, available: String?, checked: Boolean, failed: Boolean, progress: Int?): Pair<String, String> {
    val title = "Version ${shortVersion(current)}"
    val line = when {
        available != null && progress != null -> "Downloading ${shortVersion(available)}… $progress%"
        available != null -> "${shortVersion(available)} is ready to install"
        !checked -> "Checking for updates…"
        failed -> "Couldn't check: your server didn't answer."
        else -> "Up to date"
    }
    return title to line
}

@Composable
internal fun UpdatePage(viewModel: MainViewModel, onBack: () -> Unit) {
    val context = LocalContext.current
    val appUpdateInfo by viewModel.appUpdateInfo.collectAsState()
    val updateCheckDone by viewModel.updateCheckDone.collectAsState()
    val updateCheckFailed by viewModel.updateCheckFailed.collectAsState()
    val wearVersion by viewModel.wearVersionInfo.collectAsState()
    val latestWear by viewModel.wearUpdateInfo.collectAsState()
    var downloadProgress by remember { mutableIntStateOf(-1) }
    val scope = rememberCoroutineScope()
    val update = appUpdateInfo
    val downloading = downloadProgress in 0..99
    fun install() {
        val u = update ?: return
        val savedServerUrl = viewModel.serverConfig.url
        scope.launch {
            downloadProgress = 0
            val file = UpdateManager.downloadUpdate(context, savedServerUrl, u) { percent -> downloadProgress = percent }
            downloadProgress = -1
            if (file != null) {
                if (!UpdateManager.installApk(context, file)) Toast.makeText(context, R.string.toast_couldnt_launch_installer, Toast.LENGTH_LONG).show()
            } else Toast.makeText(context, R.string.toast_download_failed, Toast.LENGTH_LONG).show()
        }
    }
    // A pending update fixes this by itself, so the row waits until there is none.
    val hiddenInCar = BuildConfig.FLAVOR == "phone" && update == null && remember { UpdateManager.hiddenInAndroidAuto(context) }
    val wearBehind = latestWear != null && wearVersion != null && latestWear!!.versionCode > wearVersion!!.versionCode
    val words = updateWords(BuildConfig.VERSION_NAME, update?.versionName, updateCheckDone, updateCheckFailed, if (downloading) downloadProgress else null)
    SettingsPageFrame("App update", onBack) {
        SettingsGroup {
            item {
                ValueRow(
                    words.first, words.second,
                    supportingColor = if (update == null && updateCheckFailed && updateCheckDone) MaterialTheme.colorScheme.error else androidx.compose.ui.graphics.Color.Unspecified,
                    action = when {
                        update != null && !downloading -> ({ FilledAction("Install", onClick = { install() }) })
                        updateCheckDone && !downloading -> ({
                            TonalAction(if (updateCheckFailed) "Try again" else "Check now", onClick = {
                                viewModel.checkForAppUpdate()
                                viewModel.fetchWearVersion()
                            })
                        })
                        else -> null
                    }
                )
            }
            if (downloading) item { BlockRow { LinearProgressIndicator(progress = { downloadProgress / 100f }, modifier = Modifier.fillMaxWidth()) } }
            if (update != null && update.releaseNotes.isNotEmpty()) item {
                BlockRow { Text(update.releaseNotes, style = MaterialTheme.typography.bodyMedium, color = circuitColors.inkSoft) }
            }
            if (hiddenInCar) item {
                ValueRow(
                    "Android Auto",
                    "Hidden in the car because of how this version was installed. Install it again to show it.",
                    action = {
                        TonalAction("Show", onClick = {
                            scope.launch {
                                if (!UpdateManager.reinstall(context)) Toast.makeText(context, R.string.toast_couldnt_launch_installer, Toast.LENGTH_LONG).show()
                            }
                        })
                    }
                )
            }
            item {
                ValueRow(
                    "Watch app",
                    when {
                        wearVersion == null -> "Not connected. Open Dana on the watch once."
                        wearBehind -> "Version ${shortVersion(wearVersion!!.versionName)} · ${shortVersion(latestWear!!.versionName)} is available"
                        else -> "Version ${shortVersion(wearVersion!!.versionName)} · Up to date"
                    }
                )
            }
        }
    }
}
