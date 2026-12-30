package io.github.ronganam.dana.ui.screens.signals

import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.semantics.contentDescription

import android.Manifest
import android.app.TimePickerDialog
import android.content.Intent
import android.os.Build
import android.provider.Settings
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.selection.selectable
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.outlined.CheckCircle
import androidx.compose.material.icons.outlined.RadioButtonUnchecked
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.unit.dp
import androidx.lifecycle.Lifecycle
import androidx.lifecycle.LifecycleEventObserver
import androidx.lifecycle.compose.LocalLifecycleOwner
import io.github.ronganam.dana.data.gate.GateSettings
import io.github.ronganam.dana.data.signals.BluetoothChoice
import io.github.ronganam.dana.data.signals.HealthConnectState
import io.github.ronganam.dana.data.signals.LocationAccess
import io.github.ronganam.dana.data.signals.PhoneSignalStatus
import io.github.ronganam.dana.data.signals.PhoneSignals
import io.github.ronganam.dana.data.signals.SignalInfo
import io.github.ronganam.dana.data.signals.SignalSource
import io.github.ronganam.dana.data.signals.WakeWindow
import io.github.ronganam.dana.ui.components.circuit.GroupRow
import io.github.ronganam.dana.ui.components.circuit.GroupedSectionScope
import io.github.ronganam.dana.ui.screens.settings.HelpText
import io.github.ronganam.dana.ui.screens.settings.QuietAction
import io.github.ronganam.dana.ui.screens.settings.RadioRow
import io.github.ronganam.dana.ui.screens.settings.SettingsGroup
import io.github.ronganam.dana.ui.screens.settings.SettingsPageFrame
import io.github.ronganam.dana.ui.screens.settings.SwitchRow
import io.github.ronganam.dana.ui.screens.settings.TonalAction
import io.github.ronganam.dana.ui.screens.settings.ValueRow
import io.github.ronganam.dana.ui.theme.circuitColors
import io.github.ronganam.dana.ui.theme.hues
import io.github.ronganam.dana.ui.viewmodels.MainViewModel
import io.github.ronganam.dana.ui.viewmodels.SignalsController

/**
 * Settings → Signals: each signal Dana uses as a section of one tonal group.
 * Its sources are rows with their state in words ("In use · last 07:12 ·
 * unlock"), then the phone's switches with one short help line each, what
 * they still need as a warm row with Allow, and the wake window as two time
 * rows. No pills, no paragraphs.
 */
@Composable
fun SignalsScreen(viewModel: MainViewModel, onBack: () -> Unit) {
    val controller = viewModel.signalsController
    val overview by controller.overview.collectAsState()
    val failed by controller.failed.collectAsState()
    val phone by controller.phone.collectAsState()
    val addons by viewModel.addons.collectAsState()
    LaunchedEffect(Unit) { controller.refresh() }
    // Back from a system settings page (usage access, location, Bluetooth, Health Connect): read the access again.
    val lifecycle = LocalLifecycleOwner.current.lifecycle
    DisposableEffect(lifecycle) {
        val obs = LifecycleEventObserver { _, e -> if (e == Lifecycle.Event.ON_RESUME) controller.refreshPhone() }
        lifecycle.addObserver(obs)
        onDispose { lifecycle.removeObserver(obs) }
    }

    SettingsPageFrame("Signals", onBack, supporting = "When you wake, drive or arrive, Dana follows") {
        val o = overview
        if (o == null && failed) SettingsGroup {
            item {
                ValueRow(
                    "Couldn't load the signals", "Your server didn't answer.",
                    supportingColor = MaterialTheme.colorScheme.error,
                    action = { TonalAction("Try again", onClick = { controller.refresh() }) }
                )
            }
        }
        // The phone's switches show even before (or without) the server's overview.
        val signals = o?.signals ?: ORDER.map { SignalInfo(it, emptyList()) }
        val p = phone
        signals.forEach { signal ->
            val controls = when (signal.signal) {
                "wake" -> p != null || o?.wakeWindow != null
                "car", "location", "sleep" -> p != null
                else -> false
            }
            // Before the overview loads, only the signals with something to change here.
            if (o != null || controls) Column {
                SettingsGroup(signalLabel(signal.signal)) {
                    if (o != null && signal.sources.isEmpty() && !controls) item { ValueRow("No source yet", "Nothing can tell Dana this yet.") }
                    signal.sources.forEach { s -> item(key = "src_" + s.label) { SourceRow(s) } }
                    if (controls) signalControls(signal.signal, p, o?.wakeWindow, controller, home = "homeassistant" in addons)
                }
                signalHelp(signal.signal)?.let { HelpText(it, Modifier.padding(top = 8.dp)) }
            }
        }
    }
}

