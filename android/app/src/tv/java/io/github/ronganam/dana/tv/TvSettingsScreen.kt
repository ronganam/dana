package io.github.ronganam.dana.tv

import io.github.ronganam.dana.data.network.ServerConfig
import io.github.ronganam.dana.data.pairing.DevicePairing
import android.content.Intent
import android.provider.Settings
import androidx.activity.compose.BackHandler
import androidx.compose.foundation.background
import androidx.compose.foundation.focusGroup
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxHeight
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.LazyListScope
import androidx.compose.foundation.lazy.itemsIndexed
import androidx.compose.foundation.lazy.rememberLazyListState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.rounded.Add
import androidx.compose.material.icons.rounded.Apps
import androidx.compose.material.icons.automirrored.rounded.ArrowBack
import androidx.compose.material.icons.automirrored.rounded.ArrowForward
import androidx.compose.material.icons.rounded.Cloud
import androidx.compose.material.icons.rounded.Delete
import androidx.compose.material.icons.rounded.Edit
import androidx.compose.material.icons.rounded.Home
import androidx.compose.material.icons.rounded.Info
import androidx.compose.material.icons.rounded.Keyboard
import androidx.compose.material.icons.rounded.Lightbulb
import androidx.compose.material.icons.rounded.LinkOff
import androidx.compose.material.icons.rounded.Mic
import androidx.compose.material.icons.rounded.NetworkCheck
import androidx.compose.material.icons.rounded.PictureInPicture
import androidx.compose.material.icons.rounded.RecordVoiceOver
import androidx.compose.material.icons.rounded.Settings
import androidx.compose.material.icons.rounded.SettingsRemote
import androidx.compose.material.icons.rounded.Tv
import androidx.compose.material.icons.rounded.Videocam
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableFloatStateOf
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.focus.FocusDirection
import androidx.compose.ui.focus.FocusRequester
import androidx.compose.ui.focus.focusRequester
import androidx.compose.ui.focus.focusRestorer
import androidx.compose.ui.focus.onFocusChanged
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.input.key.KeyEventType
import androidx.compose.ui.input.key.key
import androidx.compose.ui.input.key.nativeKeyCode
import androidx.compose.ui.input.key.onPreviewKeyEvent
import androidx.compose.ui.input.key.type
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.window.Dialog
import io.github.ronganam.dana.BuildConfig
import io.github.ronganam.dana.wake.MicHub
import io.github.ronganam.dana.wake.WakeBus
import io.github.ronganam.dana.wake.WakePrefs
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch

private enum class Section(val label: String, val icon: ImageVector, val blurb: String) {
    CONNECTION("Dana server", Icons.Rounded.Cloud, "This TV is paired with Dana. Home Assistant is reached through it, so no Home Assistant token is kept on the TV."),
    APPS("Apps", Icons.Rounded.Apps, "The apps on the home screen and their order. Every installed app is under All apps."),
    HOME("Home controls", Icons.Rounded.Lightbulb, "Home Assistant tiles on the home screen. OK toggles a tile; the air conditioner opens its temperature and mode."),
    CAMERAS("Cameras", Icons.Rounded.Videocam, "Cameras for the home screen and the picture-in-picture window, from the Frigate connected to Dana."),
    BUTTONS("Remote buttons", Icons.Rounded.SettingsRemote, "Give a remote button a job: a short press, or a long press (held about half a second). A bound button loses its usual function."),
    VOICE("Hey Dana", Icons.Rounded.Mic, "The wake word, the microphone, and how Dana answers."),
    PIP("Picture-in-picture", Icons.Rounded.PictureInPicture, "Where the camera window sits over other apps, and how big it is."),
    SYSTEM("System", Icons.Rounded.Tv, "The TV's home app and Android settings."),
}

private val PICKER_DOMAINS = listOf(
    "light" to "Lights", "switch" to "Switches", "climate" to "Climate", "cover" to "Blinds and covers",
    "fan" to "Fans", "scene" to "Scenes", "script" to "Scripts", "vacuum" to "Vacuums",
    "lock" to "Locks", "input_boolean" to "Helpers (toggles)", "media_player" to "Media players", "sensor" to "Sensors",
)

/**
 * Requesters for list rows by key, so focus lands somewhere sensible after a row
 * moves or goes away (otherwise it is lost and the next key press goes nowhere).
 */
private class RowFocus {
    private val requesters = HashMap<String, FocusRequester>()
    var pending by mutableStateOf<String?>(null)
    fun of(key: String) = requesters.getOrPut(key) { FocusRequester() }
    fun focusSoon(key: String) { pending = key }
}

@Composable
private fun RowFocus.Effect() {
    LaunchedEffect(pending) {
        val key = pending ?: return@LaunchedEffect
        // After a dialog closes its window goes first; try for a moment.
        repeat(6) {
            delay(80)
            if (runCatching { of(key).requestFocus(FocusDirection.Enter) }.getOrDefault(false)) { pending = null; return@LaunchedEffect }
        }
        pending = null
    }
}

/**
 * Dana TV's settings: sections on the left, the chosen section's rows on the
 * right. Back from a row returns to the section list; Back there returns home.
 */
