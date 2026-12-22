package io.github.ronganam.dana.ui.screens.now

import androidx.compose.foundation.ExperimentalFoundationApi
import androidx.compose.foundation.background
import androidx.compose.foundation.combinedClickable
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.outlined.Add
import androidx.compose.material.icons.outlined.Air
import androidx.compose.material.icons.outlined.AutoMode
import androidx.compose.material.icons.outlined.Close
import androidx.compose.material.icons.outlined.Home
import androidx.compose.material.icons.outlined.KeyboardArrowDown
import androidx.compose.material.icons.outlined.KeyboardArrowUp
import androidx.compose.material.icons.outlined.Lightbulb
import androidx.compose.material.icons.outlined.Lock
import androidx.compose.material.icons.outlined.Palette
import androidx.compose.material.icons.outlined.Sensors
import androidx.compose.material.icons.outlined.Thermostat
import androidx.compose.material.icons.outlined.ToggleOn
import androidx.compose.material.icons.outlined.Tv
import androidx.compose.material.icons.outlined.Window
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.ModalBottomSheet
import androidx.compose.material3.Slider
import androidx.compose.material3.SliderDefaults
import androidx.compose.material3.Text
import androidx.compose.material3.Switch
import io.github.ronganam.dana.ui.components.circuit.GroupedSection
import androidx.compose.material3.rememberModalBottomSheetState
import androidx.compose.runtime.*
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.alpha
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.state.ToggleableState
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.semantics.stateDescription
import androidx.compose.ui.semantics.toggleableState
import androidx.compose.ui.unit.dp
import io.github.ronganam.dana.data.models.HaEntity
import io.github.ronganam.dana.data.models.HomeControls
import io.github.ronganam.dana.data.models.HomeTile
import io.github.ronganam.dana.ui.components.ContentTitle
import io.github.ronganam.dana.ui.components.circuit.SectionHeader
import io.github.ronganam.dana.ui.components.circuit.groupItemShape
import io.github.ronganam.dana.ui.components.content
import io.github.ronganam.dana.ui.theme.circuitColors

/*
 * Home controls (docs/design.md, "Home controls"): the owner's pinned Home
 * Assistant entities as a page (the Day's Now block has the first of them as
 * one compact row). A tap toggles (optimistic, with a receipt); a long press
 * opens a small sheet; "Edit" picks and orders them. The rules are in
 * HomeModel, the calls in HomeController.
 */

/** What the home controls can do. */
class HomeHandlers(
    val toggle: (HomeTile) -> Unit,
    /** Long press (or a tap on a tile without a toggle): the detail sheet. */
    val open: (HomeTile) -> Unit,
    val edit: () -> Unit
)

/** A domain's glyph. */
internal fun HomeGlyph.vector(): ImageVector = when (this) {
    HomeGlyph.LIGHT -> Icons.Outlined.Lightbulb
    HomeGlyph.SWITCH -> Icons.Outlined.ToggleOn
    HomeGlyph.FAN -> Icons.Outlined.Air
    HomeGlyph.MEDIA -> Icons.Outlined.Tv
    HomeGlyph.COVER -> Icons.Outlined.Window
    HomeGlyph.CLIMATE -> Icons.Outlined.Thermostat
    HomeGlyph.SENSOR -> Icons.Outlined.Sensors
    HomeGlyph.LOCK -> Icons.Outlined.Lock
    HomeGlyph.AUTOMATION -> Icons.Outlined.AutoMode
    HomeGlyph.SCENE -> Icons.Outlined.Palette
    HomeGlyph.OTHER -> Icons.Outlined.Home
}

/**
 * Home controls as a page (the Day's "All", Library's "Home controls"): a
 * [io.github.ronganam.dana.ui.components.circuit.PageHeader] with "Edit",
 * then the pinned controls by kind (Lights, Switches, …), each section one
 * group of one-line rows: the glyph in a circle (filled when on), the name
 * and its state in words, a switch at the end for what toggles. A tap
 * toggles (else opens the detail sheet); a long press opens it. One
 * reading-width column.
 */
