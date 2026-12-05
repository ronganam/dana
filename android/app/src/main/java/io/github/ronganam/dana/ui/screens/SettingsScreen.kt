package io.github.ronganam.dana.ui.screens

import io.github.ronganam.dana.ui.theme.hues
import io.github.ronganam.dana.data.network.ServerConfig
import io.github.ronganam.dana.data.pairing.DevicePairing
import io.github.ronganam.dana.data.pairing.PairedDevice
import io.github.ronganam.dana.push.PairAgain
import androidx.compose.ui.res.stringResource
import android.content.Context
import android.content.Intent
import android.provider.Settings
import android.widget.Toast
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.filled.ArrowBack
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.unit.dp
import io.github.ronganam.dana.BuildConfig
import io.github.ronganam.dana.data.update.UpdateManager
import io.github.ronganam.dana.data.voice.DeviceSpeech
import io.github.ronganam.dana.ui.components.GlassCard
import io.github.ronganam.dana.ui.components.ScreenTopBar
import io.github.ronganam.dana.ui.components.SectionLabel
import io.github.ronganam.dana.ui.theme.ThemeMode
import io.github.ronganam.dana.ui.theme.ThemeSettings
import io.github.ronganam.dana.ui.viewmodels.MainViewModel
import android.content.pm.PackageManager
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import io.github.ronganam.dana.data.sync.CallUploadSettings
import io.github.ronganam.dana.data.sync.PastRecordings
import io.github.ronganam.dana.data.sync.RecordingScans
import io.github.ronganam.dana.data.sync.RecordingsFolder
import io.github.ronganam.dana.data.notifications.NotificationExtractor
import io.github.ronganam.dana.data.notifications.NotificationSettings
import io.github.ronganam.dana.ui.components.InkChip
import kotlinx.coroutines.launch
import androidx.core.content.edit
import androidx.core.net.toUri
import io.github.ronganam.dana.R