/** One line of help under a signal's group. */
internal fun signalHelp(signal: String): String? = when (signal) {
    "wake" -> "Your unlocks tell Dana you may be up. Only when, never which apps."
    "car" -> "Your car's Bluetooth or Android Auto. Its address stays on this phone."
    "location" -> "Dana hears that you arrived or left, never where you are."
    "sleep" -> "From Health Connect. Only when you slept is sent."
    "weather" -> "Open-Meteo, for your Home zone."
    else -> null
}

/** The phone's rows under a signal (and the wake window under wake). */
private fun GroupedSectionScope.signalControls(signal: String, p: PhoneSignalStatus?, window: WakeWindow?, controller: SignalsController, home: Boolean) {
    when (signal) {
        "wake" -> {
            if (p != null) screenTimeRows(p, controller)
            item(key = "window") { WakeWindowRows(window, controller) }
        }
        "car" -> if (p != null) item(key = "car") { CarRows(p, controller, home) }
        "location" -> if (p != null) item(key = "places") { PlacesRows(p, controller) }
        "sleep" -> if (p != null) item(key = "sleep") { SleepRows(p, controller) }
    }
}

/** The signals in the server's order (shown before the overview loads). */
private val ORDER = listOf("wake", "screen", "car", "location", "sleep", "weather")

internal fun signalLabel(signal: String): String = when (signal) {
    "wake" -> "Waking up"
    "screen" -> "Screen time"
    "car" -> "Car"
    "location" -> "Places"
    "sleep" -> "Sleep"
    "weather" -> "Weather"
    else -> signal.replace('_', ' ').replaceFirstChar { it.uppercase() }
}

/** "Last · 07:12 · unlock", "Last · Sat 21 Nov 18:40", or "Nothing yet". */
internal fun lastLine(source: SignalSource, now: java.time.ZonedDateTime = java.time.ZonedDateTime.now()): String {
    val at = source.lastAt?.let { runCatching { java.time.OffsetDateTime.parse(it) }.getOrNull() }
        ?: return "Nothing yet"
    val local = at.atZoneSameInstant(now.zone)
    val time = local.toLocalTime().withSecond(0).withNano(0).toString()
    val day = if (local.toLocalDate() == now.toLocalDate()) time
        else "${local.format(java.time.format.DateTimeFormatter.ofPattern("EEE d MMM", java.util.Locale.ENGLISH))} $time"
    return listOf("Last", day, source.detail).filter { it.isNotBlank() }.joinToString(" · ")
}

/** A source's state in words: "In use · last 07:12 · unlock", or just "Last …" / "Nothing yet". */
internal fun sourceLine(source: SignalSource, now: java.time.ZonedDateTime = java.time.ZonedDateTime.now()): String {
    val last = lastLine(source, now)
    return if (source.active) "In use · " + last.replaceFirst("Last · ", "last ").replaceFirstChar { it.lowercase() } else last
}

