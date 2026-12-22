package io.github.ronganam.dana.tv

import android.content.Context
import androidx.compose.foundation.Image
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.lazy.LazyRow
import androidx.compose.foundation.lazy.grid.GridCells
import androidx.compose.foundation.lazy.grid.LazyVerticalGrid
import androidx.compose.foundation.lazy.grid.items
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.lazy.itemsIndexed
import androidx.compose.foundation.lazy.rememberLazyListState
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.rounded.Add
import androidx.compose.material.icons.rounded.Apps
import androidx.compose.material.icons.rounded.Dashboard
import androidx.compose.material.icons.rounded.Mic
import androidx.compose.material.icons.rounded.Settings
import androidx.compose.material.icons.rounded.Videocam
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.produceState
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.focus.FocusRequester
import androidx.compose.ui.graphics.ImageBitmap
import androidx.compose.ui.graphics.asImageBitmap
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.window.Dialog
import io.github.ronganam.dana.data.pairing.DevicePairing
import io.github.ronganam.dana.data.pairing.PairedDevice
import io.github.ronganam.dana.ui.screens.now.HomeModel as HomeTiles
import io.github.ronganam.dana.ui.screens.now.vector
import io.github.ronganam.dana.ui.theme.circuitColors
import io.github.ronganam.dana.wake.WakeBus
import kotlinx.coroutines.delay
import org.json.JSONObject
import java.time.LocalDateTime
import java.time.format.DateTimeFormatter
import java.util.Locale

/** An app's banner (320×180 px at xhdpi): Android TV's standard tile. */
val TILE_W = 160.dp
val TILE_H = 90.dp
/** A home control's and the dashboard's tile: the 4-up width of the TV grid. */
private val CONTROL_W = 196.dp
private val CONTROL_H = 100.dp
/** A camera's snapshot, 16:9. */
private val CAMERA_W = 178.dp
private val CAMERA_H = 100.dp
/** The day beside the rows, the safe margin included. */
private val DAY_W = 318.dp
private val ROW_PAD = PaddingValues(horizontal = TvSafe.x, vertical = 6.dp)

/**
 * Dana TV's home: the clock and the two header actions, then rows that scroll
 * with focus (categories go down, items go across): Apps, Home (this TV's
 * dashboard, then its Home Assistant controls) and Cameras; the day at the
 * other side ([TvDayColumn]).
 */
