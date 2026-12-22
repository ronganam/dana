package io.github.ronganam.dana.ui.screens.settings

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ColumnScope
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.navigationBarsPadding
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.layout.widthIn
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.selection.selectable
import androidx.compose.foundation.selection.toggleable
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.Close
import androidx.compose.material3.Button
import androidx.compose.material3.FilledTonalButton
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.RadioButton
import androidx.compose.material3.Switch
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.takeOrElse
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.text.style.TextDirection
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import io.github.ronganam.dana.ui.screens.now.IconCircle
import io.github.ronganam.dana.ui.screens.now.NowRowLayout
import io.github.ronganam.dana.ui.components.circuit.SectionHeader
import io.github.ronganam.dana.ui.components.circuit.GroupRow
import io.github.ronganam.dana.ui.components.circuit.GroupedSection
import io.github.ronganam.dana.ui.components.circuit.GroupedSectionScope
import io.github.ronganam.dana.ui.components.circuit.PageHeader
import io.github.ronganam.dana.ui.theme.circuitColors

/*
 * Settings' building blocks: a page (PageHeader + a capped, scrolling column),
 * groups of joined rows (a link with its icon in a tonal circle, a switch, a
 * single choice, a value with an action); help lives in a row's supporting
 * line, never as a paragraph above the controls. No outlined cards, no dot labels,
 * no full-width outlined buttons (docs/design.md §3).
 */

/** A settings page: its [PageHeader] and its groups in one scrolling column (≤ 640dp on the inner screen). */
@Composable
internal fun SettingsPageFrame(title: String, onBack: (() -> Unit)?, supporting: String? = null, content: @Composable ColumnScope.() -> Unit) {
    Column(Modifier.fillMaxSize(), horizontalAlignment = Alignment.CenterHorizontally) {
        PageHeader(title, onBack, supporting = supporting)
        Column(
            Modifier
                .widthIn(max = 640.dp)
                .fillMaxWidth()
                .weight(1f)
                .verticalScroll(rememberScrollState())
                .padding(horizontal = 16.dp)
                .navigationBarsPadding()
                .padding(top = 8.dp, bottom = 24.dp),
            verticalArrangement = Arrangement.spacedBy(24.dp),
            content = content
        )
    }
}

/** A titled group of settings rows: the section header the places use, then the joined rows. */
@Composable
internal fun SettingsGroup(title: String? = null, content: GroupedSectionScope.() -> Unit) {
    Column(Modifier.fillMaxWidth()) {
        if (title != null) SectionHeader(title)
        GroupedSection(content = content)
    }
}

/**
 * A row that opens a sub-page, like Library's rows: [icon] in a tonal circle |
 * title and its state in one line. No chevron: the whole row is the link.
 */
@Composable
internal fun LinkRow(title: String, supporting: String?, icon: ImageVector?, warm: Boolean = false, onClick: () -> Unit) {
    val c = circuitColors
    NowRowLayout(
        title = title,
        supporting = supporting,
        supportingColor = if (warm) c.warm else Color.Unspecified,
        leading = icon?.let { { IconCircle(it, if (warm) c.warm else c.accent) } },
        onClick = onClick
    )
}

/**
 * A switch row: the whole row toggles (Role.Switch, so TalkBack reads and
 * flips it), the switch is its state; [supporting] is one line of help.
 */
@Composable
internal fun SwitchRow(title: String, checked: Boolean, onChange: (Boolean) -> Unit, supporting: String? = null, enabled: Boolean = true) {
    val c = circuitColors
    Row(
        Modifier
            .fillMaxWidth()
            .heightIn(min = 72.dp)
            .toggleable(value = checked, enabled = enabled, role = Role.Switch, onValueChange = onChange)
            .padding(start = 16.dp, end = 16.dp, top = 12.dp, bottom = 12.dp),
        verticalAlignment = Alignment.CenterVertically
    ) {
        Column(Modifier.weight(1f)) {
            Text(title, style = MaterialTheme.typography.titleMedium, color = if (enabled) c.ink else c.mute, maxLines = 1, overflow = TextOverflow.Ellipsis)
            if (supporting != null) Text(supporting, style = MaterialTheme.typography.bodyMedium, color = c.inkSoft, maxLines = 2, overflow = TextOverflow.Ellipsis, modifier = Modifier.padding(top = 2.dp))
        }
        Spacer(Modifier.width(12.dp))
        // The row is the control; the switch only shows its state.
        Switch(checked = checked, onCheckedChange = null, enabled = enabled)
    }
}

