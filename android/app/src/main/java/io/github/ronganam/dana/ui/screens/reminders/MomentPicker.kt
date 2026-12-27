package io.github.ronganam.dana.ui.screens.reminders

import android.app.DatePickerDialog
import android.app.TimePickerDialog
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.selection.selectable
import androidx.compose.foundation.selection.selectableGroup
import androidx.compose.foundation.selection.toggleable
import androidx.compose.material3.FilterChip
import androidx.compose.material3.FilterChipDefaults
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.outlined.Check
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Switch
import androidx.compose.material3.SwitchDefaults
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.text.style.TextDirection
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import io.github.ronganam.dana.data.models.Task
import io.github.ronganam.dana.data.models.Triggers
import io.github.ronganam.dana.data.models.ZoneItem
import io.github.ronganam.dana.ui.components.circuit.LineNode
import io.github.ronganam.dana.ui.components.circuit.LocalNodeSurface
import io.github.ronganam.dana.ui.components.circuit.NodeLine
import io.github.ronganam.dana.ui.components.circuit.NodeShape
import io.github.ronganam.dana.ui.components.circuit.NodeState
import io.github.ronganam.dana.ui.components.circuit.SectionHeader
import io.github.ronganam.dana.ui.shell.rememberNow
import io.github.ronganam.dana.ui.theme.circuitColors
import java.time.LocalDateTime

/**
 * The moment picker, inline in the reminder's detail (the stage unfolded, the
 * page folded): when it reaches you, with the moments the server has — one
 * saved place (arrive or leave), waking up, the car (getting in or out), the
 * train (on it, off it) and a time — any of them together (whichever comes first). The current moments
 * head it as a line with the sentence that says what will happen. Every tap
 * saves ([onTriggers]).
 */