@Composable
fun HomeScreen(
    model: HomeModel,
    firstApp: FocusRequester,
    onAllApps: () -> Unit,
    onSettings: () -> Unit,
    onAskDana: () -> Unit,
    onDashboard: () -> Unit,
) {
    val settings by TvConfig.settings.collectAsState()
    val apps = model.apps
    val favorites = remember(apps, settings.favorites) {
        settings.favorites.mapNotNull { pkg -> apps.firstOrNull { it.pkg == pkg } }
    }
    var climateFor by remember { mutableStateOf<String?>(null) }
    val appsRow = rememberLazyListState()

    // On every Home press, and once the favourites have loaded (focus lands before they exist).
    LaunchedEffect(model.homeRequests, favorites.firstOrNull()?.pkg) {
        if (model.homeRequests > 0) {
            appsRow.scrollToItem(0)
            runCatching { firstApp.requestFocus() }
        }
    }

    Column(Modifier.fillMaxSize().background(MaterialTheme.colorScheme.background).padding(top = TvSafe.y)) {
        Header(onAskDana = onAskDana, onSettings = onSettings)
        Spacer(Modifier.height(18.dp))
        Row(Modifier.weight(1f)) {
            // The home at one side; scrolls when focus moves to a row below the screen (more rows than fit at 540 dp).
            Column(Modifier.weight(1f).verticalScroll(rememberScrollState()).padding(bottom = TvSafe.y)) {
                TvSection("Apps", Modifier.padding(horizontal = TvSafe.x))
                LazyRow(state = appsRow, contentPadding = ROW_PAD, horizontalArrangement = Arrangement.spacedBy(TvSafe.gap)) {
                    itemsIndexed(favorites, key = { _, a -> a.pkg }) { i, app ->
                        AppTile(app, if (i == 0) firstApp else null) { TvApps.launch(model.context, app.pkg) }
                    }
                    item(key = "_all") {
                        FocusTile(Modifier.size(TILE_W, TILE_H), focusRequester = if (favorites.isEmpty()) firstApp else null, onClick = onAllApps) { focused ->
                            Column(Modifier.align(Alignment.Center), horizontalAlignment = Alignment.CenterHorizontally) {
                                Icon(Icons.Rounded.Apps, null, Modifier.size(26.dp),
                                    tint = if (focused) MaterialTheme.colorScheme.primary else MaterialTheme.colorScheme.onSurfaceVariant)
                                Spacer(Modifier.height(4.dp))
                                Text("All apps", style = TvType.name, color = MaterialTheme.colorScheme.onSurface)
                                Text("${apps.size} installed", style = TvType.small, color = circuitColors.inkSoft)
                            }
                        }
                    }
                }
                Spacer(Modifier.height(14.dp))

                TvSection("Home", Modifier.padding(horizontal = TvSafe.x), trailing = model.haError, warn = model.haError != null)
                LazyRow(contentPadding = ROW_PAD, horizontalArrangement = Arrangement.spacedBy(TvSafe.gap)) {
                    item(key = "_dashboard") { DashboardTile(onDashboard) }
                    items(settings.entities, key = { it }) { id ->
                        val entity = model.entities[id]
                        ControlTile(id, entity) {
                            if (entity?.domain == "climate") climateFor = id else model.runPrimary(id)
                        }
                    }
                    if (settings.entities.isEmpty()) item(key = "_add_controls") {
                        HintTile("Add controls", "Lights, AC, blinds…", Icons.Rounded.Add, onSettings)
                    }
                }
                Spacer(Modifier.height(14.dp))

                TvSection("Cameras", Modifier.padding(horizontal = TvSafe.x), trailing = pipHint(settings))
                val showing by CameraPip.showing.collectAsState()
                LazyRow(contentPadding = ROW_PAD, horizontalArrangement = Arrangement.spacedBy(TvSafe.gap)) {
                    items(settings.cameras, key = { it.id }) { cam ->
                        CameraTile(model, cam, live = showing == cam.id) { CameraPip.toggle(model.context, cam.id) }
                    }
                    if (settings.cameras.isEmpty()) item(key = "_add_cameras") {
                        HintTile("Add cameras", "From your Frigate", Icons.Rounded.Videocam, onSettings)
                    }
                }
            }
            // The day at the other (once it is known).
            model.day?.let { TvDayColumn(it, Modifier.width(DAY_W).padding(start = 20.dp, end = TvSafe.x)) }
        }
    }

    climateFor?.let { id ->
        model.entities[id]?.let { ClimateDialog(model, it) { climateFor = null } } ?: run { climateFor = null }
    }
}

/**
 * The clock (the brand moment, in the sans display) with the day and date, and
 * at the end the wake word's state and the two actions: Ask Dana (the one
 * filled button) and Settings (tonal).
 */
@Composable
private fun Header(onAskDana: () -> Unit, onSettings: () -> Unit) {
    val now by produceState(LocalDateTime.now()) {
        while (true) {
            value = LocalDateTime.now()
            delay((60 - value.second).coerceAtLeast(1) * 1000L)
        }
    }
    val listening by WakeBus.listening.collectAsState()
    val c = circuitColors
    Row(Modifier.fillMaxWidth().padding(horizontal = TvSafe.x), verticalAlignment = Alignment.CenterVertically) {
        Text(now.format(DateTimeFormatter.ofPattern("HH:mm")), style = TvType.clock, color = MaterialTheme.colorScheme.onSurface)
        Column(Modifier.padding(start = 18.dp)) {
            Text(now.format(DateTimeFormatter.ofPattern("EEEE", Locale.ENGLISH)), style = TvType.name,
                color = MaterialTheme.colorScheme.onSurface)
            Text(now.format(DateTimeFormatter.ofPattern("d MMMM", Locale.ENGLISH)), style = TvType.body, color = c.inkSoft)
        }
        Spacer(Modifier.weight(1f))
        Text(if (listening) "Say “Hey Dana”" else "Wake word is off", style = TvType.small,
            color = if (listening) c.inkSoft else MaterialTheme.colorScheme.error)
        Spacer(Modifier.width(18.dp))
        ChipRow {
            TvButton("Ask Dana", primary = true, icon = Icons.Rounded.Mic, onClick = onAskDana)
            TvButton("Settings", icon = Icons.Rounded.Settings, onClick = onSettings)
        }
    }
}