@Composable
fun TvSettingsScreen(model: HomeModel, onBack: () -> Unit, onAskDana: () -> Unit, onUnpair: () -> Unit) {
    var section by rememberSaveable { mutableStateOf(Section.CONNECTION) }
    val settings by TvConfig.settings.collectAsState()
    val nav = remember { Section.entries.associateWith { FocusRequester() } }
    var contentFocused by remember { mutableStateOf(false) }
    val rows = remember { RowFocus() }
    // Into the rows: the one focused there last, else the first (not the one nearest the section's line).
    val content = remember { FocusRequester() }
    val enterContent = { runCatching { content.requestFocus() }; Unit }
    rows.Effect()
    LaunchedEffect(Unit) { runCatching { nav.getValue(section).requestFocus() } }
    BackHandler {
        if (contentFocused) runCatching { nav.getValue(section).requestFocus() } else onBack()
    }

    Row(Modifier.fillMaxSize().background(MaterialTheme.colorScheme.background)) {
        Column(
            Modifier.width(272.dp).fillMaxHeight().background(MaterialTheme.colorScheme.surfaceContainerLow)
                .padding(start = 40.dp, end = 16.dp, top = 28.dp, bottom = 20.dp)
                .focusRestorer(nav.getValue(section)).focusGroup()
                .onPreviewKeyEvent { ev ->
                    if (ev.key.nativeKeyCode == android.view.KeyEvent.KEYCODE_DPAD_RIGHT) {
                        if (ev.type == KeyEventType.KeyDown) enterContent()
                        true
                    } else false
                },
            verticalArrangement = Arrangement.spacedBy(4.dp)
        ) {
            Text("Settings", style = TvType.title, color = MaterialTheme.colorScheme.onSurface,
                modifier = Modifier.padding(start = 12.dp, bottom = 12.dp))
            Section.entries.forEach { s ->
                RailItem(s, selected = s == section, focusRequester = nav.getValue(s),
                    onFocus = { if (it) section = s },
                    onClick = enterContent)
            }
        }
        Column(
            Modifier.weight(1f).fillMaxHeight().onFocusChanged { contentFocused = it.hasFocus }
        ) {
            Column(Modifier.padding(start = 36.dp, end = 48.dp, top = 30.dp, bottom = 6.dp)) {
                Text(section.label, style = TvType.title, color = MaterialTheme.colorScheme.onSurface)
                Spacer(Modifier.height(4.dp))
                Text(section.blurb, style = TvType.body, color = MaterialTheme.colorScheme.onSurfaceVariant)
            }
            val listState = rememberLazyListState()
            LaunchedEffect(section) { listState.scrollToItem(0) }
            LazyColumn(
                Modifier.weight(1f).fillMaxWidth().focusRequester(content).focusRestorer().focusGroup(),
                state = listState,
                contentPadding = PaddingValues(start = 36.dp, end = 48.dp, top = 10.dp, bottom = 40.dp),
                verticalArrangement = Arrangement.spacedBy(8.dp)
            ) {
                when (section) {
                    Section.CONNECTION -> item(key = "connection") { ConnectionSection(model, onUnpair) }
                    Section.APPS -> appsSection(model, settings, rows)
                    Section.HOME -> homeSection(model, settings, rows)
                    Section.CAMERAS -> camerasSection(settings, rows)
                    Section.BUTTONS -> buttonsSection(model, settings, rows)
                    Section.VOICE -> item(key = "voice") { VoiceSection(onAskDana) }
                    Section.PIP -> item(key = "pip") { PipSection() }
                    Section.SYSTEM -> item(key = "system") { SystemSection() }
                }
            }
        }
    }
}

@Composable
private fun RailItem(s: Section, selected: Boolean, focusRequester: FocusRequester, onFocus: (Boolean) -> Unit, onClick: () -> Unit) {
    val cs = MaterialTheme.colorScheme
    FocusTile(
        Modifier.fillMaxWidth().height(44.dp),
        shape = RoundedCornerShape(22.dp),
        focusRequester = focusRequester,
        background = if (selected) cs.secondaryContainer else cs.surfaceContainerLow,
        focusedBackground = cs.surfaceContainerHighest,
        focusScale = 1.02f,
        hairline = false,
        onFocus = onFocus,
        onClick = onClick,
    ) { focused ->
        Row(Modifier.align(Alignment.CenterStart).padding(horizontal = 14.dp), verticalAlignment = Alignment.CenterVertically) {
            Icon(s.icon, null, Modifier.size(20.dp), tint = if (selected || focused) cs.primary else cs.onSurfaceVariant)
            Spacer(Modifier.width(12.dp))
            Text(s.label, style = TvType.name, maxLines = 1, overflow = TextOverflow.Ellipsis,
                color = if (selected || focused) cs.onSurface else cs.onSurfaceVariant)
        }
    }
}

private fun <T> List<T>.moved(index: Int, by: Int): List<T> {
    val to = (index + by).coerceIn(0, size - 1)
    if (to == index) return this
    return toMutableList().apply { add(to, removeAt(index)) }
}

/** The row to focus after removing [index] of [keys]: the next one, else the previous, else [fallback]. */
private fun neighbour(keys: List<String>, index: Int, fallback: String) =
    keys.getOrNull(index + 1) ?: keys.getOrNull(index - 1) ?: fallback

// --- Dana server ---