/** A source: its name and its state in words; the one in use leads with a done check. */
@Composable
private fun SourceRow(source: SignalSource) {
    val c = circuitColors
    GroupRow(
        source.label,
        subtitle = sourceLine(source),
        leading = {
            if (source.active) io.github.ronganam.dana.ui.screens.now.IconCircle(Icons.Outlined.CheckCircle, hues.sage, Modifier.semantics { contentDescription = "In use" })
            else io.github.ronganam.dana.ui.screens.now.IconCircle(Icons.Outlined.RadioButtonUnchecked, c.mute)
        }
    )
}

/** What a source still needs (a permission): a warm row with its one action. Not an error. */
@Composable
private fun MissingRow(title: String, line: String, action: String, onAction: () -> Unit) {
    ValueRow(title, line, supportingColor = circuitColors.warm, action = { TonalAction(action, onClick = onAction) })
}

/** "Wake from screen time": the unlocks always go; this adds the screen's on/off history (Usage access). */
private fun GroupedSectionScope.screenTimeRows(p: PhoneSignalStatus, controller: SignalsController) {
    item(key = "screen") {
        val context = LocalContext.current
        SwitchRow(
            "Wake from screen time",
            p.screenTime && p.screenTimeSupported,
            { on ->
                controller.setScreenTime(on)
                if (on && !p.usageAccess) PhoneSignals.openUsageAccess(context)
            },
            supporting = if (p.screenTimeSupported) "How long the screen stays on confirms you're up." else "Needs Android 9 or newer.",
            enabled = p.screenTimeSupported
        )
    }
    if (p.screenTime && p.screenTimeSupported && !p.usageAccess) item(key = "usage") {
        val context = LocalContext.current
        MissingRow("Usage access", "Needed: find Dana in the list and allow it.", "Allow") { PhoneSignals.openUsageAccess(context) }
    }
}

/** The wake window as two time rows (tap to change) and "Use the learned one" when set by hand. */
@Composable
private fun WakeWindowRows(window: WakeWindow?, controller: SignalsController) {
    val context = LocalContext.current
    val w = window ?: WakeWindow.DEFAULT
    fun pick(current: String, onPicked: (String) -> Unit) {
        val m = WakeWindow.minutes(current) ?: 0
        TimePickerDialog(context, { _, h, min -> onPicked(WakeWindow.hhmm(h * 60 + min)) }, m / 60, m % 60, android.text.format.DateFormat.is24HourFormat(context)).show()
    }
    Column(Modifier.fillMaxWidth()) {
    ValueRow(
        "Wake window · ${w.start} to ${w.end}",
        if (w.learned) "Learned from your mornings. A wake outside it is ignored." else "Set by you. A wake outside it is ignored.",
        action = {
            Column {
                TextButton(onClick = { pick(w.start) { controller.setWakeWindow(it, w.end) } }, modifier = Modifier.heightIn(min = 48.dp)) { Text("From ${w.start}") }
                TextButton(onClick = { pick(w.end) { controller.setWakeWindow(w.start, it) } }, modifier = Modifier.heightIn(min = 48.dp)) { Text("Until ${w.end}") }
            }
        }
    )
    if (!w.learned) Column(Modifier.fillMaxWidth().padding(start = 4.dp, bottom = 4.dp)) {
        QuietAction("Use the learned one", onClick = { controller.resetWakeWindow() })
    }
    }
}

/** The car: on/off, which paired Bluetooth device is the car, driving detection. */
@Composable
private fun CarRows(p: PhoneSignalStatus, controller: SignalsController, home: Boolean) {
    Column {
        SwitchRow("Know when I'm in the car", p.car, { controller.setCar(it) }, supporting = "Connecting counts as getting in; disconnecting as getting out.")
        if (p.car) {
            CarDeviceRow(p, controller)
            DrivingRows(p, controller)
            if (home) GateRows(p, controller)
        }
    }
}