@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun SettingsScreen(viewModel: MainViewModel, onBack: (() -> Unit)? = null, onOpenSignals: (() -> Unit)? = null, onOpenActions: (() -> Unit)? = null) {
    val context = LocalContext.current
    val prefs = ServerConfig.prefs(context)

    var liveTranscription by remember { mutableStateOf(prefs.getBoolean(DeviceSpeech.PREF_KEY, true)) }

    val appUpdateInfo by viewModel.appUpdateInfo.collectAsState()
    val updateCheckDone by viewModel.updateCheckDone.collectAsState()
    val updateCheckFailed by viewModel.updateCheckFailed.collectAsState()
    val wearVersionInfo by viewModel.wearVersionInfo.collectAsState()
    val wearUpdateInfo by viewModel.wearUpdateInfo.collectAsState()

    var downloadProgress by remember { mutableIntStateOf(-1) }
    val scope = rememberCoroutineScope()

    Column(modifier = Modifier.fillMaxSize(), horizontalAlignment = Alignment.CenterHorizontally) {
        ScreenTopBar(
            title = "Settings",
            showSettings = false,
            navigationIcon = onBack?.let { back ->
                {
                    IconButton(onClick = back) {
                        Icon(Icons.AutoMirrored.Filled.ArrowBack, contentDescription = "Back")
                    }
                }
            }
        )
        Column(
            modifier = Modifier
                .widthIn(max = 560.dp)
                .fillMaxWidth()
                .weight(1f)
                .verticalScroll(rememberScrollState())
                .padding(horizontal = 16.dp)
                .navigationBarsPadding()
                .padding(bottom = 24.dp),
            verticalArrangement = Arrangement.spacedBy(4.dp)
        ) {
            // --- Appearance ---
            SectionLabel("Appearance")
            GlassCard(modifier = Modifier.fillMaxWidth()) {
                Column(verticalArrangement = Arrangement.spacedBy(12.dp)) {
                    Text("Theme", style = MaterialTheme.typography.titleSmall)
                    SingleChoiceSegmentedButtonRow(modifier = Modifier.fillMaxWidth()) {
                        val modes = ThemeMode.values()
                        modes.forEachIndexed { index, mode ->
                            SegmentedButton(
                                selected = ThemeSettings.mode == mode,
                                onClick = { ThemeSettings.set(context, mode) },
                                shape = SegmentedButtonDefaults.itemShape(index, modes.size)
                            ) { Text(mode.label) }
                        }
                    }
                }
            }

            // --- Server: the pairing (server docs/devices.md) ---
            Spacer(Modifier.height(8.dp))
            SectionLabel("Server", hue = hues.sky)
            PairedServerCard(viewModel)

            // --- Assistant ---
            Spacer(Modifier.height(8.dp))
            SectionLabel("Dana")
            GlassCard(modifier = Modifier.fillMaxWidth()) {
                Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
                    Text(
                        "Use Dana when you long-press the power button or say your hotword.",
                        style = MaterialTheme.typography.bodyMedium,
                        color = MaterialTheme.colorScheme.onSurfaceVariant
                    )
                    OutlinedButton(
                        onClick = {
                            try {
                                context.startActivity(Intent(Settings.ACTION_VOICE_INPUT_SETTINGS))
                            } catch (e: Exception) {
                                Toast.makeText(context, R.string.toast_couldnt_open_settings, Toast.LENGTH_SHORT).show()
                            }
                        },
                        modifier = Modifier.fillMaxWidth().heightIn(min = 48.dp)
                    ) { Text("Set as default assistant") }
                    HorizontalDivider(modifier = Modifier.padding(vertical = 4.dp))
                    Row(verticalAlignment = Alignment.CenterVertically) {
                        Column(modifier = Modifier.weight(1f)) {
                            Text("Live transcription", style = MaterialTheme.typography.titleSmall)
                            Text(
                                "See your words as you speak (Google speech recognition, in your languages). " +
                                    "Off: the server transcribes after you stop.",
                                style = MaterialTheme.typography.bodySmall,
                                color = MaterialTheme.colorScheme.onSurfaceVariant
                            )
                        }
                        Spacer(Modifier.width(12.dp))
                        Switch(
                            checked = liveTranscription,
                            onCheckedChange = {
                                liveTranscription = it
                                prefs.edit { putBoolean(DeviceSpeech.PREF_KEY, it) }
                            }
                        )
                    }
                }
            }

            // --- Signals (phone only: wake, car, places; their own page) ---
            if (onOpenSignals != null && !BuildConfig.KIOSK && !BuildConfig.TV) {
                Spacer(Modifier.height(8.dp))
                SectionLabel("Signals", hue = hues.amber)
                GlassCard(modifier = Modifier.fillMaxWidth().clickable(onClick = onOpenSignals)) {
                    Row(verticalAlignment = Alignment.CenterVertically) {
                        Column(Modifier.weight(1f)) {
                            Text("Signals", style = MaterialTheme.typography.titleSmall)
                            Text(
                                "Waking up, the car, arriving and leaving places: what this phone tells Dana, and the wake window.",
                                style = MaterialTheme.typography.bodySmall,
                                color = MaterialTheme.colorScheme.onSurfaceVariant
                            )
                        }
                        Text("→", style = MaterialTheme.typography.titleMedium, color = MaterialTheme.colorScheme.primary)
                    }
                }
            }

            // --- What Dana did (its own page: the log of what Dana did on its own and every approval) ---
            if (onOpenActions != null) {
                Spacer(Modifier.height(8.dp))
                SectionLabel("What Dana did", hue = hues.sky)
                GlassCard(modifier = Modifier.fillMaxWidth().clickable(onClick = onOpenActions)) {
                    Row(verticalAlignment = Alignment.CenterVertically) {
                        Column(Modifier.weight(1f)) {
                            Text("What Dana did", style = MaterialTheme.typography.titleSmall)
                            Text(
                                "Everything Dana did on its own and every approval you gave, with Undo while it still works.",
                                style = MaterialTheme.typography.bodySmall,
                                color = MaterialTheme.colorScheme.onSurfaceVariant
                            )
                        }
                        Text("→", style = MaterialTheme.typography.titleMedium, color = MaterialTheme.colorScheme.primary)
                    }
                }
            }

            // --- Call recordings ---
            Spacer(Modifier.height(8.dp))
            SectionLabel("Call recordings", hue = hues.sage)
            CallRecordingSettings()

            // --- Caller card (phone only) ---
            if (!BuildConfig.KIOSK && !BuildConfig.TV) {
                Spacer(Modifier.height(8.dp))
                SectionLabel("Caller card", hue = hues.sage)
                CallerCardSettings()
            }

            // --- Pop-ups (suggestions, urgent alerts) ---
            Spacer(Modifier.height(8.dp))
            SectionLabel("Pop-ups", hue = hues.teal)
            PopUpSettings()

            // --- Notifications (Inbox) ---
            Spacer(Modifier.height(8.dp))
            SectionLabel("Notifications", hue = hues.teal)
            NotificationInboxSettings(viewModel)

            // --- Push (phone only: the kiosk / TV build has no PushStatus) ---
            if (!BuildConfig.KIOSK && !BuildConfig.TV) {
                Spacer(Modifier.height(8.dp))
                SectionLabel("Push", hue = hues.teal)
                PushSettings()
            }

            // --- App update ---
            Spacer(Modifier.height(8.dp))
            SectionLabel("About & updates", hue = hues.sky)
            GlassCard(modifier = Modifier.fillMaxWidth()) {
                Column(verticalArrangement = Arrangement.spacedBy(10.dp)) {
                    Text(
                        text = "Version ${BuildConfig.VERSION_NAME} (${BuildConfig.VERSION_CODE})",
                        style = MaterialTheme.typography.titleSmall
                    )

                    val update = appUpdateInfo
                    when {
                        !updateCheckDone -> Text(
                            "Checking for updates…",
                            style = MaterialTheme.typography.bodyMedium,
                            color = MaterialTheme.colorScheme.onSurfaceVariant
                        )
                        update == null && updateCheckFailed -> Text(
                            "Couldn't check for updates: the server didn't answer",
                            style = MaterialTheme.typography.bodyMedium,
                            color = MaterialTheme.colorScheme.error
                        )
                        update == null -> Text(
                            "You're on the latest version",
                            style = MaterialTheme.typography.bodyMedium,
                            color = MaterialTheme.colorScheme.onSurfaceVariant
                        )
                        else -> {
                            Text(
                                text = "Update available: ${update.versionName} (${update.versionCode})",
                                style = MaterialTheme.typography.titleMedium,
                                color = MaterialTheme.colorScheme.primary
                            )
                            if (update.releaseNotes.isNotEmpty()) {
                                Text(update.releaseNotes, style = MaterialTheme.typography.bodySmall)
                            }
                            if (downloadProgress in 0..99) {
                                LinearProgressIndicator(progress = { downloadProgress / 100f }, modifier = Modifier.fillMaxWidth())
                                Text("Downloading… $downloadProgress%", style = MaterialTheme.typography.bodySmall)
                            } else {
                                Button(
                                    onClick = {
                                        val savedServerUrl = viewModel.serverConfig.url
                                        scope.launch {
                                            downloadProgress = 0
                                            val file = UpdateManager.downloadUpdate(
                                                context, savedServerUrl, update
                                            ) { percent -> downloadProgress = percent }
                                            downloadProgress = -1
                                            if (file != null) {
                                                if (!UpdateManager.installApk(context, file)) {
                                                    Toast.makeText(context, R.string.toast_couldnt_launch_installer, Toast.LENGTH_LONG).show()
                                                }
                                            } else {
                                                Toast.makeText(context, R.string.toast_download_failed, Toast.LENGTH_LONG).show()
                                            }
                                        }
                                    },
                                    modifier = Modifier.fillMaxWidth().heightIn(min = 48.dp)
                                ) { Text("Download & install") }
                            }
                        }
                    }

                    HorizontalDivider(color = MaterialTheme.colorScheme.outlineVariant)

                    val wearVersion = wearVersionInfo
                    val latestWear = wearUpdateInfo
                    val wearBehind = latestWear != null && wearVersion != null && latestWear.versionCode > wearVersion.versionCode
                    Text(
                        text = when {
                            wearVersion == null -> "Watch app: not connected (open the watch app once)"
                            wearBehind -> "Watch app ${wearVersion.versionName} — update ${latestWear.versionName} available via deploy script"
                            else -> "Watch app ${wearVersion.versionName}: up to date"
                        },
                        style = MaterialTheme.typography.bodySmall,
                        color = if (wearBehind) MaterialTheme.colorScheme.primary else MaterialTheme.colorScheme.onSurfaceVariant
                    )

                    OutlinedButton(
                        onClick = {
                            viewModel.checkForAppUpdate()
                            viewModel.fetchWearVersion()
                        },
                        enabled = downloadProgress !in 0..99 && updateCheckDone,
                        modifier = Modifier.fillMaxWidth().heightIn(min = 48.dp)
                    ) { Text("Check for updates") }
                }
            }
        }
    }
}