/** The Home row's first tile: this TV's own dashboard (chosen on the web, Devices → the TV). */
@Composable
private fun DashboardTile(onClick: () -> Unit) {
    val context = LocalContext.current
    val device = remember { DevicePairing.device(context) }
    val c = circuitColors
    FocusTile(Modifier.size(CONTROL_W, CONTROL_H), background = MaterialTheme.colorScheme.surfaceContainerHigh, onClick = onClick) { _ ->
        Column(Modifier.fillMaxSize().padding(horizontal = 16.dp, vertical = 12.dp)) {
            Icon(Icons.Rounded.Dashboard, null, Modifier.size(26.dp), tint = c.accent)
            Spacer(Modifier.weight(1f))
            Text("Dashboard", style = TvType.name, color = c.ink, maxLines = 1)
            Text(dashboardCaption(device), style = TvType.small, color = c.inkSoft, maxLines = 1, overflow = TextOverflow.Ellipsis)
        }
    }
}

/** An empty row's tile: what to add, opening Settings. */
@Composable
private fun HintTile(title: String, caption: String, icon: ImageVector, onClick: () -> Unit) {
    val c = circuitColors
    FocusTile(Modifier.size(CONTROL_W, CONTROL_H), background = MaterialTheme.colorScheme.surfaceContainerLow, onClick = onClick) { focused ->
        Column(Modifier.fillMaxSize().padding(horizontal = 16.dp, vertical = 12.dp)) {
            Icon(icon, null, Modifier.size(26.dp), tint = if (focused) c.accent else c.inkSoft)
            Spacer(Modifier.weight(1f))
            Text(title, style = TvType.name, color = c.ink)
            Text(caption, style = TvType.small, color = c.inkSoft, maxLines = 1)
        }
    }
}

/** "Living room": the TV's room or role, or the default preset's name. */
private fun dashboardCaption(device: PairedDevice?): String =
    device?.room?.takeIf { it.isNotBlank() }
        ?: device?.role?.takeIf { it.isNotBlank() }?.let { PairedDevice.roleLabel(it) }
        ?: "Living room"

@Composable
fun AppTile(app: TvApp, focusRequester: FocusRequester?, modifier: Modifier = Modifier, marked: Boolean = false, onClick: () -> Unit) {
    val context = LocalContext.current
    val banner by produceState<ImageBitmap?>(null, app.pkg) { value = TvApps.banner(context, app) }
    val hasBanner = remember(app.pkg) { TvApps.hasBanner(context, app) }
    FocusTile(modifier.size(TILE_W, TILE_H), shape = RoundedCornerShape(12.dp), focusRequester = focusRequester, onClick = onClick) { _ ->
        banner?.let { Image(it, app.label, Modifier.fillMaxSize(), contentScale = ContentScale.Crop) }
        if (!hasBanner) {
            Text(app.label, Modifier.align(Alignment.BottomCenter).padding(bottom = 8.dp, start = 8.dp, end = 8.dp),
                style = TvType.small, color = MaterialTheme.colorScheme.onSurface, maxLines = 1,
                overflow = TextOverflow.Ellipsis, textAlign = TextAlign.Center)
        }
        if (marked) Box(Modifier.align(Alignment.TopEnd).padding(8.dp).size(10.dp)
            .background(MaterialTheme.colorScheme.primary, CircleShape))
    }
}

/** What a control's second line says: its state in words. */
private fun stateWords(entity: HaEntity?): String = when {
    entity == null -> "…"
    !entity.available -> "Not available"
    else -> entity.displayState()
}

/**
 * A Home Assistant control as the phone and the web draw a home tile
 * (`docs/design.md`, "Home controls"): the domain's glyph, the name and the
 * state in words (with a detail such as the room's temperature). On = the
 * accent container with the glyph and the state in the accent; off = the plain
 * surface. Opaque colours only, nothing moves but focus. OK runs its action
 * (the climate opens its dialog).
 */