@Composable
private fun ConnectionSection(model: HomeModel, onUnpair: () -> Unit) {
    val context = LocalContext.current
    val scope = rememberCoroutineScope()
    val server = remember { ServerConfig.load(context) }
    var device by remember { mutableStateOf(DevicePairing.device(context)) }
    var result by remember { mutableStateOf<String?>(null) }
    var testing by remember { mutableStateOf(false) }
    var confirmUnpair by remember { mutableStateOf(false) }
    LaunchedEffect(Unit) { DevicePairing.refresh(context)?.let { device = it } }
    Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
        TvRow(device?.summary?.ifBlank { null } ?: "This TV", icon = Icons.Rounded.Tv,
            subtitle = listOfNotNull(device?.userName?.takeIf { it.isNotBlank() }?.let { "$it's TV" },
                "Rename it or change its room on Dana's Devices page").joinToString(" · ")) {}
        TvRow("Server", icon = Icons.Rounded.Cloud, value = server.url) {}
        TvRow("Check the connection", icon = Icons.Rounded.NetworkCheck,
            subtitle = result ?: "Reaches Dana, and Home Assistant through it",
            trailing = if (testing) ({ CircularProgressIndicator(Modifier.size(20.dp), strokeWidth = 2.dp) }) else null) {
            if (testing) return@TvRow
            testing = true
            result = null
            scope.launch {
                result = runCatching { HaClient.states(context, listOf("sun.sun")) }
                    .fold({ "Connected · Home Assistant answers" }, { "Couldn't connect: ${it.message ?: it.javaClass.simpleName}" })
                testing = false
                model.startPolling()
            }
        }
        TvRow("Unpair this TV", icon = Icons.Rounded.LinkOff, danger = true,
            subtitle = "Removes it from Dana's devices; pairing again needs a new code") { confirmUnpair = true }
    }
    if (confirmUnpair) TvConfirmDialog(
        "Unpair this TV?",
        "The TV is removed from Dana's devices and its token stops working. To use it again, pair it with a new code from the Devices page.",
        confirm = "Unpair", onConfirm = onUnpair, onDismiss = { confirmUnpair = false },
    )
}

// --- Apps ---

private fun LazyListScope.appsSection(model: HomeModel, settings: TvSettings, rows: RowFocus) {
    val favorites = settings.favorites
    item(key = "apps_head") { TvSection("On the home screen", trailing = "${favorites.size} apps") }
    if (favorites.isEmpty()) item(key = "apps_empty") { TvNote("No apps on the home screen yet.") }
    itemsIndexed(favorites, key = { _, pkg -> "fav_$pkg" }) { i, pkg ->
        val label = model.apps.firstOrNull { it.pkg == pkg }?.label ?: pkg
        AppRow(label, pkg, i, favorites, rows)
    }
    item(key = "apps_add") { AddAppRow(model, settings, rows) }
}

@Composable
private fun AppRow(label: String, pkg: String, index: Int, favorites: List<String>, rows: RowFocus) {
    val context = LocalContext.current
    var menu by remember { mutableStateOf(false) }
    TvRow(label, focusRequester = rows.of("fav_$pkg"), subtitle = "Position ${index + 1}", chevron = true) { menu = true }
    if (menu) TvMenuDialog(label, buildList {
        if (index > 0) add(TvMenuItem("Move left", Icons.AutoMirrored.Rounded.ArrowBack) {
            TvConfig.update(context) { it.copy(favorites = it.favorites.moved(index, -1)) }; rows.focusSoon("fav_$pkg")
        })
        if (index < favorites.size - 1) add(TvMenuItem("Move right", Icons.AutoMirrored.Rounded.ArrowForward) {
            TvConfig.update(context) { it.copy(favorites = it.favorites.moved(index, 1)) }; rows.focusSoon("fav_$pkg")
        })
        add(TvMenuItem("Remove from the home screen", Icons.Rounded.Delete, danger = true) {
            TvConfig.update(context) { s -> s.copy(favorites = s.favorites - pkg) }
            rows.focusSoon(neighbour(favorites.map { "fav_$it" }, index, "apps_add"))
        })
    }, onDismiss = { menu = false })
}

@Composable
private fun AddAppRow(model: HomeModel, settings: TvSettings, rows: RowFocus) {
    val context = LocalContext.current
    var picking by remember { mutableStateOf(false) }
    TvRow("Add an app", icon = Icons.Rounded.Add, focusRequester = rows.of("apps_add"), chevron = true) { picking = true }
    if (picking) {
        val others = model.apps.filter { it.pkg !in settings.favorites }
        TvMenuDialog("Add an app", others.map { app ->
            TvMenuItem(app.label) {
                TvConfig.update(context) { it.copy(favorites = it.favorites + app.pkg) }
                rows.focusSoon("fav_${app.pkg}")
            }
        }, onDismiss = { picking = false }, message = if (others.isEmpty()) "Every installed app is already on the home screen." else null)
    }
}

// --- Home controls ---

private fun LazyListScope.homeSection(model: HomeModel, settings: TvSettings, rows: RowFocus) {
    val ids = settings.entities
    item(key = "ent_head") { TvSection("On the home screen", trailing = model.haError?.let { "Home Assistant $it" }) }
    if (ids.isEmpty()) item(key = "ent_empty") { TvNote("No controls yet. Add lights, the air conditioner, blinds and more.") }
    itemsIndexed(ids, key = { _, id -> "ent_$id" }) { i, id -> EntityRow(model, id, i, ids, rows) }
    item(key = "ent_add") { AddEntityRow(model, rows) }
}