/**
 * Call recordings: the master switch (off by default), the recordings folder
 * (picked with the Storage Access Framework), then auto-upload, length
 * threshold, Wi-Fi only, never-upload contacts, backlog.
 */
@OptIn(ExperimentalLayoutApi::class)
@Composable
private fun CallRecordingSettings() {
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

    GlassCard(modifier = Modifier.fillMaxWidth()) {
        Column(verticalArrangement = Arrangement.spacedBy(10.dp)) {
            Row(verticalAlignment = Alignment.CenterVertically) {
                Column(Modifier.weight(1f)) {
                    Text("Watch for call recordings", style = MaterialTheme.typography.titleSmall)
                    Text(
                        "Android doesn't let apps record calls: Dana uploads the recordings your phone's own call " +
                            "recorder saves. Pick the folder it saves to and new recordings there go to your Dana server.",
                        style = MaterialTheme.typography.bodySmall,
                        color = MaterialTheme.colorScheme.onSurfaceVariant
                    )
                }
                Spacer(Modifier.width(12.dp))
                Switch(checked = enabled, onCheckedChange = {
                    enabled = it
                    CallUploadSettings.setEnabled(context, it)
                    if (!it) RecordingScans.stop(context)
                    else if (folder == null) folderLauncher.launch(RecordingsFolder.suggestedStart())
                    else {
                        RecordingScans.schedule(context)
                        RecordingScans.now(context)
                    }
                })
            }
            Text(
                "Which phones record calls: Samsung, Xiaomi, OnePlus and Oppo phones usually can, in their own " +
                    "dialer's settings. Pixels and most others can't, or only in some countries and with an announcement " +
                    "both sides hear. Any app that saves call recordings as audio files works. You can also share a " +
                    "recording to Dana from any app.",
                style = MaterialTheme.typography.bodySmall,
                color = MaterialTheme.colorScheme.onSurfaceVariant
            )
            if (!enabled) return@Column
            HorizontalDivider(color = MaterialTheme.colorScheme.outlineVariant)
            Row(verticalAlignment = Alignment.CenterVertically) {
                Column(Modifier.weight(1f)) {
                    Text("Recordings folder", style = MaterialTheme.typography.titleSmall)
                    Text(
                        folder ?: "None picked: choose the folder your call recorder saves to.",
                        style = MaterialTheme.typography.bodySmall,
                        color = if (folder == null) MaterialTheme.colorScheme.error else MaterialTheme.colorScheme.onSurfaceVariant
                    )
                }
                Spacer(Modifier.width(12.dp))
                OutlinedButton(onClick = { folderLauncher.launch(RecordingsFolder.tree(context) ?: RecordingsFolder.suggestedStart()) }) {
                    Text(if (folder == null) "Choose" else "Change")
                }
            }
            HorizontalDivider(color = MaterialTheme.colorScheme.outlineVariant)
            Row(verticalAlignment = Alignment.CenterVertically) {
                Column(Modifier.weight(1f)) {
                    Text("Upload calls automatically", style = MaterialTheme.typography.titleSmall)
                    Text(
                        "Recordings are transcribed, labelled and turned into suggested reminders. Shorter calls ask first.",
                        style = MaterialTheme.typography.bodySmall,
                        color = MaterialTheme.colorScheme.onSurfaceVariant
                    )
                }
                Spacer(Modifier.width(12.dp))
                Switch(checked = auto, onCheckedChange = { auto = it; CallUploadSettings.setAutoUpload(context, it) })
            }
            if (auto) {
                Text("Ask first for calls under ${threshold.toInt()}s", style = MaterialTheme.typography.bodyMedium)
                Slider(
                    value = threshold,
                    onValueChange = { threshold = it },
                    onValueChangeFinished = { CallUploadSettings.setThresholdSeconds(context, threshold.toInt()) },
                    valueRange = 0f..60f,
                    steps = 11
                )
            }
            Row(verticalAlignment = Alignment.CenterVertically) {
                Text("Wi-Fi only", style = MaterialTheme.typography.titleSmall, modifier = Modifier.weight(1f))
                Switch(checked = wifiOnly, onCheckedChange = { wifiOnly = it; CallUploadSettings.setWifiOnly(context, it) })
            }
            HorizontalDivider(color = MaterialTheme.colorScheme.outlineVariant)
            if (!callLogGranted) {
                Text(
                    "Allow call-log access so uploads know who called whom, the number and the direction.",
                    style = MaterialTheme.typography.bodySmall,
                    color = MaterialTheme.colorScheme.onSurfaceVariant
                )
                OutlinedButton(
                    onClick = { permissionLauncher.launch(android.Manifest.permission.READ_CALL_LOG) },
                    modifier = Modifier.fillMaxWidth().heightIn(min = 48.dp)
                ) { Text("Allow call log") }
            }
            Text("Never upload", style = MaterialTheme.typography.titleSmall)
            if (skipped.isEmpty()) {
                Text(
                    "No one. Use “Never upload calls with…” on a short-call prompt to add someone.",
                    style = MaterialTheme.typography.bodySmall,
                    color = MaterialTheme.colorScheme.onSurfaceVariant
                )
            } else {
                FlowRow(horizontalArrangement = Arrangement.spacedBy(6.dp), verticalArrangement = Arrangement.spacedBy(6.dp)) {
                    skipped.forEach { name ->
                        InkChip(name, onClick = {
                            CallUploadSettings.removeSkipped(context, name)
                            skipped = CallUploadSettings.skippedContacts(context).sorted()
                        }, trailing = { Text("✕", style = MaterialTheme.typography.labelSmall) })
                    }
                }
            }
            HorizontalDivider(color = MaterialTheme.colorScheme.outlineVariant)
            PastRecordingsRow(backlog)
        }
    }
}