@OptIn(ExperimentalFoundationApi::class)
@Composable
fun HomeControlsPage(home: HomeControls?, handlers: HomeHandlers, onBack: (() -> Unit)?) {
    val c = circuitColors
    Column(Modifier.fillMaxSize(), horizontalAlignment = Alignment.CenterHorizontally) {
        io.github.ronganam.dana.ui.components.circuit.PageHeader(
            "Home controls", onBack,
            supporting = home?.let { h -> h.pinned.count { it.isOn == true }.let { n -> if (n == 0) "Everything is off" else "$n on" } },
            actions = { if (home != null) TextAction("Edit", c.accent, onClick = handlers.edit) }
        )
        Column(
            Modifier.widthIn(max = 680.dp).fillMaxWidth().weight(1f).verticalScroll(rememberScrollState())
                .padding(horizontal = 16.dp).padding(top = 8.dp, bottom = 32.dp),
            verticalArrangement = Arrangement.spacedBy(24.dp)
        ) {
            when {
                home == null -> GroupedSection { item { GroupSentence("Home Assistant isn't connected.") } }
                home.pinned.isEmpty() -> GroupedSection { item { GroupSentence("Pin the lights and switches you use most. Edit adds them.") } }
                else -> {
                    if (!home.reachable) Text(
                        "Home Assistant isn't answering",
                        style = MaterialTheme.typography.bodyMedium, color = c.inkSoft, modifier = Modifier.padding(start = 4.dp)
                    )
                    home.pinned.groupBy { kindTitle(it.domain) }.forEach { (title, tiles) ->
                        GroupedSection(title = title, meta = tiles.size.toString(), modifier = Modifier.alpha(if (home.reachable) 1f else 0.5f)) {
                            tiles.forEach { t -> item(key = t.entityId) { HomeControlRow(t, home.reachable, handlers) } }
                        }
                    }
                }
            }
        }
    }
}

/** A kind of control as a section title: "Lights", "Switches"… */
private fun kindTitle(domain: String): String = when (domain) {
    "light" -> "Lights"
    "switch", "input_boolean" -> "Switches"
    "fan" -> "Fans"
    "media_player" -> "Media"
    "cover" -> "Blinds and covers"
    "climate" -> "Climate"
    "automation" -> "Automations"
    "lock" -> "Locks"
    "scene" -> "Scenes"
    "sensor" -> "Sensors"
    else -> HomeModel.domainName(domain)
}

/** One control on the page: lead glyph (filled when on), name · state, a switch when it toggles. */
@OptIn(ExperimentalFoundationApi::class)
@Composable
private fun HomeControlRow(t: HomeTile, reachable: Boolean, handlers: HomeHandlers) {
    val c = circuitColors
    val on = t.isOn == true
    val words = HomeModel.stateWords(t)
    val toggles = t.canToggle && reachable
    Row(
        Modifier
            .fillMaxWidth()
            .heightIn(min = 72.dp)
            .combinedClickable(
                role = if (toggles) Role.Switch else Role.Button,
                onClickLabel = if (toggles) (if (on) "Turn off" else "Turn on") else "Details",
                onLongClickLabel = "Details",
                onLongClick = { handlers.open(t) },
                onClick = { if (toggles) handlers.toggle(t) else handlers.open(t) }
            )
            .semantics {
                stateDescription = words
                if (t.canToggle) toggleableState = ToggleableState(on)
            }
            .padding(start = 16.dp, end = 16.dp, top = 8.dp, bottom = 8.dp),
        verticalAlignment = Alignment.CenterVertically
    ) {
        IconCircle(HomeModel.glyph(t.domain).vector(), if (on) c.accent else c.inkSoft, filled = on, onFilled = c.onAccentFilled)
        Spacer(Modifier.width(12.dp))
        ContentTitle(
            t.name, Modifier.weight(1f),
            supporting = words,
            titleColor = c.ink, supportingColor = c.inkSoft,
            titleLines = 1, supportingLines = 1
        )
        if (t.canToggle) {
            Spacer(Modifier.width(8.dp))
            // The row is the control; the switch only shows the state.
            Switch(checked = on, onCheckedChange = null, enabled = reachable)
        }
    }
}