/** "Gate button on the watch" (`data/gate/`): which gate, and from how far from home it shows. */
@Composable
private fun GateRows(p: PhoneSignalStatus, controller: SignalsController) {
    val askLocation = rememberLocationAsk(controller) { controller.setGateButton(true) }
    SwitchRow(
        "Gate button on the watch", p.gateButton,
        { on ->
            controller.setGateButton(on)
            if (on) askLocation(p.location)
        },
        supporting = "One big button when you drive home or get in the car there."
    )
    if (p.gateButton) GateChoices(p, controller, askLocation)
}

@Composable
private fun GateChoices(p: PhoneSignalStatus, controller: SignalsController, askLocation: (LocationAccess) -> Unit) {
    var picking by remember { mutableStateOf(false) }
    var distance by remember { mutableStateOf(false) }
    ValueRow("The gate", p.gate ?: "None chosen yet", supportingColor = if (p.gate == null) circuitColors.warm else androidx.compose.ui.graphics.Color.Unspecified, action = {
        TextButton(onClick = { controller.loadGates(); picking = true }, modifier = Modifier.heightIn(min = 48.dp)) { Text(if (p.gate == null) "Choose" else "Change") }
    })
    ValueRow("Show it from", "${p.gateDistanceM} m from home", action = {
        TextButton(onClick = { distance = true }, modifier = Modifier.heightIn(min = 48.dp)) { Text("Change") }
    })
    if (p.location != LocationAccess.ALWAYS) MissingRow("Location all the time", "Needed to see that you're nearly home.", "Allow") { askLocation(p.location) }
    if (picking) {
        val gates by controller.gates.collectAsState()
        ChoiceDialog(
            "Which gate?", gates.orEmpty().map { it.name }, gates.orEmpty().indexOfFirst { it.name == p.gate },
            empty = if (gates == null) "Reading Home Assistant…" else "Home Assistant has no gate, door or other cover.",
            onPick = { i -> picking = false; gates?.getOrNull(i)?.let(controller::setGate) }, onDismiss = { picking = false }
        )
    }
    if (distance) ChoiceDialog(
        "Show the button from", GateSettings.DISTANCES.map { "$it m" }, GateSettings.DISTANCES.indexOf(p.gateDistanceM), empty = "",
        onPick = { distance = false; controller.setGateDistance(GateSettings.DISTANCES[it]) }, onDismiss = { distance = false }
    )
}

@Composable
private fun ChoiceDialog(title: String, choices: List<String>, selected: Int, empty: String, onPick: (Int) -> Unit, onDismiss: () -> Unit) {
    AlertDialog(
        onDismissRequest = onDismiss,
        title = { Text(title) },
        text = {
            Column(Modifier.verticalScroll(rememberScrollState())) {
                if (choices.isEmpty()) Text(empty)
                choices.forEachIndexed { i, name -> RadioRow(name, i == selected, { onPick(i) }) }
            }
        },
        confirmButton = { TextButton(onClick = onDismiss) { Text("Cancel") } }
    )
}

/** "Detect driving": Activity Recognition for a car without Bluetooth (Physical activity asked on Android 10+). */
@Composable
private fun DrivingRows(p: PhoneSignalStatus, controller: SignalsController) {
    // Asked only with the switch on: register again now that it may be allowed.
    val activity = rememberLauncherForActivityResult(ActivityResultContracts.RequestPermission()) { controller.setDriving(true) }
    fun ask() { if (Build.VERSION.SDK_INT >= 29) activity.launch(Manifest.permission.ACTIVITY_RECOGNITION) }
    SwitchRow(
        "Detect driving", p.driving,
        { on ->
            controller.setDriving(on)
            if (on && !p.activityAllowed) ask()
        },
        supporting = "For a car without Bluetooth. No location needed."
    )
    if (p.driving && !p.activityAllowed) MissingRow("Physical activity", "Needed to notice driving.", "Allow") { ask() }
}