/** "Upload past recordings": the backlog run's progress and Stop, or what the last run left, how far back, and the button. */
@OptIn(ExperimentalLayoutApi::class)
@Composable
private fun PastRecordingsRow(backlog: PastRecordings.Backlog) {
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
        PastRecordings.Backlog.Idle -> "Sends the recordings already in the folder, one at a time, oldest first."
    }
    Text(status, style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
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
    if (backlog !is PastRecordings.Backlog.Running) {
        Text("How far back", style = MaterialTheme.typography.titleSmall)
        FlowRow(horizontalArrangement = Arrangement.spacedBy(6.dp), verticalArrangement = Arrangement.spacedBy(6.dp)) {
            PastRecordings.Range.entries.forEach { r ->
                if (r == PastRecordings.Range.SINCE) {
                    val label = if (sinceMs > 0) "Since " + java.time.format.DateTimeFormatter.ofPattern("d MMM yyyy")
                        .format(java.time.Instant.ofEpochMilli(sinceMs).atZone(java.time.ZoneId.systemDefault())) else r.label
                    InkChip(label, selected = r == range, onClick = { pickDate() })
                } else {
                    InkChip(r.label, selected = r == range, onClick = { range = r; CallUploadSettings.setPastRange(context, r) })
                }
            }
        }
    }
    if (backlog is PastRecordings.Backlog.Running) {
        OutlinedButton(
            onClick = { PastRecordings.stop(context) },
            modifier = Modifier.fillMaxWidth().heightIn(min = 48.dp)
        ) { Text("Stop") }
    } else {
        OutlinedButton(
            enabled = range != PastRecordings.Range.SINCE || sinceMs > 0,
            onClick = { PastRecordings.start(context, range, sinceMs) },
            modifier = Modifier.fillMaxWidth().heightIn(min = 48.dp)
        ) { Text("Upload past recordings") }
    }
}