/**
 * The long-press sheet: the name, the state in words, what Home Assistant
 * says besides (brightness, target, position, what is playing), a light's
 * brightness slider when it reports one, and the toggle as the one filled
 * button.
 */
@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun HomeDetailSheet(
    tile: HomeTile,
    detail: HaEntity?,
    onToggle: (HomeTile) -> Unit,
    onBrightness: (HomeTile, Int) -> Unit,
    onDismiss: () -> Unit
) {
    val c = circuitColors
    ModalBottomSheet(
        onDismissRequest = onDismiss,
        sheetState = rememberModalBottomSheetState(skipPartiallyExpanded = true),
        containerColor = MaterialTheme.colorScheme.surfaceContainer
    ) {
        Column(Modifier.fillMaxWidth().padding(horizontal = 24.dp).padding(bottom = 24.dp)) {
            Row(verticalAlignment = Alignment.CenterVertically) {
                Icon(HomeModel.glyph(tile.domain).vector(), contentDescription = null, tint = if (tile.isOn == true) c.accent else c.inkSoft)
                Spacer(Modifier.width(16.dp))
                ContentTitle(
                    tile.name, Modifier.weight(1f),
                    supporting = HomeModel.domainName(tile.domain) + " · " + HomeModel.stateWords(tile),
                    titleStyle = MaterialTheme.typography.titleLarge, titleColor = c.ink, supportingColor = c.inkSoft,
                    titleLines = 2, supportingLines = 1
                )
                IconButton(onClick = onDismiss, modifier = Modifier.size(48.dp)) {
                    Icon(Icons.Outlined.Close, contentDescription = "Close", tint = c.inkSoft)
                }
            }
            val facts = detailFacts(tile, detail)
            if (facts.isNotEmpty()) Column(
                Modifier.padding(top = 16.dp).fillMaxWidth().clip(RoundedCornerShape(16.dp)).background(MaterialTheme.colorScheme.surfaceContainerHigh)
                    .padding(horizontal = 16.dp, vertical = 8.dp)
            ) {
                facts.forEach { (label, value) ->
                    Row(Modifier.fillMaxWidth().padding(vertical = 8.dp)) {
                        Text(label, style = MaterialTheme.typography.bodyMedium, color = c.inkSoft, modifier = Modifier.weight(1f))
                        Text(value, style = MaterialTheme.typography.bodyMedium.content(), color = c.ink)
                    }
                }
            }
            val pct = HomeModel.brightnessPercent(detail)
            if (tile.domain == "light" && pct != null && tile.isOn == true) {
                var value by remember(tile.entityId, pct) { mutableFloatStateOf(pct.toFloat()) }
                Text("Brightness · ${value.toInt()}%", style = MaterialTheme.typography.bodyMedium, color = c.inkSoft, modifier = Modifier.padding(top = 16.dp))
                Slider(
                    value = value,
                    onValueChange = { value = it },
                    valueRange = 1f..100f,
                    onValueChangeFinished = { onBrightness(tile, value.toInt()) },
                    colors = SliderDefaults.colors(thumbColor = c.accent, activeTrackColor = c.accent),
                    modifier = Modifier.semantics { stateDescription = "${value.toInt()} percent" }
                )
            }
            if (tile.canToggle) Row(Modifier.padding(top = 16.dp)) {
                FilledAction(toggleVerb(tile)) { onToggle(tile); onDismiss() }
            }
        }
    }
}