@Composable
private fun EntityRow(model: HomeModel, id: String, index: Int, ids: List<String>, rows: RowFocus) {
    val context = LocalContext.current
    var menu by remember { mutableStateOf(false) }
    val e = model.entities[id]
    val name = e?.name ?: id
    TvRow(name, focusRequester = rows.of("ent_$id"), subtitle = listOfNotNull(e?.displayState(), id).joinToString(" · "),
        chevron = true) { menu = true }
    if (menu) TvMenuDialog(name, buildList {
        if (index > 0) add(TvMenuItem("Move left", Icons.AutoMirrored.Rounded.ArrowBack) {
            TvConfig.update(context) { it.copy(entities = it.entities.moved(index, -1)) }; rows.focusSoon("ent_$id")
        })
        if (index < ids.size - 1) add(TvMenuItem("Move right", Icons.AutoMirrored.Rounded.ArrowForward) {
            TvConfig.update(context) { it.copy(entities = it.entities.moved(index, 1)) }; rows.focusSoon("ent_$id")
        })
        add(TvMenuItem("Remove from the home screen", Icons.Rounded.Delete, danger = true) {
            TvConfig.update(context) { s -> s.copy(entities = s.entities - id) }
            rows.focusSoon(neighbour(ids.map { "ent_$it" }, index, "ent_add"))
        })
    }, onDismiss = { menu = false })
}

@Composable
private fun AddEntityRow(model: HomeModel, rows: RowFocus) {
    var picking by remember { mutableStateOf(false) }
    TvRow("Add a control", icon = Icons.Rounded.Add, focusRequester = rows.of("ent_add"), chevron = true) { picking = true }
    if (picking) EntityPickerDialog(model, rows) { picking = false }
}

/** Pick a kind (lights, climate …), then one of Home Assistant's entities of that kind. */
@Composable
private fun EntityPickerDialog(model: HomeModel, rows: RowFocus, onDismiss: () -> Unit) {
    val context = LocalContext.current
    val settings by TvConfig.settings.collectAsState()
    var domain by remember { mutableStateOf<Pair<String, String>?>(null) }
    var found by remember { mutableStateOf<List<HaEntity>?>(null) }
    var error by remember { mutableStateOf<String?>(null) }
    val d = domain
    if (d == null) {
        TvMenuDialog("What kind of control?", PICKER_DOMAINS.map { pair -> TvMenuItem(pair.second) { domain = pair } },
            onDismiss = { if (domain == null) onDismiss() })
        return
    }
    LaunchedEffect(d) {
        found = null; error = null
        runCatching { HaClient.list(context, listOf(d.first)) }
            .onSuccess { list -> found = list.sortedBy { it.name.lowercase() } }
            .onFailure { error = it.message ?: it.javaClass.simpleName }
    }
    val list = found
    when {
        error != null -> TvMenuDialog(d.second, listOf(TvMenuItem("Back") { domain = null }), onDismiss = { domain = null },
            message = "Couldn't load from Home Assistant: $error")
        list == null -> TvDialog(d.second, onDismiss = { domain = null }) {
            Row(verticalAlignment = Alignment.CenterVertically) {
                CircularProgressIndicator(Modifier.size(22.dp), strokeWidth = 2.dp)
                Spacer(Modifier.width(14.dp))
                TvNote("Loading from Home Assistant…")
            }
        }
        else -> {
            val items = list.map { e ->
                val added = e.entityId in settings.entities
                TvMenuItem(e.name, subtitle = if (added) "On the home screen" else "${e.displayState()} · ${e.entityId}", selected = added) {
                    if (!added) {
                        TvConfig.update(context) { it.copy(entities = it.entities + e.entityId) }
                        model.startPolling()
                    }
                    rows.focusSoon("ent_${e.entityId}")
                    onDismiss()
                }
            }
            // Picking closes the dialog; Back goes back to the kinds.
            TvMenuDialog(d.second, items, onDismiss = { domain = null },
                message = if (items.isEmpty()) "Home Assistant has none of these." else null)
        }
    }
}

// --- Cameras ---

private fun LazyListScope.camerasSection(settings: TvSettings, rows: RowFocus) {
    val cams = settings.cameras
    item(key = "cam_head") { TvSection("Cameras", trailing = if (cams.isEmpty()) null else "${cams.size}") }
    if (cams.isEmpty()) item(key = "cam_empty") { TvNote("No cameras yet. Add one from your Frigate cameras.") }
    itemsIndexed(cams, key = { _, c -> "cam_${c.id}" }) { i, cam -> CameraRow(cam, i, cams, rows) }
    item(key = "cam_add") { AddCameraRow(rows) }
    item(key = "cam_server_head") { TvSection("Stream address") }
    item(key = "cam_server") { StreamAddressRow(settings) }
}

@Composable
private fun CameraRow(cam: Camera, index: Int, cams: List<Camera>, rows: RowFocus) {
    val context = LocalContext.current
    val showing by CameraPip.showing.collectAsState()
    var menu by remember { mutableStateOf(false) }
    var renaming by remember { mutableStateOf(false) }
    TvRow(cam.name, icon = Icons.Rounded.Videocam, focusRequester = rows.of("cam_${cam.id}"),
        subtitle = listOfNotNull(if (showing == cam.id) "Showing now" else null, "Stream ${TvCameras.streamOf(cam.url)}",
            if (cam.snapshotEntity == null) "no home-screen picture" else null).joinToString(" · "),
        chevron = true) { menu = true }
    if (menu) TvMenuDialog(cam.name, listOf(
        TvMenuItem(if (showing == cam.id) "Hide picture-in-picture" else "Show picture-in-picture", Icons.Rounded.PictureInPicture) {
            CameraPip.toggle(context, cam.id)
        },
        TvMenuItem("Rename", Icons.Rounded.Edit) { renaming = true },
        TvMenuItem("Remove", Icons.Rounded.Delete, danger = true) {
            if (showing == cam.id) CameraPip.toggle(context, cam.id)
            TvConfig.update(context) { s ->
                s.copy(cameras = s.cameras.filterNot { it.id == cam.id },
                    bindings = s.bindings.filterNot { (it.action as? TvAction.TogglePip)?.cameraId == cam.id })
            }
            rows.focusSoon(neighbour(cams.map { "cam_${it.id}" }, index, "cam_add"))
        },
    ), onDismiss = { menu = false }, message = cam.url)
    if (renaming) TvTextDialog("Rename camera", cam.name, "Name", onSave = { name ->
        if (name.isNotEmpty()) TvConfig.update(context) { s ->
            s.copy(cameras = s.cameras.map { if (it.id == cam.id) it.copy(name = name) else it })
        }
        rows.focusSoon("cam_${cam.id}")
    }, onDismiss = { renaming = false })
}