@Composable
private fun ControlTile(id: String, entity: HaEntity?, onClick: () -> Unit) {
    val c = circuitColors
    val on = entity?.active == true
    val domain = entity?.domain ?: id.substringBefore('.')
    FocusTile(
        Modifier.size(CONTROL_W, CONTROL_H),
        background = if (on) c.accentTonal else MaterialTheme.colorScheme.surfaceContainer,
        onClick = onClick,
    ) { _ ->
        Column(Modifier.fillMaxSize().padding(horizontal = 16.dp, vertical = 12.dp)) {
            Row(verticalAlignment = Alignment.CenterVertically) {
                Icon(HomeTiles.glyph(domain).vector(), null, Modifier.size(26.dp), tint = if (on) c.accent else c.inkSoft)
                Spacer(Modifier.weight(1f))
                entity?.detail()?.let {
                    Text(it, Modifier.padding(start = 8.dp), style = TvType.small, color = if (on) c.onAccentTonal else c.inkSoft,
                        maxLines = 1, overflow = TextOverflow.Ellipsis)
                }
            }
            Spacer(Modifier.weight(1f))
            Text(entity?.name ?: id, style = TvType.name, color = c.ink, maxLines = 1, overflow = TextOverflow.Ellipsis)
            Text(stateWords(entity), style = TvType.small.copy(fontWeight = androidx.compose.ui.text.font.FontWeight.Medium),
                color = if (on) c.accent else c.inkSoft, maxLines = 1, overflow = TextOverflow.Ellipsis)
        }
    }
}

@Composable
private fun CameraTile(model: HomeModel, cam: Camera, live: Boolean, onClick: () -> Unit) {
    var focused by remember { mutableStateOf(false) }
    val context = LocalContext.current
    val shot by produceState<ImageBitmap?>(null, cam.snapshotEntity, model.resumed, focused) {
        val entity = cam.snapshotEntity ?: return@produceState
        while (model.resumed) {
            runCatching { HaClient.snapshot(context, entity, 400) }.getOrNull()?.let { value = it.asImageBitmap() }
            delay(if (focused) 3_000 else 20_000)
        }
    }
    val c = circuitColors
    FocusTile(Modifier.size(CAMERA_W, CAMERA_H), onFocus = { focused = it }, onClick = onClick) { _ ->
        shot?.let { Image(it, cam.name, Modifier.fillMaxSize(), contentScale = ContentScale.Crop) }
        if (shot == null) Icon(Icons.Rounded.Videocam, null, Modifier.align(Alignment.Center).size(28.dp), tint = c.inkSoft)
        // An opaque label (no alpha layer over the picture): the camera's name, and "Showing" while its window is up.
        Row(
            Modifier.align(Alignment.BottomStart).padding(8.dp)
                .background(MaterialTheme.colorScheme.background, RoundedCornerShape(8.dp)).padding(horizontal = 10.dp, vertical = 3.dp),
            verticalAlignment = Alignment.CenterVertically
        ) {
            Text(cam.name, style = TvType.small, color = c.ink, maxLines = 1)
            if (live) {
                Spacer(Modifier.width(8.dp))
                Text("Showing", style = TvType.small, color = c.accent, maxLines = 1)
            }
        }
    }
}