/** The sheet's button: "Turn off", "Open", "Pause"… */
internal fun toggleVerb(t: HomeTile): String = when (t.domain) {
    "cover" -> if (t.isOn == true) "Close" else "Open"
    "media_player" -> if (t.state == "playing") "Pause" else if (t.isOn == true) "Turn off" else "Turn on"
    "lock" -> if (t.isOn == true) "Unlock" else "Lock"
    else -> if (t.isOn == true) "Turn off" else "Turn on"
}

/** Label · value lines for what Home Assistant says about the entity. */
private fun detailFacts(t: HomeTile, d: HaEntity?): List<Pair<String, String>> = buildList {
    HomeModel.brightnessPercent(d)?.takeIf { t.isOn == true }?.let { add("Brightness" to "$it%") }
    (d?.currentTemperature ?: t.currentTemperature)?.let { add("Now" to "$it°") }
    d?.temperature?.let { add("Set to" to "$it°") }
    d?.position?.let { add("Position" to "$it% open") }
    d?.mediaTitle?.takeIf { it.isNotBlank() }?.let { add("Playing" to it) }
}

/**
 * Pick and order the tiles: the pinned ones first (move up / down, remove),
 * then what Home Assistant has in the pinnable domains (add). One filled
 * Save when something changed; "Use Dana's picks" goes back to the defaults.
 */
