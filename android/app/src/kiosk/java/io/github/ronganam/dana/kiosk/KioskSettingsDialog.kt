package io.github.ronganam.dana.kiosk

import android.content.Intent
import android.provider.Settings
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.widthIn
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.LinearProgressIndicator
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Slider
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableFloatStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.compose.ui.window.Dialog
import androidx.compose.ui.window.DialogProperties
import io.github.ronganam.dana.BuildConfig
import io.github.ronganam.dana.data.network.ServerConfig
import io.github.ronganam.dana.data.pairing.DevicePairing
import io.github.ronganam.dana.data.pairing.PairedDevice
import io.github.ronganam.dana.ui.components.circuit.GroupedSection
import io.github.ronganam.dana.ui.theme.circuitColors
import io.github.ronganam.dana.ui.theme.hues
import io.github.ronganam.dana.ui.theme.tabular
import io.github.ronganam.dana.wake.DanaSpeaker
import io.github.ronganam.dana.wake.GainStream
import io.github.ronganam.dana.wake.MicHub
import io.github.ronganam.dana.wake.WakeBus
import io.github.ronganam.dana.wake.WakePrefs

/**
 * The tablet's hidden settings (five taps in the top-left corner): the page
 * title and the app's state, then sections of tonal groups (This tablet,
 * Dashboard, Wake word, Voice, Open), and at the bottom Unpair (error text),
 * Cancel and Save & reload, the one filled button. Targets are 64dp.
 */
@Composable
fun KioskSettingsDialog(
    speaker: DanaSpeaker,
    onDismiss: () -> Unit,
    onSaved: () -> Unit,
    onTestWake: () -> Unit,
    onUnpair: () -> Unit,
) {
    val context = LocalContext.current
    val server = remember { ServerConfig.load(context) }
    var device by remember { mutableStateOf(DevicePairing.device(context)) }
    var confirmUnpair by remember { mutableStateOf(false) }
    LaunchedEffect(Unit) { DevicePairing.refresh(context)?.let { device = it } }
    var path by remember { mutableStateOf(KioskPrefs.dashboardPath(context)) }
    var threshold by remember { mutableFloatStateOf(WakePrefs.threshold(context)) }
    var speak by remember { mutableStateOf(WakePrefs.speakReplies(context)) }
    var followUp by remember { mutableStateOf(WakePrefs.followUp(context)) }

    val level by MicHub.level.collectAsState()
    val score by WakeBus.score.collectAsState()
    val status by WakeBus.status.collectAsState()
    val c = circuitColors

    Dialog(onDismissRequest = onDismiss, properties = DialogProperties(usePlatformDefaultWidth = false)) {
        Column(
            Modifier.widthIn(max = 680.dp).fillMaxWidth().padding(24.dp)
                .background(MaterialTheme.colorScheme.surface, RoundedCornerShape(28.dp))
                .verticalScroll(rememberScrollState())
                .padding(28.dp),
            verticalArrangement = Arrangement.spacedBy(24.dp)
        ) {
            Column {
                Text("Settings", style = MaterialTheme.typography.headlineMedium.copy(fontWeight = FontWeight.SemiBold), color = c.ink)
                Text("Dana kiosk ${BuildConfig.VERSION_NAME} · $status", style = MaterialTheme.typography.bodyLarge, color = c.inkSoft)
            }

            GroupedSection(title = "This tablet") {
                item { PairedAs(device, server) }
            }

            GroupedSection(title = "Dashboard") {
                item {
                    OutlinedTextField(
                        path, { path = it }, label = { Text("Dashboard path") }, singleLine = true,
                        textStyle = MaterialTheme.typography.bodyLarge.copy(fontSize = 18.sp),
                        modifier = Modifier.fillMaxWidth().heightIn(min = KioskSize.target).padding(horizontal = 16.dp, vertical = 12.dp)
                    )
                }
            }

            GroupedSection(title = "Wake word", meta = "Fires at %.2f".format(threshold)) {
                item {
                    Column(Modifier.padding(horizontal = 20.dp, vertical = 12.dp)) {
                        Text("Sensitivity", style = MaterialTheme.typography.titleMedium.copy(fontSize = 18.sp), color = c.ink)
                        Text("Lower fires more easily; higher needs a clearer “Hey Dana”.", style = MaterialTheme.typography.bodyMedium, color = c.inkSoft)
                        Slider(value = threshold, onValueChange = { threshold = it }, valueRange = 0.2f..0.9f,
                            modifier = Modifier.fillMaxWidth().heightIn(min = KioskSize.target))
                    }
                }
                item {
                    // The accent below the threshold, done-green once the score would fire (the words say it too).
                    val h = hues
                    val fires = score >= threshold
                    Meter(
                        "Live score", "%.2f%s".format(score, if (fires) " · would fire" else ""),
                        score.coerceIn(0f, 1f), if (fires) h.sage else c.accent
                    )
                }
                item {
                    val gain = GainStream.gainFor(level.noiseFloor)
                    Meter(
                        "Microphone",
                        "level %.0f · room %.0f · gain %.1f× · speech above %.0f".format(
                            level.rms, level.noiseFloor, gain, GainStream.thresholdFor(level.noiseFloor) / gain),
                        (level.rms / 3000.0).toFloat().coerceIn(0f, 1f), c.accent
                    )
                }
            }

            GroupedSection(title = "Voice") {
                item {
                    KioskSwitchRow(
                        "Speak replies", speak,
                        supporting = if (speaker.hebrewAvailable) null
                        else "No Hebrew voice: Hebrew replies show but aren't spoken. Install Speech Services by Google and pick it as the speech engine.",
                    ) { speak = it }
                }
                item { KioskSwitchRow("Listen for a follow-up after replying", followUp) { followUp = it } }
            }

            GroupedSection(title = "Open") {
                item {
                    Row(Modifier.fillMaxWidth().padding(12.dp), horizontalArrangement = Arrangement.spacedBy(12.dp)) {
                        KioskButton("Assistant", Modifier.weight(1f), onClick = onTestWake)
                        KioskButton("Home app", Modifier.weight(1f)) {
                            context.startActivity(Intent(Settings.ACTION_HOME_SETTINGS).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK))
                        }
                        KioskButton("Android settings", Modifier.weight(1f)) {
                            context.startActivity(Intent(Settings.ACTION_SETTINGS).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK))
                        }
                    }
                }
            }

            Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                if (server.isConfigured) KioskButton("Unpair", emphasis = KioskEmphasis.TEXT, color = MaterialTheme.colorScheme.error) {
                    confirmUnpair = true
                }
                Spacer(Modifier.weight(1f))
                KioskButton("Cancel", emphasis = KioskEmphasis.TEXT, onClick = onDismiss)
                KioskButton("Save & reload", emphasis = KioskEmphasis.FILLED) {
                    KioskPrefs.save(context, path, threshold, speak, followUp)
                    onSaved()
                }
            }
        }
    }
    if (confirmUnpair) {
        AlertDialog(
            onDismissRequest = { confirmUnpair = false },
            title = { Text("Unpair this tablet?") },
            text = { Text("It is removed from Dana's devices and its token stops working. Pair it again with a new code.") },
            confirmButton = {
                TextButton(onClick = { confirmUnpair = false; onUnpair() }, modifier = Modifier.heightIn(min = KioskSize.target)) {
                    Text("Unpair", color = MaterialTheme.colorScheme.error)
                }
            },
            dismissButton = {
                TextButton(onClick = { confirmUnpair = false }, modifier = Modifier.heightIn(min = KioskSize.target)) { Text("Keep it paired") }
            },
        )
    }
}