@Composable
private fun AddCameraRow(rows: RowFocus) {
    var picking by remember { mutableStateOf(false) }
    TvRow("Add a camera", icon = Icons.Rounded.Add, focusRequester = rows.of("cam_add"), chevron = true) { picking = true }
    if (picking) CameraPickerDialog(rows) { picking = false }
}

/** Frigate's cameras (from the server), ready to add; typing an RTSP address is the fallback. */
@Composable
private fun CameraPickerDialog(rows: RowFocus, onDismiss: () -> Unit) {
    val context = LocalContext.current
    val settings by TvConfig.settings.collectAsState()
    var catalog by remember { mutableStateOf<CameraCatalog?>(null) }
    var snapshots by remember { mutableStateOf<Set<String>>(emptySet()) }
    var error by remember { mutableStateOf<String?>(null) }
    var manual by remember { mutableStateOf(false) }
    LaunchedEffect(Unit) {
        runCatching { TvCameras.catalog(context) }.onSuccess { catalog = it }.onFailure { error = it.message ?: it.javaClass.simpleName }
        // Home Assistant's camera entities give the home-screen picture (Frigate's are camera.<name>).
        runCatching { HaClient.list(context, listOf("camera")) }.onSuccess { list -> snapshots = list.map { it.entityId }.toSet() }
    }

    if (manual) {
        TvTextDialog("Add a camera by address", "rtsp://", "RTSP address",
            message = "The camera's RTSP stream, for example go2rtc's restream: rtsp://frigate.local:8554/front_door",
            keyboardType = KeyboardType.Uri,
            onSave = { url ->
                if (url.startsWith("rtsp://") && url.length > 8) {
                    val stream = TvCameras.streamOf(url).ifBlank { "camera" }
                    val id = stream.filter { it.isLetterOrDigit() || it == '_' }.ifBlank { "cam" } + "_" + (System.currentTimeMillis() % 10000)
                    TvConfig.update(context) { s ->
                        s.copy(cameras = s.cameras + Camera(id, stream.replace('_', ' ').replaceFirstChar { it.uppercase() }, url,
                            "camera.$stream".takeIf { it in snapshots }))
                    }
                    rows.focusSoon("cam_$id")
                }
            },
            onDismiss = onDismiss)
        return
    }

    val cat = catalog
    if (cat == null && error == null) {
        TvDialog("Add a camera", onDismiss) {
            Row(verticalAlignment = Alignment.CenterVertically) {
                CircularProgressIndicator(Modifier.size(22.dp), strokeWidth = 2.dp)
                Spacer(Modifier.width(14.dp))
                TvNote("Looking for your cameras…")
            }
        }
        return
    }
    val base = TvCameras.rtspBase(settings, cat)
    val items = buildList {
        cat?.cameras?.forEach { fc ->
            val added = settings.cameras.any { it.id == fc.name || TvCameras.streamOf(it.url) in fc.streams }
            add(TvMenuItem(fc.title, Icons.Rounded.Videocam, selected = added,
                subtitle = if (added) "Already added" else "Stream ${fc.pipStream}") {
                if (!added && base != null) {
                    TvConfig.update(context) { s ->
                        s.copy(cameras = s.cameras + TvCameras.cameraFor(fc, base, "camera.${fc.name}".takeIf { it in snapshots }))
                    }
                }
                rows.focusSoon("cam_${fc.name}")
            })
        }
        add(TvMenuItem("Enter an RTSP address", Icons.Rounded.Keyboard, subtitle = "For a camera that isn't in Frigate") { manual = true })
    }
    // Choosing "Enter an RTSP address" keeps the dialog (switches to the address entry).
    TvMenuDialog("Add a camera", items, onDismiss = { if (!manual) onDismiss() }, message = when {
        error != null -> "Couldn't list Frigate's cameras: $error"
        cat != null && cat.cameras.isEmpty() -> "Frigate has no cameras that go2rtc restreams."
        else -> null
    })
}

@Composable
private fun StreamAddressRow(settings: TvSettings) {
    val context = LocalContext.current
    var editing by remember { mutableStateOf(false) }
    val current = TvCameras.rtspBase(settings, null)
    TvRow("RTSP restream", icon = Icons.Rounded.Settings,
        subtitle = if (settings.rtspBase.isBlank()) "Automatic: Frigate's host and go2rtc's port 8554" else "Set by hand",
        value = current ?: "Automatic", chevron = true) { editing = true }
    if (editing) TvTextDialog("RTSP restream", current ?: "rtsp://", "Address (rtsp://host:port)",
        message = "Where the TV plays the cameras from: go2rtc's RTSP restream, normally rtsp://<Frigate's host>:8554. Leave it empty for automatic. Cameras already added move to the new address.",
        keyboardType = KeyboardType.Uri,
        onSave = { value ->
            val next = value.trimEnd('/').takeIf { it.startsWith("rtsp") && it.length > 8 } ?: ""
            TvConfig.update(context) { s ->
                val old = TvCameras.rtspBase(s, null)
                s.copy(rtspBase = next, cameras = if (next.isNotEmpty() && old != null) s.cameras.map {
                    if (TvCameras.baseOf(it.url) == old) it.copy(url = next + it.url.removePrefix(old)) else it
                } else s.cameras)
            }
        }, onDismiss = { editing = false })
}