@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun HomeEditSheet(
    home: HomeControls,
    entities: List<HaEntity>?,
    failed: Boolean,
    onSave: (List<String>?) -> Unit,
    onRetry: () -> Unit,
    onDismiss: () -> Unit
) {
    val c = circuitColors
    val start = remember(home) { home.pinned.map { it.entityId } }
    var ids by rememberSaveable(start) { mutableStateOf(start) }
    val names = remember(home, entities) {
        home.pinned.associate { it.entityId to (it.name to it.domain) } + entities.orEmpty().associate { it.entityId to (it.name to it.domain) }
    }
    val addable = remember(entities, ids) { HomeModel.addable(entities.orEmpty(), ids) }
    val group = MaterialTheme.colorScheme.surfaceContainerHigh
    ModalBottomSheet(
        onDismissRequest = onDismiss,
        sheetState = rememberModalBottomSheetState(skipPartiallyExpanded = true),
        containerColor = MaterialTheme.colorScheme.surfaceContainer
    ) {
        LazyColumn(Modifier.fillMaxWidth(), contentPadding = PaddingValues(start = 16.dp, end = 16.dp, bottom = 24.dp)) {
            item(key = "head") {
                Row(Modifier.fillMaxWidth().padding(start = 8.dp, bottom = 8.dp), verticalAlignment = Alignment.CenterVertically) {
                    Text("Home controls", style = MaterialTheme.typography.titleLarge, color = c.ink, modifier = Modifier.weight(1f))
                    if (ids != start) FilledAction("Save") { onSave(ids); onDismiss() }
                    else IconButton(onClick = onDismiss, modifier = Modifier.size(48.dp)) {
                        Icon(Icons.Outlined.Close, contentDescription = "Close", tint = c.inkSoft)
                    }
                }
            }
            item(key = "pinned_h") { SectionHeader("On the day", meta = ids.size.toString(), modifier = Modifier.padding(start = 8.dp, top = 8.dp)) }
            if (ids.isEmpty()) item(key = "none") {
                Text("Nothing pinned. Add some below.", style = MaterialTheme.typography.bodyMedium, color = c.inkSoft, modifier = Modifier.padding(8.dp))
            }
            ids.forEachIndexed { i, id ->
                item(key = "p_$id") {
                    val (name, domain) = names[id] ?: (id to id.substringBefore('.'))
                    EditRow(name, HomeModel.domainName(domain), HomeModel.glyph(domain), group, groupItemShape(i, ids.size)) {
                        IconButton(onClick = { ids = HomeModel.moved(ids, i, -1) }, enabled = i > 0, modifier = Modifier.size(48.dp)) {
                            Icon(Icons.Outlined.KeyboardArrowUp, contentDescription = "Move up", tint = c.inkSoft)
                        }
                        IconButton(onClick = { ids = HomeModel.moved(ids, i, 1) }, enabled = i < ids.lastIndex, modifier = Modifier.size(48.dp)) {
                            Icon(Icons.Outlined.KeyboardArrowDown, contentDescription = "Move down", tint = c.inkSoft)
                        }
                        IconButton(onClick = { ids = ids - id }, modifier = Modifier.size(48.dp)) {
                            Icon(Icons.Outlined.Close, contentDescription = "Remove", tint = c.inkSoft)
                        }
                    }
                }
            }
            item(key = "add_h") { SectionHeader("Add from Home Assistant", modifier = Modifier.padding(start = 8.dp, top = 24.dp)) }
            when {
                entities == null && failed -> item(key = "failed") {
                    Row(verticalAlignment = Alignment.CenterVertically) {
                        Text("Home Assistant didn't answer.", style = MaterialTheme.typography.bodyMedium, color = c.inkSoft, modifier = Modifier.weight(1f).padding(start = 8.dp))
                        TextAction("Try again", c.accent, onClick = onRetry)
                    }
                }
                entities == null -> item(key = "loading") {
                    Text("Reading Home Assistant…", style = MaterialTheme.typography.bodyMedium, color = c.inkSoft, modifier = Modifier.padding(8.dp))
                }
                addable.isEmpty() -> item(key = "all") {
                    Text("Everything is pinned.", style = MaterialTheme.typography.bodyMedium, color = c.inkSoft, modifier = Modifier.padding(8.dp))
                }
                else -> addable.forEachIndexed { i, e ->
                    item(key = "a_${e.entityId}") {
                        EditRow(e.name, HomeModel.domainName(e.domain), HomeModel.glyph(e.domain), group, groupItemShape(i, addable.size)) {
                            IconButton(onClick = { ids = ids + e.entityId }, enabled = ids.size < 24, modifier = Modifier.size(48.dp)) {
                                Icon(Icons.Outlined.Add, contentDescription = "Add", tint = c.accent)
                            }
                        }
                    }
                }
            }
            if (home.custom) item(key = "reset") {
                Box(Modifier.padding(top = 16.dp)) { TextAction("Use Dana's picks", c.accent) { onSave(null); onDismiss() } }
            }
        }
    }
}

@Composable
private fun EditRow(
    name: String,
    kind: String,
    glyph: HomeGlyph,
    color: androidx.compose.ui.graphics.Color,
    shape: androidx.compose.ui.graphics.Shape,
    trailing: @Composable RowScope.() -> Unit
) {
    val c = circuitColors
    Row(
        Modifier.fillMaxWidth().padding(bottom = 2.dp).clip(shape).background(color).heightIn(min = 56.dp).padding(start = 16.dp, end = 4.dp),
        verticalAlignment = Alignment.CenterVertically
    ) {
        Icon(glyph.vector(), contentDescription = null, tint = c.inkSoft, modifier = Modifier.size(24.dp))
        Spacer(Modifier.width(16.dp))
        ContentTitle(name, Modifier.weight(1f).padding(vertical = 8.dp), supporting = kind, titleStyle = MaterialTheme.typography.titleMedium, titleColor = c.ink, supportingColor = c.inkSoft)
        trailing()
    }
}

/** One plain sentence inside a group (its empty state). */
@Composable
private fun GroupSentence(text: String) {
    Text(
        text,
        style = MaterialTheme.typography.bodyLarge,
        color = circuitColors.inkSoft,
        modifier = Modifier.fillMaxWidth().padding(horizontal = 20.dp, vertical = 22.dp)
    )
}