@OptIn(ExperimentalLayoutApi::class)
@Composable
fun MomentPicker(
    task: Task,
    places: List<ZoneItem>,
    zones: List<String>,
    onTriggers: (Triggers) -> Unit,
    modifier: Modifier = Modifier,
    /** Dana can tell when the user is on a train (`/api/me` `moments`): offer it. */
    train: Boolean = false
) {
    val c = circuitColors
    val now by rememberNow()
    val context = LocalContext.current
    val group = MaterialTheme.colorScheme.surfaceContainerLow
    val t = task.triggers
    val whens = remindWhens(task)
    fun set(next: Triggers) = onTriggers(next)
    val suggestion = remember(task, zones) { snoozeSuggestion(task, zones) }

        Column(modifier.fillMaxWidth()) {
            SectionHeader("When it reaches you")
            // What reaches you now.
            Column(Modifier.fillMaxWidth().clip(RoundedCornerShape(20.dp)).background(group).padding(start = 16.dp, end = 8.dp, top = 12.dp, bottom = 12.dp)) {
                if (whens.isNotEmpty()) CompositionLocalProvider(LocalNodeSurface provides group) {
                    NodeLine(
                        whens.map { LineNode(NodeShape.Circle, NodeState.Done, label = momentPhrase(it, now), icon = momentIcon(it)) },
                        modifier = Modifier.padding(bottom = 10.dp, end = 8.dp),
                        pulseSegment = null,
                        labelStyle = MaterialTheme.typography.bodySmall
                    )
                }
                Row(verticalAlignment = Alignment.CenterVertically) {
                    Text(
                        sentence(task, now) + if (whens.size > 1) " Whichever comes first." else "",
                        style = MaterialTheme.typography.bodyMedium,
                        color = c.ink,
                        modifier = Modifier.weight(1f).padding(vertical = 4.dp)
                    )
                    if (whens.isNotEmpty()) TextButton(onClick = { set(Triggers()) }) { Text("Clear", color = c.accent) }
                }
            }

            if (suggestion != null) SuggestionCard(suggestion, now, onMove = { set(t.applying(suggestion)) }, onKeep = null, modifier = Modifier.padding(top = 12.dp))

            // Place: one saved place, arriving or leaving.
            val placeList = places.map { it.name to it.isHome }.ifEmpty { zones.map { it to isHomeZone(it) } }
            val loc = whens.filterIsInstance<RemindWhen.Place>().firstOrNull()
            SectionHeader("Place", modifier = Modifier.padding(top = 8.dp))
            SheetGroup(group) {
                if (placeList.isEmpty()) Text(
                    "No saved places yet. Add them on Dana's web app.",
                    style = MaterialTheme.typography.bodyMedium, color = c.inkSoft, modifier = Modifier.padding(16.dp)
                )
                placeList.forEach { (name, home) ->
                    val here = loc?.zone?.equals(name, ignoreCase = true) == true
                    SheetRow(
                        icon = momentIcon(RemindWhen.Place(if (home) "home" else name, false)),
                        title = name.replaceFirstChar { it.titlecase() }
                    ) {
                        val arriving = here && !loc.leave
                        val leaving = here && loc.leave
                        val arrive = RemindWhen.Place(name, leave = false)
                        val leave = RemindWhen.Place(name, leave = true)
                        Pair2(
                            group = name.replaceFirstChar { it.titlecase() },
                            "Arrive", arriving,
                            "Leave", leaving,
                            onFirst = { set(if (arriving) t.without(arrive) else t.with(arrive)) },
                            onSecond = { set(if (leaving) t.without(leave) else t.with(leave)) }
                        )
                    }
                }
            }

            // Also: waking, the car, the train, a time.
            SectionHeader("Also", meta = "Any one reaches you", modifier = Modifier.padding(top = 8.dp))
            SheetGroup(group) {
                SheetRow(
                    icon = momentIcon(RemindWhen.Wake), title = "On waking",
                    toggle = Toggle(t.wake == true) { on -> set(if (on) t.with(RemindWhen.Wake) else t.without(RemindWhen.Wake)) }
                ) { MomentSwitch(t.wake == true) }
                val car = whens.filterIsInstance<RemindWhen.Car>().firstOrNull()
                SheetRow(icon = momentIcon(RemindWhen.Car(false)), title = "Car") {
                    Pair2(
                        group = "Car",
                        "Get in", car != null && !car.leave,
                        "Get out", car != null && car.leave,
                        onFirst = { set(if (car != null && !car.leave) t.without(car) else t.with(RemindWhen.Car(false))) },
                        onSecond = { set(if (car != null && car.leave) t.without(car) else t.with(RemindWhen.Car(true))) }
                    )
                }
                val ride = whens.filterIsInstance<RemindWhen.Train>().firstOrNull()
                if (train || ride != null) SheetRow(icon = momentIcon(RemindWhen.Train(false)), title = "Train") {
                    Pair2(
                        group = "Train",
                        "On it", ride != null && !ride.leave,
                        "Off it", ride != null && ride.leave,
                        onFirst = { set(if (ride != null && !ride.leave) t.without(ride) else t.with(RemindWhen.Train(false))) },
                        onSecond = { set(if (ride != null && ride.leave) t.without(ride) else t.with(RemindWhen.Train(true))) }
                    )
                }
                val at = whens.filterIsInstance<RemindWhen.At>().firstOrNull()
                SheetRow(
                    icon = momentIcon(RemindWhen.At(now)),
                    title = "At a time",
                    subtitle = at?.let { timePhrase(it.time, now).replaceFirstChar { c -> c.titlecase() } },
                    toggle = Toggle(at != null) { on -> set(if (on) t.with(RemindWhen.At(defaultTime(now))) else t.without(RemindWhen.At(now))) }
                ) { MomentSwitch(at != null) }
                if (at != null) FlowRow(
                    Modifier.padding(start = 60.dp, end = 12.dp, bottom = 12.dp),
                    horizontalArrangement = Arrangement.spacedBy(8.dp),
                    verticalArrangement = Arrangement.spacedBy(8.dp)
                ) {
                    val quick = quickTimes(now)
                    if (quick.none { it.second == at.time }) TimeChoice(timeLabel(at.time, now), true) {}
                    quick.forEach { (label, time) -> TimeChoice(label, time == at.time) { set(t.with(RemindWhen.At(time))) } }
                    TimeChoice("Other", false) {
                        val start = at.time
                        DatePickerDialog(context, { _, y, m, d ->
                            TimePickerDialog(context, { _, h, min ->
                                set(t.with(RemindWhen.At(LocalDateTime.of(y, m + 1, d, h, min))))
                            }, start.hour, start.minute, true).show()
                        }, start.year, start.monthValue - 1, start.dayOfMonth).apply {
                            datePicker.minDate = System.currentTimeMillis() - 1000
                        }.show()
                    }
                }
            }

        }
}

@Composable
private fun SheetGroup(color: androidx.compose.ui.graphics.Color, content: @Composable ColumnScope.() -> Unit) {
    Column(Modifier.fillMaxWidth().clip(RoundedCornerShape(24.dp)).background(color).padding(vertical = 4.dp)) {
        CompositionLocalProvider(LocalNodeSurface provides color) { content() }
    }
}

/** A row that is one switch: the whole row toggles it (TalkBack reads it as a switch). */
private class Toggle(val on: Boolean, val onChange: (Boolean) -> Unit)