/** A live meter row: its name and value in words, then the bar. */
@Composable
private fun Meter(title: String, value: String, progress: Float, color: androidx.compose.ui.graphics.Color) {
    val c = circuitColors
    Column(Modifier.fillMaxWidth().heightIn(min = KioskSize.target).padding(horizontal = 20.dp, vertical = 12.dp)) {
        Row(verticalAlignment = Alignment.Bottom) {
            Text(title, style = MaterialTheme.typography.titleMedium.copy(fontSize = 18.sp), color = c.ink)
            Spacer(Modifier.weight(1f))
            Text(value, style = MaterialTheme.typography.bodyMedium.tabular(), color = c.inkSoft, maxLines = 1)
        }
        Spacer(Modifier.height(10.dp))
        LinearProgressIndicator(
            progress = { progress }, modifier = Modifier.fillMaxWidth().height(8.dp),
            color = color, trackColor = MaterialTheme.colorScheme.surfaceContainerHighest, drawStopIndicator = {}
        )
    }
}

@Composable
private fun PairedAs(device: PairedDevice?, server: ServerConfig) {
    if (server.isConfigured) {
        val whose = device?.userName?.takeIf { it.isNotBlank() }?.let { "$it's device · " }.orEmpty()
        Column {
            KioskInfoRow(device?.summary?.ifBlank { null } ?: "Paired", whose + server.url)
            Text("Rename it or change its room and role on Dana's Devices page.", style = MaterialTheme.typography.bodyMedium,
                color = circuitColors.inkSoft, modifier = Modifier.padding(start = 20.dp, end = 20.dp, bottom = 14.dp))
        }
    } else {
        KioskInfoRow("Not paired", "Pair it with a code from Dana's Devices page.")
    }
}