// --- Remote buttons ---

private fun describe(action: TvAction, settings: TvSettings, model: HomeModel): String = when (action) {
    is TvAction.TogglePip -> "Show or hide the ${settings.cameras.firstOrNull { it.id == action.cameraId }?.name ?: action.cameraId} camera"
    is TvAction.OpenApp -> "Open ${model.apps.firstOrNull { it.pkg == action.pkg }?.label ?: action.pkg}"
    is TvAction.ToggleEntity -> "Toggle ${model.entities[action.entityId]?.name ?: action.entityId}"
    TvAction.OpenAssistant -> "Ask Dana"
    TvAction.GoHome -> "Go to the Dana TV home screen"
    TvAction.OpenSettings -> "Open Android TV settings"
}

private fun LazyListScope.buttonsSection(model: HomeModel, settings: TvSettings, rows: RowFocus) {
    item(key = "btn_service") { ButtonServiceRow() }
    item(key = "btn_head") { TvSection("Buttons") }
    if (settings.bindings.isEmpty()) item(key = "btn_empty") { TvNote("No buttons have a job yet.") }
    itemsIndexed(settings.bindings, key = { _, b -> "btn_${b.keyCode}_${b.press}" }) { i, b ->
        BindingRow(model, settings, b, i, rows)
    }
    item(key = "btn_add") { AddBindingRow(model, settings, rows) }
}

@Composable
private fun ButtonServiceRow() {
    val context = LocalContext.current
    // Re-read when the screen comes back from Android's accessibility settings.
    var on by remember { mutableStateOf(DanaKeyService.instance != null) }
    LaunchedEffect(Unit) { while (true) { on = DanaKeyService.instance != null; delay(1000) } }
    TvRow(if (on) "Button service is on" else "Button service is off",
        subtitle = if (on) "Remote buttons, the Home button and picture-in-picture work over any app"
        else "Turn on “Dana TV buttons” in Accessibility so bound buttons work",
        trailing = { StatusLight(on) }, chevron = !on) {
        if (!on) runCatching { context.startActivity(Intent(Settings.ACTION_ACCESSIBILITY_SETTINGS).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)) }
    }
}

@Composable
private fun BindingRow(model: HomeModel, settings: TvSettings, b: Binding, index: Int, rows: RowFocus) {
    val context = LocalContext.current
    var menu by remember { mutableStateOf(false) }
    val key = "btn_${b.keyCode}_${b.press}"
    val title = "${TvConfig.keyName(b.keyCode)} · ${b.press.label.lowercase()}"
    TvRow(title, icon = Icons.Rounded.SettingsRemote, focusRequester = rows.of(key), subtitle = describe(b.action, settings, model),
        chevron = true) { menu = true }
    if (menu) TvMenuDialog(title, listOf(
        TvMenuItem("Remove", Icons.Rounded.Delete, danger = true) {
            TvConfig.update(context) { s -> s.copy(bindings = s.bindings - b) }
            rows.focusSoon(neighbour(settings.bindings.map { "btn_${it.keyCode}_${it.press}" }, index, "btn_add"))
        },
    ), onDismiss = { menu = false }, message = describe(b.action, settings, model))
}

@Composable
private fun AddBindingRow(model: HomeModel, settings: TvSettings, rows: RowFocus) {
    var adding by remember { mutableStateOf(false) }
    TvRow("Add a button", icon = Icons.Rounded.Add, focusRequester = rows.of("btn_add"), chevron = true) { adding = true }
    if (adding) BindingDialog(model, settings, onAdded = { rows.focusSoon("btn_${it.keyCode}_${it.press}") }) { adding = false }
}