@Composable
private fun ClimateDialog(model: HomeModel, entity: HaEntity, onDismiss: () -> Unit) {
    val first = remember { FocusRequester() }
    val step = entity.attrs.optDouble("target_temp_step").takeIf { !it.isNaN() && it > 0 } ?: 1.0
    val min = entity.attrs.optDouble("min_temp", 16.0)
    val max = entity.attrs.optDouble("max_temp", 30.0)
    var target by remember(entity.entityId) { mutableStateOf(entity.attrs.optDouble("temperature").takeIf { !it.isNaN() } ?: 24.0) }
    var mode by remember(entity.entityId) { mutableStateOf(entity.state) }
    val modes = entity.attrs.optJSONArray("hvac_modes")?.let { a -> List(a.length()) { a.getString(it) } }
        ?: listOf("off", "cool", "heat")

    // Send the temperature once the remote has been still for a moment.
    var pendingTemp by remember { mutableStateOf<Double?>(null) }
    LaunchedEffect(pendingTemp) {
        val t = pendingTemp ?: return@LaunchedEffect
        delay(700)
        model.call(entity.entityId, "climate", "set_temperature", JSONObject().put("temperature", t))
        pendingTemp = null
    }
    LaunchedEffect(Unit) { runCatching { first.requestFocus() } }

    Dialog(onDismissRequest = onDismiss) {
        Column(
            Modifier.width(500.dp).background(MaterialTheme.colorScheme.surfaceContainerHigh, RoundedCornerShape(28.dp))
                .padding(28.dp)
        ) {
            Text(entity.name, style = TvType.value, color = MaterialTheme.colorScheme.onSurface)
            entity.detail()?.let { Text(it, style = TvType.small, color = MaterialTheme.colorScheme.onSurfaceVariant) }
            Spacer(Modifier.height(18.dp))
            Row(verticalAlignment = Alignment.CenterVertically) {
                TvChip("−", focusRequester = first) {
                    target = (target - step).coerceAtLeast(min); pendingTemp = target
                }
                Text(HaEntity.formatTemp(target), Modifier.width(140.dp), style = TvType.clock, textAlign = TextAlign.Center,
                    color = if (mode == "off") MaterialTheme.colorScheme.outline else MaterialTheme.colorScheme.primary)
                TvChip("+") { target = (target + step).coerceAtMost(max); pendingTemp = target }
            }
            Spacer(Modifier.height(18.dp))
            TvSection("Mode")
            Spacer(Modifier.height(6.dp))
            Row(horizontalArrangement = Arrangement.spacedBy(10.dp)) {
                modes.take(6).forEach { m ->
                    TvChip(HaEntity.pretty(m), selected = m == mode) {
                        mode = m
                        model.call(entity.entityId, "climate", "set_hvac_mode", JSONObject().put("hvac_mode", m))
                    }
                }
            }
            Spacer(Modifier.height(20.dp))
            Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.End) { TvButton("Done", primary = true, onClick = onDismiss) }
        }
    }
}

@Composable
fun AllAppsScreen(model: HomeModel, onBack: () -> Unit) {
    val settings by TvConfig.settings.collectAsState()
    val first = remember { FocusRequester() }
    LaunchedEffect(model.apps.isNotEmpty()) { if (model.apps.isNotEmpty()) runCatching { first.requestFocus() } }
    Column(Modifier.fillMaxSize().background(MaterialTheme.colorScheme.background).padding(top = TvSafe.y)) {
        Row(Modifier.padding(horizontal = TvSafe.x), verticalAlignment = Alignment.Bottom) {
            Text("All apps", style = TvType.title, color = MaterialTheme.colorScheme.onSurface)
            Spacer(Modifier.width(16.dp))
            Text("A dot marks the apps on the home screen", Modifier.padding(bottom = 6.dp), style = TvType.small,
                color = circuitColors.inkSoft)
        }
        Spacer(Modifier.height(10.dp))
        LazyVerticalGrid(
            columns = GridCells.Adaptive(TILE_W + TvSafe.gap),
            contentPadding = PaddingValues(start = TvSafe.x, end = TvSafe.x, top = 10.dp, bottom = TvSafe.y),
            horizontalArrangement = Arrangement.spacedBy(TvSafe.gap),
            verticalArrangement = Arrangement.spacedBy(TvSafe.gap),
        ) {
            items(model.apps, key = { it.pkg }) { app ->
                val i = model.apps.indexOf(app)
                AppTile(app, if (i == 0) first else null, marked = app.pkg in settings.favorites) {
                    TvApps.launch(model.context, app.pkg)
                    onBack()
                }
            }
        }
    }
}

/** Opens Android's own settings (used from Settings for "Android settings"). */
fun openAndroidSettings(context: Context) {
    runCatching {
        context.startActivity(android.content.Intent(android.provider.Settings.ACTION_SETTINGS)
            .addFlags(android.content.Intent.FLAG_ACTIVITY_NEW_TASK))
    }
}

/** "Info: PTZ · hold Info: Front door" — the remote buttons bound to cameras. */
private fun pipHint(settings: TvSettings): String? = settings.bindings
    .filter { it.action is TvAction.TogglePip }
    .joinToString(" · ") { b ->
        val cam = settings.cameras.firstOrNull { it.id == (b.action as TvAction.TogglePip).cameraId }?.name ?: "camera"
        (if (b.press == Press.LONG) "hold " else "") + TvConfig.keyName(b.keyCode) + ": " + cam
    }.ifEmpty { null }