/** One option of a single-choice list: a radio and its words (Role.RadioButton on the row). */
@Composable
internal fun RadioRow(title: String, selected: Boolean, onClick: () -> Unit, supporting: String? = null) {
    val c = circuitColors
    Row(
        Modifier
            .fillMaxWidth()
            .heightIn(min = 56.dp)
            .selectable(selected = selected, role = Role.RadioButton, onClick = onClick)
            .padding(start = 8.dp, end = 16.dp, top = 6.dp, bottom = 6.dp),
        verticalAlignment = Alignment.CenterVertically
    ) {
        RadioButton(selected = selected, onClick = null, modifier = Modifier.size(48.dp))
        Column(Modifier.weight(1f).padding(start = 4.dp)) {
            Text(title, style = MaterialTheme.typography.titleMedium, color = c.ink, maxLines = 1, overflow = TextOverflow.Ellipsis)
            if (supporting != null) Text(supporting, style = MaterialTheme.typography.bodyMedium, color = c.inkSoft, maxLines = 2, overflow = TextOverflow.Ellipsis)
        }
    }
}

/**
 * A value row: its title, the state in words ([supporting], in [supportingColor]),
 * and at most one action at its end ([action]: a tonal or text button).
 */
@Composable
internal fun ValueRow(title: String, supporting: String?, supportingColor: Color = Color.Unspecified, action: (@Composable () -> Unit)? = null) {
    val c = circuitColors
    Row(
        Modifier.fillMaxWidth().heightIn(min = 72.dp).padding(start = 16.dp, end = if (action != null) 12.dp else 16.dp, top = 12.dp, bottom = 12.dp),
        verticalAlignment = Alignment.CenterVertically
    ) {
        Column(Modifier.weight(1f)) {
            Text(
                title,
                style = MaterialTheme.typography.titleMedium.copy(textDirection = TextDirection.Content, textAlign = TextAlign.Left),
                color = c.ink, maxLines = 1, overflow = TextOverflow.Ellipsis
            )
            if (supporting != null) Text(
                supporting, style = MaterialTheme.typography.bodyMedium, color = supportingColor.takeOrElse { c.inkSoft },
                maxLines = 2, overflow = TextOverflow.Ellipsis, modifier = Modifier.padding(top = 2.dp)
            )
        }
        if (action != null) Box(Modifier.padding(start = 8.dp)) { action() }
    }
}

/** A block inside a group row: free content with the row's padding (a slider, chips, a paragraph with its button). */
@Composable
internal fun BlockRow(content: @Composable ColumnScope.() -> Unit) {
    Column(Modifier.fillMaxWidth().padding(horizontal = 16.dp, vertical = 12.dp), verticalArrangement = Arrangement.spacedBy(8.dp), content = content)
}

/** A line of words where a group would be empty (supporting text, ink soft); help belongs in a row's supporting line. */
@Composable
internal fun HelpText(text: String, modifier: Modifier = Modifier) {
    Text(text, style = MaterialTheme.typography.bodyMedium, color = circuitColors.inkSoft, modifier = modifier.padding(horizontal = 4.dp))
}

/** The region's one emphasised action. */
@Composable
internal fun FilledAction(text: String, onClick: () -> Unit, enabled: Boolean = true) {
    Button(onClick = onClick, enabled = enabled, modifier = Modifier.heightIn(min = 48.dp)) { Text(text) }
}

/** A secondary action (tonal). */
@Composable
internal fun TonalAction(text: String, onClick: () -> Unit, enabled: Boolean = true) {
    FilledTonalButton(onClick = onClick, enabled = enabled, modifier = Modifier.heightIn(min = 48.dp)) { Text(text) }
}

/** A quiet action; [destructive] puts it in the error colour (Unpair, Stop capturing). */
@Composable
internal fun QuietAction(text: String, onClick: () -> Unit, destructive: Boolean = false, enabled: Boolean = true) {
    TextButton(onClick = onClick, enabled = enabled, modifier = Modifier.heightIn(min = 48.dp)) {
        Text(text, color = if (destructive) MaterialTheme.colorScheme.error else MaterialTheme.colorScheme.primary)
    }
}

/**
 * Removable names as rows of the group (never upload, never captured): the
 * name, and a labelled 48dp ✕ ("[removeLabel] Name") at its end.
 */
internal fun GroupedSectionScope.removableRows(names: List<Pair<String, String>>, removeLabel: String, onRemove: (String) -> Unit) {
    names.forEach { (key, label) ->
        item(key = key) {
            GroupRow(
                title = label,
                trailing = {
                    IconButton(onClick = { onRemove(key) }, modifier = Modifier.size(48.dp)) {
                        Icon(Icons.Filled.Close, contentDescription = "$removeLabel $label", tint = circuitColors.inkSoft)
                    }
                }
            )
        }
    }
}