@Composable
private fun BindingDialog(model: HomeModel, settings: TvSettings, onAdded: (Binding) -> Unit, onDone: () -> Unit) {
    val context = LocalContext.current
    val captured by KeyCapture.captured.collectAsState()
    var key by remember { mutableStateOf<Int?>(null) }
    var press by remember { mutableStateOf<Press?>(null) }
    val first = remember { FocusRequester() }

    LaunchedEffect(Unit) { KeyCapture.start() }
    LaunchedEffect(captured) { if (key == null && captured != null) key = captured }
    LaunchedEffect(key, press) { if (key != null) { delay(50); runCatching { first.requestFocus() } } }
    val close = { KeyCapture.cancel(); onDone() }

    val actions = buildList {
        settings.cameras.forEach { add(TvAction.TogglePip(it.id)) }
        add(TvAction.OpenAssistant)
        add(TvAction.GoHome)
        add(TvAction.OpenSettings)
        settings.entities.forEach { add(TvAction.ToggleEntity(it)) }
        settings.favorites.forEach { add(TvAction.OpenApp(it)) }
    }

    Dialog(onDismissRequest = close) {
        Column(
            Modifier.width(560.dp).heightIn(max = 480.dp)
                .background(MaterialTheme.colorScheme.surfaceContainerHigh, RoundedCornerShape(20.dp)).padding(24.dp)
                // Without the key service the dialog itself sees the button.
                .onPreviewKeyEvent { ev ->
                    if (key == null && ev.type == KeyEventType.KeyUp && ev.key.nativeKeyCode != android.view.KeyEvent.KEYCODE_BACK) {
                        key = ev.key.nativeKeyCode; KeyCapture.cancel(); true
                    } else key == null && ev.key.nativeKeyCode != android.view.KeyEvent.KEYCODE_BACK
                },
            verticalArrangement = Arrangement.spacedBy(12.dp)
        ) {
            when {
                key == null -> {
                    Text("Press a remote button", style = TvType.value, color = MaterialTheme.colorScheme.onSurface)
                    Text("Any button except Back. Back cancels.", style = TvType.body, color = MaterialTheme.colorScheme.onSurfaceVariant)
                    Box(Modifier.fillMaxWidth().height(80.dp), contentAlignment = Alignment.Center) {
                        Icon(Icons.Rounded.SettingsRemote, null, Modifier.size(48.dp), tint = MaterialTheme.colorScheme.primary)
                    }
                }
                press == null -> {
                    Text(TvConfig.keyName(key!!), style = TvType.value, color = MaterialTheme.colorScheme.onSurface)
                    Text("Act on a short press or a long press?", style = TvType.body, color = MaterialTheme.colorScheme.onSurfaceVariant)
                    Press.entries.forEachIndexed { i, p ->
                        val taken = settings.bindings.firstOrNull { it.keyCode == key && it.press == p }
                        TvRow(p.label, focusRequester = if (i == 0) first else null,
                            subtitle = taken?.let { "Now: ${describe(it.action, settings, model)}" }) { press = p }
                    }
                }
                else -> {
                    Text("${TvConfig.keyName(key!!)} · ${press!!.label.lowercase()}", style = TvType.value, color = MaterialTheme.colorScheme.onSurface)
                    Text("What should it do?", style = TvType.body, color = MaterialTheme.colorScheme.onSurfaceVariant)
                    LazyColumn(verticalArrangement = Arrangement.spacedBy(6.dp)) {
                        itemsIndexed(actions) { i, a ->
                            TvRow(describe(a, settings, model), focusRequester = if (i == 0) first else null) {
                                val b = Binding(key!!, press!!, a)
                                TvConfig.update(context) { s ->
                                    s.copy(bindings = s.bindings.filterNot { it.keyCode == b.keyCode && it.press == b.press } + b)
                                }
                                close()
                                onAdded(b)
                            }
                        }
                    }
                }
            }
        }
    }
}

// --- Hey Dana ---

private val SENSITIVITY = listOf(0.30f to "Highest", 0.40f to "High", 0.50f to "Normal", 0.60f to "Low", 0.70f to "Lowest")

private fun sensitivityLabel(t: Float): String =
    SENSITIVITY.firstOrNull { kotlin.math.abs(it.first - t) < 0.001f }?.second ?: "Custom (%.2f)".format(t)

@Composable
private fun VoiceSection(onAskDana: () -> Unit) {
    val context = LocalContext.current
    val status by WakeBus.status.collectAsState()
    val listening by WakeBus.listening.collectAsState()
    var threshold by remember { mutableFloatStateOf(WakePrefs.threshold(context)) }
    var source by remember { mutableIntStateOf(WakePrefs.micSource(context)) }
    var speak by remember { mutableStateOf(WakePrefs.speakReplies(context)) }
    var followUp by remember { mutableStateOf(WakePrefs.followUp(context)) }
    var menu by remember { mutableStateOf<String?>(null) }
    fun save() = WakePrefs.saveVoice(context, threshold, speak, followUp, source, WakePrefs.echoCancel(context))

    Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
        TvRow(if (listening) "Listening for “Hey Dana”" else "Not listening", icon = Icons.Rounded.Mic, subtitle = status,
            trailing = { StatusLight(listening) }) {}
        LiveMeters(threshold)
        TvRow("Sensitivity", icon = Icons.Rounded.RecordVoiceOver, value = sensitivityLabel(threshold),
            subtitle = "Higher wakes more easily, and by mistake more often", chevron = true) { menu = "sensitivity" }
        TvRow("Microphone", icon = Icons.Rounded.Mic, value = WakePrefs.MIC_SOURCES.firstOrNull { it.first == source }?.second ?: "Default",
            chevron = true) { menu = "mic" }
        TvSection("Answers")
        TvSwitchRow("Speak replies", speak, subtitle = "Dana reads her answers aloud") { speak = it; save() }
        TvSwitchRow("Listen for a follow-up", followUp, subtitle = "After an answer, listen once more without the wake word") { followUp = it; save() }
        TvRow("Try it", icon = Icons.Rounded.Mic, subtitle = "Opens Dana as if you said “Hey Dana”", onClick = onAskDana)
    }
    when (menu) {
        "sensitivity" -> TvMenuDialog("Sensitivity", SENSITIVITY.map { (v, label) ->
            TvMenuItem(label, subtitle = "Wakes at a score of %.2f".format(v), selected = kotlin.math.abs(v - threshold) < 0.001f) {
                threshold = v; save()
            }
        }, onDismiss = { menu = null })
        "mic" -> TvMenuDialog("Microphone", WakePrefs.MIC_SOURCES.map { (id, label) ->
            TvMenuItem(label, selected = id == source) { source = id; save() }
        }, onDismiss = { menu = null })
    }
}