/** "Your car": the paired device that counts, chosen from a list (Nearby devices asked first on Android 12+). */
@Composable
private fun CarDeviceRow(p: PhoneSignalStatus, controller: SignalsController) {
    val context = LocalContext.current
    var picking by remember { mutableStateOf(false) }
    val bluetooth = rememberLauncherForActivityResult(ActivityResultContracts.RequestPermission()) { granted ->
        controller.refreshPhone()
        if (granted) picking = true
    }
    ValueRow(
        "Your car",
        p.carDevice ?: "No Bluetooth device chosen: only Android Auto counts",
        action = {
            TextButton(onClick = {
                if (!p.bluetoothAllowed && Build.VERSION.SDK_INT >= 31) bluetooth.launch(Manifest.permission.BLUETOOTH_CONNECT) else picking = true
            }, modifier = Modifier.heightIn(min = 48.dp)) { Text(if (p.carDevice == null) "Choose" else "Change") }
        }
    )
    if (picking) CarPicker(controller.pairedDevices(), current = p.carDevice, onPick = { picking = false; controller.setCarDevice(it) },
        onPair = {
            picking = false
            runCatching { context.startActivity(Intent(Settings.ACTION_BLUETOOTH_SETTINGS).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)) }
        }, onDismiss = { picking = false })
}

@Composable
private fun CarPicker(devices: List<BluetoothChoice>, current: String?, onPick: (BluetoothChoice?) -> Unit, onPair: () -> Unit, onDismiss: () -> Unit) {
    AlertDialog(
        onDismissRequest = onDismiss,
        title = { Text("Which is your car?") },
        text = {
            Column(Modifier.verticalScroll(rememberScrollState())) {
                if (devices.isEmpty()) Text("No paired Bluetooth devices. Pair your car in Bluetooth settings first.")
                devices.forEach { d ->
                    androidx.compose.foundation.layout.Row(
                        Modifier.fillMaxWidth().heightIn(min = 48.dp).selectable(selected = d.name == current, role = Role.RadioButton) { onPick(d) },
                        verticalAlignment = androidx.compose.ui.Alignment.CenterVertically
                    ) {
                        androidx.compose.material3.RadioButton(selected = d.name == current, onClick = null)
                        Text(d.name, style = MaterialTheme.typography.bodyLarge, modifier = Modifier.padding(start = 12.dp))
                    }
                }
            }
        },
        confirmButton = { TextButton(onClick = onPair) { Text("Bluetooth settings") } },
        dismissButton = {
            if (current != null) TextButton(onClick = { onPick(null) }) { Text("No device") }
            else TextButton(onClick = onDismiss) { Text("Cancel") }
        }
    )
}

/** Asks for location all the time, in Android's two steps; [onAsked] after the last one, allowed or not. */
@Composable
private fun rememberLocationAsk(controller: SignalsController, onAsked: () -> Unit): (LocationAccess) -> Unit {
    var explainBackground by remember { mutableStateOf(false) }
    val background = rememberLauncherForActivityResult(ActivityResultContracts.RequestPermission()) { onAsked() }
    val foreground = rememberLauncherForActivityResult(ActivityResultContracts.RequestMultiplePermissions()) { result ->
        controller.refreshPhone()
        if (result[Manifest.permission.ACCESS_FINE_LOCATION] == true) {
            if (Build.VERSION.SDK_INT >= 29) explainBackground = true else onAsked()
        }
    }
    if (explainBackground) AlertDialog(
        onDismissRequest = { explainBackground = false },
        title = { Text("Allow location all the time") },
        text = {
            Text(
                if (Build.VERSION.SDK_INT >= 30) "On the next screen choose “Allow all the time”. The phone then notices where you arrive even while Dana is closed."
                else "Choose “Allow all the time” so the phone notices where you arrive even while Dana is closed."
            )
        },
        confirmButton = {
            TextButton(onClick = {
                explainBackground = false
                if (Build.VERSION.SDK_INT >= 29) background.launch(Manifest.permission.ACCESS_BACKGROUND_LOCATION)
            }) { Text("Continue") }
        },
        dismissButton = { TextButton(onClick = { explainBackground = false }) { Text("Not now") } }
    )
    return { access ->
        when (access) {
            LocationAccess.NONE -> foreground.launch(arrayOf(Manifest.permission.ACCESS_FINE_LOCATION, Manifest.permission.ACCESS_COARSE_LOCATION))
            LocationAccess.WHILE_IN_USE -> explainBackground = true
            LocationAccess.ALWAYS -> Unit
        }
    }
}