/** Inbox capture: access, on/off, sensitive apps, per-app rules and the deny list. */
@OptIn(ExperimentalLayoutApi::class)
@Composable
private fun NotificationInboxSettings(viewModel: MainViewModel) {
    val context = LocalContext.current
    val controller = viewModel.notificationsController
    val access by controller.accessGranted.collectAsState()
    val apps by controller.apps.collectAsState()
    var enabled by remember { mutableStateOf(NotificationSettings.enabled(context)) }
    var skipSensitive by remember { mutableStateOf(NotificationSettings.skipSensitive(context)) }
    var denied by remember { mutableStateOf(NotificationSettings.deniedPackages(context).sorted()) }

    LaunchedEffect(Unit) { controller.refreshAccess(); controller.fetchApps() }

    GlassCard(modifier = Modifier.fillMaxWidth()) {
        Column(verticalArrangement = Arrangement.spacedBy(10.dp)) {
            Text(
                if (access) "Notification access: on" else "Notification access: off",
                style = MaterialTheme.typography.titleSmall
            )
            Text(
                "Dana sorts what your phone shows into Needs you / Everything / Suggested to dismiss, suggests reminders " +
                    "from them and sends a digest morning and evening. It never dismisses anything by itself.",
                style = MaterialTheme.typography.bodySmall,
                color = MaterialTheme.colorScheme.onSurfaceVariant
            )
            OutlinedButton(
                onClick = { NotificationSettings.openAccessSettings(context) },
                modifier = Modifier.fillMaxWidth().heightIn(min = 48.dp)
            ) { Text(if (access) "Manage notification access" else "Allow notification access") }
            Row(verticalAlignment = Alignment.CenterVertically) {
                Text("Send notifications to Dana", style = MaterialTheme.typography.titleSmall, modifier = Modifier.weight(1f))
                Switch(checked = enabled, onCheckedChange = { enabled = it; NotificationSettings.setEnabled(context, it) })
            }
            Row(verticalAlignment = Alignment.CenterVertically) {
                Column(Modifier.weight(1f)) {
                    Text("Skip banking & authenticator apps", style = MaterialTheme.typography.titleSmall)
                    Text(
                        "For the Inbox. One-time codes are always hidden before upload. With Money connected, " +
                            "bank and card app notifications go only to Money, never to the Inbox.",
                        style = MaterialTheme.typography.bodySmall,
                        color = MaterialTheme.colorScheme.onSurfaceVariant
                    )
                }
                Spacer(Modifier.width(12.dp))
                Switch(checked = skipSensitive, onCheckedChange = { skipSensitive = it; NotificationSettings.setSkipSensitive(context, it) })
            }

            if (apps.isNotEmpty()) {
                HorizontalDivider(color = MaterialTheme.colorScheme.outlineVariant)
                Text("Apps (last 30 days)", style = MaterialTheme.typography.titleSmall)
                apps.take(25).forEach { app ->
                    Column(verticalArrangement = Arrangement.spacedBy(4.dp)) {
                        val handled = app.opened + app.swiped
                        val swipedPct = if (handled > 0) " · ${app.swiped * 100 / handled}% swiped away" else ""
                        Text("${app.appName} · ${app.total}$swipedPct", style = MaterialTheme.typography.bodyMedium)
                        FlowRow(horizontalArrangement = Arrangement.spacedBy(6.dp), verticalArrangement = Arrangement.spacedBy(6.dp)) {
                            InkChip("Always needs me", selected = app.rule == "important",
                                onClick = { controller.setAppRule(app.packageName, if (app.rule == "important") "none" else "important") })
                            InkChip("Suggest dismissing", selected = app.rule == "mute",
                                onClick = { controller.setAppRule(app.packageName, if (app.rule == "mute") "none" else "mute") })
                            InkChip("Stop capturing", onClick = {
                                controller.stopCapturing(app.packageName)
                                denied = NotificationSettings.deniedPackages(context).sorted()
                            })
                        }
                    }
                }
            }

            HorizontalDivider(color = MaterialTheme.colorScheme.outlineVariant)
            Text("Never captured", style = MaterialTheme.typography.titleSmall)
            if (denied.isEmpty()) {
                Text(
                    "No apps. Use “Stop capturing” on an app or notification to add one.",
                    style = MaterialTheme.typography.bodySmall,
                    color = MaterialTheme.colorScheme.onSurfaceVariant
                )
            } else {
                FlowRow(horizontalArrangement = Arrangement.spacedBy(6.dp), verticalArrangement = Arrangement.spacedBy(6.dp)) {
                    denied.forEach { pkg ->
                        InkChip(NotificationExtractor.appName(context, pkg), onClick = {
                            NotificationSettings.allow(context, pkg)
                            denied = NotificationSettings.deniedPackages(context).sorted()
                        }, trailing = { Text("✕", style = MaterialTheme.typography.labelSmall) })
                    }
                }
            }
        }
    }
}