/** The wake score against the threshold, and the mic level: for tuning from the couch. */
@Composable
private fun LiveMeters(threshold: Float) {
    val score by WakeBus.score.collectAsState()
    val level by MicHub.level.collectAsState()
    val gain = io.github.ronganam.dana.wake.GainStream.gainFor(level.noiseFloor)
    Column(
        Modifier.fillMaxWidth().background(MaterialTheme.colorScheme.surfaceContainerLow, RoundedCornerShape(12.dp))
            .padding(horizontal = 16.dp, vertical = 12.dp),
        verticalArrangement = Arrangement.spacedBy(8.dp)
    ) {
        MeterLine("Wake score", score, threshold, "%.2f".format(score))
        MeterLine("Microphone", (level.rms / 3000.0).toFloat(), null, "room %.0f · gain %.1f×".format(level.noiseFloor, gain))
    }
}

@Composable
private fun MeterLine(label: String, value: Float, marker: Float?, detail: String) {
    Row(verticalAlignment = Alignment.CenterVertically) {
        Text(label, Modifier.width(110.dp), style = TvType.small, color = MaterialTheme.colorScheme.onSurfaceVariant)
        Box(Modifier.weight(1f).height(8.dp).background(MaterialTheme.colorScheme.surfaceContainerHighest, RoundedCornerShape(4.dp))) {
            Box(Modifier.fillMaxWidth(value.coerceIn(0f, 1f)).fillMaxHeight()
                .background(if (marker != null && value >= marker) MaterialTheme.colorScheme.primary else MaterialTheme.colorScheme.secondary, RoundedCornerShape(4.dp)))
            if (marker != null) Box(Modifier.fillMaxWidth(marker).fillMaxHeight()) {
                Box(Modifier.align(Alignment.CenterEnd).width(2.dp).fillMaxHeight().background(MaterialTheme.colorScheme.onSurface))
            }
        }
        Text(detail, Modifier.width(150.dp).padding(start = 12.dp), style = TvType.small, color = MaterialTheme.colorScheme.onSurfaceVariant,
            maxLines = 1, overflow = TextOverflow.Ellipsis)
    }
}

// --- Picture-in-picture ---

private val PIP_SIZES = listOf(0.25f to "Small", 0.32f to "Medium", 0.42f to "Large")

@Composable
private fun PipSection() {
    val context = LocalContext.current
    val settings by TvConfig.settings.collectAsState()
    val showing by CameraPip.showing.collectAsState()
    var menu by remember { mutableStateOf<String?>(null) }
    Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
        TvRow("Position", icon = Icons.Rounded.PictureInPicture, value = settings.pipCorner.label, chevron = true) { menu = "corner" }
        TvRow("Size", icon = Icons.Rounded.PictureInPicture,
            value = PIP_SIZES.firstOrNull { kotlin.math.abs(settings.pipScale - it.first) < 0.01f }?.second ?: "Custom", chevron = true) { menu = "size" }
        TvSection("Preview")
        if (settings.cameras.isEmpty()) TvNote("Add a camera first (Cameras).")
        settings.cameras.forEach { cam ->
            TvRow(cam.name, icon = Icons.Rounded.Videocam, value = if (showing == cam.id) "Showing" else null,
                subtitle = if (showing == cam.id) "OK hides it" else "OK shows it over the screen") { CameraPip.toggle(context, cam.id) }
        }
    }
    // A change applies to the window next time it opens; reopen the one showing so it is seen now.
    fun reopen() { showing?.let { id -> CameraPip.toggle(context, id); CameraPip.toggle(context, id) } }
    when (menu) {
        "corner" -> TvMenuDialog("Position", Corner.entries.map { c ->
            TvMenuItem(c.label, selected = settings.pipCorner == c) { TvConfig.update(context) { it.copy(pipCorner = c) }; reopen() }
        }, onDismiss = { menu = null })
        "size" -> TvMenuDialog("Size", PIP_SIZES.map { (v, label) ->
            TvMenuItem(label, selected = kotlin.math.abs(settings.pipScale - v) < 0.01f) { TvConfig.update(context) { it.copy(pipScale = v) }; reopen() }
        }, onDismiss = { menu = null })
    }
}

// --- System ---

@Composable
private fun SystemSection() {
    val context = LocalContext.current
    val settings by TvConfig.settings.collectAsState()
    // Whether Dana TV holds the home role (bin/deploy-tv.sh sets it); Google TV's launcher still
    // outranks it on this TV, which "Keep Dana TV as home" handles.
    val isHome = remember {
        if (android.os.Build.VERSION.SDK_INT >= 29) context.getSystemService(android.app.role.RoleManager::class.java)
            ?.isRoleHeld(android.app.role.RoleManager.ROLE_HOME) == true
        else context.packageManager.resolveActivity(Intent(Intent.ACTION_MAIN).addCategory(Intent.CATEGORY_HOME), 0)
            ?.activityInfo?.packageName == context.packageName
    }
    Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
        TvRow("Default home app", icon = Icons.Rounded.Home, value = if (isHome) "Dana TV" else "Another app",
            chevron = !isHome) {
            runCatching { context.startActivity(Intent(Settings.ACTION_HOME_SETTINGS).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)) }
        }
        TvSwitchRow("Keep Dana TV as home", settings.homeOverride, icon = Icons.Rounded.Home,
            subtitle = "Google TV's own home screen outranks other home apps; this opens Dana TV whenever it would show (hold Home for Android settings)") { on ->
            TvConfig.update(context) { it.copy(homeOverride = on) }
        }
        TvRow("Android TV settings", icon = Icons.Rounded.Settings, chevron = true) { openAndroidSettings(context) }
        TvRow("About", icon = Icons.Rounded.Info, value = "Dana TV ${BuildConfig.VERSION_NAME} (${BuildConfig.VERSION_CODE})") {}
    }
}