/** icon | title (and subtitle) | the row's control at the end. With [toggle] the whole row is the switch. */
@Composable
private fun SheetRow(icon: ImageVector?, title: String, subtitle: String? = null, toggle: Toggle? = null, control: @Composable () -> Unit) {
    val c = circuitColors
    Row(
        Modifier.fillMaxWidth()
            .then(if (toggle != null) Modifier.toggleable(value = toggle.on, role = Role.Switch, onValueChange = toggle.onChange) else Modifier)
            .heightIn(min = 56.dp).padding(start = 16.dp, end = 12.dp),
        verticalAlignment = Alignment.CenterVertically
    ) {
        Box(Modifier.width(28.dp), contentAlignment = Alignment.Center) {
            if (icon != null) Icon(icon, contentDescription = null, tint = c.inkSoft, modifier = Modifier.size(22.dp))
        }
        Spacer(Modifier.width(16.dp))
        Column(Modifier.weight(1f)) {
            Text(title, style = MaterialTheme.typography.titleMedium, color = c.ink, maxLines = 1, overflow = TextOverflow.Ellipsis)
            if (subtitle != null) Text(subtitle, style = MaterialTheme.typography.bodyMedium, color = c.inkSoft, maxLines = 1, overflow = TextOverflow.Ellipsis)
        }
        Spacer(Modifier.width(8.dp))
        control()
    }
}

/**
 * Two joined choices (Arrive | Leave, Get in | Get out): the chosen one on
 * the tonal accent with a check; tap it again to clear. One selectable group
 * for TalkBack, each half named with its [group] ("Car, Get in, selected").
 */
@Composable
private fun Pair2(group: String, first: String, firstOn: Boolean, second: String, secondOn: Boolean, onFirst: () -> Unit, onSecond: () -> Unit) {
    Row(Modifier.selectableGroup().semantics { contentDescription = group }, horizontalArrangement = Arrangement.spacedBy(2.dp)) {
        Half("$group, $first", first, firstOn, RoundedCornerShape(topStart = 20.dp, bottomStart = 20.dp, topEnd = 6.dp, bottomEnd = 6.dp), onFirst)
        Half("$group, $second", second, secondOn, RoundedCornerShape(topStart = 6.dp, bottomStart = 6.dp, topEnd = 20.dp, bottomEnd = 20.dp), onSecond)
    }
}

@Composable
private fun Half(spoken: String, label: String, on: Boolean, shape: RoundedCornerShape, onClick: () -> Unit) {
    val c = circuitColors
    Row(
        Modifier.clip(shape).background(if (on) c.indicator else MaterialTheme.colorScheme.surfaceContainerHighest)
            .selectable(selected = on, role = Role.RadioButton, onClick = onClick)
            .semantics(mergeDescendants = true) { contentDescription = spoken }
            .heightIn(min = 48.dp).widthIn(min = 72.dp).padding(horizontal = 12.dp),
        verticalAlignment = Alignment.CenterVertically,
        horizontalArrangement = Arrangement.Center
    ) {
        if (on) Icon(Icons.Outlined.Check, contentDescription = null, tint = c.onIndicator, modifier = Modifier.size(16.dp).padding(end = 2.dp))
        Text(label, style = MaterialTheme.typography.labelLarge, color = if (on) c.onIndicator else c.ink, maxLines = 1)
    }
}

/** The switch drawn at a [Toggle] row's end; the row itself takes the taps. */
@Composable
private fun MomentSwitch(on: Boolean) {
    val c = circuitColors
    Switch(
        checked = on,
        onCheckedChange = null,
        colors = SwitchDefaults.colors(checkedTrackColor = c.accentFilled, checkedThumbColor = c.onAccentFilled)
    )
}

/** One of the quick times: an M3 choice chip, the picked one on the tonal accent. */
@Composable
private fun TimeChoice(label: String, on: Boolean, onClick: () -> Unit) {
    val c = circuitColors
    FilterChip(
        selected = on,
        onClick = onClick,
        label = { Text(label, maxLines = 1) },
        leadingIcon = if (on) ({ Icon(Icons.Outlined.Check, contentDescription = null, modifier = Modifier.size(18.dp)) }) else null,
        colors = FilterChipDefaults.filterChipColors(
            containerColor = MaterialTheme.colorScheme.surfaceContainerHighest, labelColor = c.ink,
            selectedContainerColor = c.indicator, selectedLabelColor = c.onIndicator, selectedLeadingIconColor = c.onIndicator
        ),
        border = null
    )
}