/**
 * The two system switches the pop-up screens need: "Display over other apps"
 * (open a screen while you're using the phone) and, on Android 14+, "Full
 * screen notifications" (turn the screen on over the lock screen).
 */
@Composable
private fun PopUpSettings() {
    val context = LocalContext.current
    var overlay by remember { mutableStateOf(io.github.ronganam.dana.SuggestionsReceiver.canPopUp(context)) }
    var fullScreen by remember { mutableStateOf(io.github.ronganam.dana.SuggestionsReceiver.canUseFullScreen(context)) }
    val lifecycle = androidx.lifecycle.compose.LocalLifecycleOwner.current.lifecycle
    DisposableEffect(lifecycle) {
        val obs = androidx.lifecycle.LifecycleEventObserver { _, e ->
            if (e == androidx.lifecycle.Lifecycle.Event.ON_RESUME) {
                overlay = io.github.ronganam.dana.SuggestionsReceiver.canPopUp(context)
                fullScreen = io.github.ronganam.dana.SuggestionsReceiver.canUseFullScreen(context)
            }
        }
        lifecycle.addObserver(obs)
        onDispose { lifecycle.removeObserver(obs) }
    }
    GlassCard(modifier = Modifier.fillMaxWidth()) {
        Column(verticalArrangement = Arrangement.spacedBy(10.dp)) {
            Text(
                "New suggestions after a call or a message, and urgent messages, open a screen so they aren't missed.",
                style = MaterialTheme.typography.bodySmall,
                color = MaterialTheme.colorScheme.onSurfaceVariant
            )
            Text(
                if (overlay) "Pop up while using the phone: allowed" else "Pop up while using the phone: off — only a notification",
                style = MaterialTheme.typography.titleSmall
            )
            if (!overlay) OutlinedButton(
                onClick = {
                    context.startActivity(
                        android.content.Intent(android.provider.Settings.ACTION_MANAGE_OVERLAY_PERMISSION,
                            "package:${context.packageName}".toUri())
                            .addFlags(android.content.Intent.FLAG_ACTIVITY_NEW_TASK)
                    )
                },
                modifier = Modifier.fillMaxWidth().heightIn(min = 48.dp)
            ) { Text("Allow “Display over other apps”") }
            Text(
                if (fullScreen) "Over the lock screen: allowed" else "Over the lock screen: off",
                style = MaterialTheme.typography.titleSmall
            )
            if (!fullScreen && android.os.Build.VERSION.SDK_INT >= 34) OutlinedButton(
                onClick = {
                    context.startActivity(
                        android.content.Intent(android.provider.Settings.ACTION_MANAGE_APP_USE_FULL_SCREEN_INTENT,
                            "package:${context.packageName}".toUri())
                            .addFlags(android.content.Intent.FLAG_ACTIVITY_NEW_TASK)
                    )
                },
                modifier = Modifier.fillMaxWidth().heightIn(min = 48.dp)
            ) { Text("Allow full-screen notifications") }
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
private fun PushSettings() {
    val context = LocalContext.current
    var status by remember { mutableStateOf(io.github.ronganam.dana.push.PushSetup.status(context)) }
    val lifecycle = androidx.lifecycle.compose.LocalLifecycleOwner.current.lifecycle
    DisposableEffect(lifecycle) {
        val obs = androidx.lifecycle.LifecycleEventObserver { _, e ->
            if (e == androidx.lifecycle.Lifecycle.Event.ON_RESUME) {
                io.github.ronganam.dana.push.PushSetup.ensureRegistered(context, force = status?.registered != true)
                status = io.github.ronganam.dana.push.PushSetup.status(context)
            }
        }
        lifecycle.addObserver(obs)
        onDispose { lifecycle.removeObserver(obs) }
    }
    // Registering answers asynchronously (the distributor, then the server): follow it while shown.
    LaunchedEffect(Unit) {
        while (true) {
            kotlinx.coroutines.delay(2_000)
            status = io.github.ronganam.dana.push.PushSetup.status(context)
        }
    }
    status?.let { PushStatusCard(it) }
}

@Composable
private fun PushStatusCard(s: io.github.ronganam.dana.push.PushStatus) {
    val context = LocalContext.current
    val unifiedPush = s.transport == io.github.ronganam.dana.push.PushTransport.UNIFIEDPUSH
    GlassCard(modifier = Modifier.fillMaxWidth()) {
        Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
            Text(
                "Dana wakes the phone with a ping that carries no content; the app then fetches what's new from your server.",
                style = MaterialTheme.typography.bodySmall,
                color = MaterialTheme.colorScheme.onSurfaceVariant
            )
            Text("Transport: ${s.transport.label}", style = MaterialTheme.typography.titleSmall)
            if (unifiedPush) {
                Text(
                    if (s.distributor != null) "Push app: ${s.distributor}" else "No push app installed",
                    style = MaterialTheme.typography.titleSmall
                )
            }
            Text(
                if (s.registered) "Registered with your server" else "Not registered with your server yet",
                style = MaterialTheme.typography.bodyMedium
            )
            Text(
                "Last ping: " + if (s.lastPingAt == 0L) "never" else android.text.format.DateUtils.getRelativeTimeSpanString(
                    s.lastPingAt, System.currentTimeMillis(), android.text.format.DateUtils.MINUTE_IN_MILLIS
                ).toString(),
                style = MaterialTheme.typography.bodyMedium
            )
            s.problem?.let { Text(it, style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.error) }
            if (unifiedPush && s.distributor == null) {
                Text(
                    "Push comes through a distributor app. Install ntfy (free, on Google Play or F-Droid) and come back: " +
                        "Dana registers with it by itself. ntfy uses the public ntfy.sh unless you point it at your own " +
                        "ntfy server. Until then nothing wakes the phone: Dana checks for reminders and alerts when you " +
                        "open it and about once an hour, so they can arrive up to an hour late.",
                    style = MaterialTheme.typography.bodySmall,
                    color = MaterialTheme.colorScheme.onSurfaceVariant
                )
                OutlinedButton(
                    onClick = {
                        fun open(uri: String) = context.startActivity(
                            Intent(Intent.ACTION_VIEW, uri.toUri()).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
                        )
                        try {
                            open(io.github.ronganam.dana.push.Distributors.NTFY_STORE)
                        } catch (e: android.content.ActivityNotFoundException) {
                            open(io.github.ronganam.dana.push.Distributors.NTFY_FDROID)
                        }
                    },
                    modifier = Modifier.fillMaxWidth().heightIn(min = 48.dp)
                ) { Text("Get ntfy") }
            }
        }
    }
}

/** The floating card (and watch card) with what's going on with the person calling. */
@Composable
private fun CallerCardSettings() {
    val context = LocalContext.current
    var enabled by remember { mutableStateOf(io.github.ronganam.dana.callcard.CallerCards.enabled(context)) }
    var missing by remember { mutableStateOf(io.github.ronganam.dana.callcard.CallerCards.missing(context)) }
    val launcher = androidx.activity.compose.rememberLauncherForActivityResult(
        androidx.activity.result.contract.ActivityResultContracts.RequestMultiplePermissions()
    ) { missing = io.github.ronganam.dana.callcard.CallerCards.missing(context) }
    // Re-check after coming back from the overlay settings screen.
    val lifecycle = androidx.lifecycle.compose.LocalLifecycleOwner.current.lifecycle
    DisposableEffect(lifecycle) {
        val obs = androidx.lifecycle.LifecycleEventObserver { _, e ->
            if (e == androidx.lifecycle.Lifecycle.Event.ON_RESUME) missing = io.github.ronganam.dana.callcard.CallerCards.missing(context)
        }
        lifecycle.addObserver(obs)
        onDispose { lifecycle.removeObserver(obs) }
    }
    GlassCard(modifier = Modifier.fillMaxWidth()) {
        Column(verticalArrangement = Arrangement.spacedBy(10.dp)) {
            Row(verticalAlignment = Alignment.CenterVertically) {
                Column(Modifier.weight(1f)) {
                    Text("Show who's calling", style = MaterialTheme.typography.titleSmall)
                    Text(
                        "When someone calls, a small card floats over the call screen (and shows on your watch) with " +
                            "what's going on with them: last call, open items, birthday. Drag it anywhere; tap it for their page.",
                        style = MaterialTheme.typography.bodySmall,
                        color = MaterialTheme.colorScheme.onSurfaceVariant
                    )
                }
                Spacer(Modifier.width(12.dp))
                Switch(checked = enabled, onCheckedChange = { enabled = it; io.github.ronganam.dana.callcard.CallerCards.setEnabled(context, it) })
            }
            if (enabled && missing.isNotEmpty()) {
                Text("Still needed: ${missing.joinToString(", ")}", style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.error)
                val perms = buildList {
                    if ("phone state" in missing) add(android.Manifest.permission.READ_PHONE_STATE)
                    if ("call log" in missing) add(android.Manifest.permission.READ_CALL_LOG)
                }
                if (perms.isNotEmpty()) {
                    OutlinedButton(onClick = { launcher.launch(perms.toTypedArray()) }, modifier = Modifier.fillMaxWidth().heightIn(min = 48.dp)) {
                        Text("Allow phone access")
                    }
                }
                if ("display over other apps" in missing) {
                    OutlinedButton(onClick = {
                        runCatching {
                            context.startActivity(Intent(Settings.ACTION_MANAGE_OVERLAY_PERMISSION, "package:${context.packageName}".toUri()))
                        }
                    }, modifier = Modifier.fillMaxWidth().heightIn(min = 48.dp)) { Text("Allow display over other apps") }
                }
            }
        }
    }
}

/** The server this phone is paired with and its device on the Devices page; Unpair, Pair again. */
@Composable
private fun PairedServerCard(viewModel: MainViewModel) {
    val config = viewModel.serverConfig
    val context = LocalContext.current
    val device = remember(config) { DevicePairing.device(context) }
    // Signed in with a token of no device (set up before pairing): the events feed said so (PairAgain).
    val pairAgain = remember(config) { PairAgain.needed(context) }
    var confirmUnpair by remember { mutableStateOf(false) }
    GlassCard(modifier = Modifier.fillMaxWidth()) {
        Column(verticalArrangement = Arrangement.spacedBy(10.dp)) {
            if (pairAgain) {
                Column(verticalArrangement = Arrangement.spacedBy(4.dp)) {
                    Text(stringResource(R.string.pair_again_title), style = MaterialTheme.typography.titleMedium,
                        color = MaterialTheme.colorScheme.error)
                    Text(stringResource(R.string.pair_again_text), style = MaterialTheme.typography.bodyMedium)
                }
                Button(
                    onClick = { viewModel.pairingController.pairAgain() },
                    modifier = Modifier.fillMaxWidth().heightIn(min = 48.dp)
                ) { Text("Pair again") }
            }
            Column(verticalArrangement = Arrangement.spacedBy(2.dp)) {
                Text(config.url, style = MaterialTheme.typography.titleSmall)
                Text(
                    pairedAsText(device),
                    style = MaterialTheme.typography.bodySmall,
                    color = MaterialTheme.colorScheme.onSurfaceVariant
                )
            }
            Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                if (!pairAgain) OutlinedButton(
                    onClick = { viewModel.pairingController.pairAgain() },
                    modifier = Modifier.weight(1f).heightIn(min = 48.dp)
                ) { Text("Pair again") }
                OutlinedButton(
                    onClick = { confirmUnpair = true },
                    modifier = Modifier.weight(1f).heightIn(min = 48.dp)
                ) { Text("Unpair", color = MaterialTheme.colorScheme.error) }
            }
        }
    }
    if (confirmUnpair) {
        AlertDialog(
            onDismissRequest = { confirmUnpair = false },
            title = { Text("Unpair this phone?") },
            text = { Text("It is removed from Dana's Devices page and stops reaching ${config.url}. Pair it again with a new code.") },
            confirmButton = {
                TextButton(onClick = { confirmUnpair = false; viewModel.pairingController.unpair() }) { Text("Unpair") }
            },
            dismissButton = { TextButton(onClick = { confirmUnpair = false }) { Text("Cancel") } }
        )
    }
}

/** "Paired as Pixel 8, Robin's device": the device's name on the Devices page and whose it is. */
internal fun pairedAsText(device: PairedDevice?): String {
    val name = device?.name?.ifBlank { null } ?: "this phone"
    val user = device?.userName.orEmpty()
    return if (user.isBlank()) "Paired as $name" else "Paired as $name, $user's device"
}