/** Places: geofences for the zones, which need location all the time (asked in two steps). */
@Composable
private fun PlacesRows(p: PhoneSignalStatus, controller: SignalsController) {
    val ask = rememberLocationAsk(controller) { controller.setPlaces(true) }
    Column {
        SwitchRow(
            "Place reminders", p.places,
            { on ->
                controller.setPlaces(on)
                if (on) ask(p.location)
            },
            supporting = when {
                !p.places -> "Arriving at or leaving your places fires their reminders."
                p.location == LocationAccess.ALWAYS -> if (p.fences == 1) "Watching 1 place" else "Watching ${p.fences} places"
                else -> "Arriving at or leaving your places fires their reminders."
            }
        )
        if (p.places) when (p.location) {
            LocationAccess.NONE -> MissingRow("Location", "Needed to notice arrivals.", "Allow") { ask(p.location) }
            LocationAccess.WHILE_IN_USE -> MissingRow("Location all the time", "Without it, arrivals are missed while Dana is closed.", "Allow") { ask(p.location) }
            LocationAccess.ALWAYS -> Unit
        }
    }
}

/** "Wake from sleep data": Health Connect's sleep sessions, with what Health Connect still needs. */
@Composable
private fun SleepRows(p: PhoneSignalStatus, controller: SignalsController) {
    val context = LocalContext.current
    val permissions = rememberLauncherForActivityResult(PhoneSignals.sleepPermissionContract()) { controller.refreshPhone() }
    fun ask() = permissions.launch(PhoneSignals.sleepPermissions(context))
    val supported = p.healthConnect != HealthConnectState.UNSUPPORTED
    val state = when {
        !supported -> "Health Connect isn't available on this phone."
        !p.sleep -> "A night's sleep ending in your wake window is when you woke."
        p.healthConnect == HealthConnectState.AVAILABLE && p.sleepAllowed && p.sleepBackgroundSupported && p.sleepBackground -> "Reading sleep from Health Connect"
        p.healthConnect == HealthConnectState.AVAILABLE && p.sleepAllowed && !p.sleepBackgroundSupported -> "Read while Dana is open"
        else -> "A night's sleep ending in your wake window is when you woke."
    }
    Column {
        SwitchRow(
            "Wake from sleep data", p.sleep && supported,
            { on ->
                controller.setSleep(on)
                if (on) when (p.healthConnect) {
                    HealthConnectState.NEEDS_UPDATE -> PhoneSignals.openHealthConnectInstall(context)
                    HealthConnectState.AVAILABLE -> if (!p.sleepAllowed) ask()
                    HealthConnectState.UNSUPPORTED -> Unit
                }
            },
            supporting = state,
            enabled = supported
        )
        if (p.sleep) when (p.healthConnect) {
            HealthConnectState.UNSUPPORTED -> Unit
            HealthConnectState.NEEDS_UPDATE -> MissingRow(
                "Health Connect", if (Build.VERSION.SDK_INT >= 34) "Needs an update." else "Needs the app, installed and up to date.",
                if (Build.VERSION.SDK_INT >= 34) "Update" else "Get it"
            ) { PhoneSignals.openHealthConnectInstall(context) }
            HealthConnectState.AVAILABLE -> when {
                !p.sleepAllowed -> MissingRow("Health Connect", "Needs permission to read sleep.", "Allow") { ask() }
                p.sleepBackgroundSupported && !p.sleepBackground ->
                    MissingRow("Reading in the background", "So your wake counts before you open Dana.", "Allow") { ask() }
                else -> Unit
            }
        }
    }
}
