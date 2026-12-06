package io.github.ronganam.dana.ui.screens.review

import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.outlined.ArrowDropDown
import androidx.compose.material.icons.outlined.Check
import androidx.compose.material.icons.outlined.Close
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.semantics.stateDescription
import androidx.compose.ui.text.SpanStyle
import androidx.compose.ui.text.buildAnnotatedString
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.text.style.TextDirection
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.text.withStyle
import androidx.compose.ui.unit.dp
import io.github.ronganam.dana.data.models.ReviewItem
import io.github.ronganam.dana.data.models.WeeklyReview
import io.github.ronganam.dana.ui.components.MenuEntry
import io.github.ronganam.dana.ui.components.OverflowMenu
import io.github.ronganam.dana.ui.components.circuit.GroupedSection
import io.github.ronganam.dana.ui.components.circuit.MomentColumn
import io.github.ronganam.dana.ui.components.circuit.MomentHeading
import io.github.ronganam.dana.ui.components.circuit.MomentLayout
import io.github.ronganam.dana.ui.components.circuit.MomentLead
import io.github.ronganam.dana.ui.components.circuit.MomentScaffold
import io.github.ronganam.dana.ui.components.circuit.SectionHeader
import io.github.ronganam.dana.ui.screens.common.LoadingLine
import io.github.ronganam.dana.ui.screens.now.FilledAction
import io.github.ronganam.dana.ui.screens.now.IconCircle
import io.github.ronganam.dana.ui.screens.now.TextAction
import io.github.ronganam.dana.ui.screens.now.TonalAction
import io.github.ronganam.dana.ui.theme.circuitColors
import io.github.ronganam.dana.ui.theme.hues
import io.github.ronganam.dana.ui.viewmodels.MainViewModel
import io.github.ronganam.dana.ui.viewmodels.ReviewController
import java.time.Instant
import java.time.LocalDate
import java.time.ZoneOffset

/**
 * The weekly review as a full page over the shell: a guided, decisive pass
 * through what slipped. Top: the week in words and one filled "Apply N
 * changes". Body: the server's sections, each proposal one row (a checkbox,
 * the title, why it's here, the proposed change as one tonal control opening
 * the allowed actions; dated ones open a date picker). Wide (≥ 700dp): the
 * week and the sections as a list with progress on the left, the picked
 * section's proposals on the right. Then a finished state with what changed,
 * a skipped state, and "No review yet → Make one now".
 */
@Composable
fun ReviewScreen(viewModel: MainViewModel, onClose: () -> Unit) {
    val c = viewModel.reviewController
    val review by c.review.collectAsState()
    val items by c.items.collectAsState()
    val loaded by c.loaded.collectAsState()
    val busy by c.busy.collectAsState()
    LaunchedEffect(Unit) { c.fetch() }

    val r = review
    val pending = r?.status == "pending"
    val changes = items.count { it.changes }
    val groups = remember(r, items) { r?.let { ReviewWords.groups(it, items) }.orEmpty() }

    MomentScaffold(
        title = "Weekly review",
        onClose = onClose,
        actions = {
            if (r != null) OverflowMenu(
                listOfNotNull(
                    MenuEntry("Make a fresh review") { c.generate() },
                    MenuEntry("Skip this week") { c.dismiss() }.takeIf { pending }
                ),
                label = "More for the review"
            )
        },
        bottomBar = { layout ->
            if (pending && items.isNotEmpty() && !layout.wide) ApplyBar(changes, busy, layout) { c.apply() }
        }
    ) { layout ->
        when {
            r == null && !loaded -> LoadingLine()
            r == null -> NoReview(layout, busy) { c.generate() }
            r.status == "applied" -> Finished(r, items, layout, onClose)
            r.status != "pending" -> Skipped(r, layout, busy, onAgain = { c.generate() }, onClose = onClose)
            items.isEmpty() -> MomentColumn(layout) {
                WeekHero(r)
                Text("Nothing to decide this week: your lists are in good shape.", style = MaterialTheme.typography.bodyLarge, color = circuitColors.inkSoft, modifier = Modifier.padding(top = 24.dp))
                Box(Modifier.padding(top = 24.dp)) { FilledAction("Close", onClose) }
            }
            layout.wide -> WideReview(r, groups, changes, busy, layout, c)
            else -> MomentColumn(layout, bottom = 24.dp) {
                WeekHero(r)
                groups.forEach { g ->
                    GroupBlock(g, r.groups, c, Modifier.padding(top = 32.dp))
                }
                Box(Modifier.padding(top = 16.dp)) { TextAction("Skip this week", circuitColors.accent) { c.dismiss() } }
            }
        }
    }
}

/** The week: "Your week", its dates, Dana's headline as the lead, then the counts as a sentence and the summary lines. */
@Composable
private fun WeekHero(r: WeeklyReview, modifier: Modifier = Modifier) {
    val c = circuitColors
    Column(modifier.fillMaxWidth().padding(top = 8.dp)) {
        MomentHeading("Your week", ReviewWords.weekLabel(r.week))
        if (r.headline.isNotBlank()) Text(
            r.headline, style = MomentLead, color = c.ink,
            modifier = Modifier.fillMaxWidth().padding(top = 24.dp)
        )
        ReviewWords.weekSentence(r.stats)?.let {
            Text(it, style = MaterialTheme.typography.bodyLarge, color = c.inkSoft, modifier = Modifier.padding(top = 12.dp))
        }
        val lines = r.summary.filter { it.isNotBlank() && it.trim() != r.headline.trim() }
        if (lines.isNotEmpty()) Column(Modifier.padding(top = 16.dp), verticalArrangement = Arrangement.spacedBy(10.dp)) {
            lines.forEach { PointLine(it) }
        }
    }
}

/** One point: a small accent node and the line in its own direction. */
@Composable
internal fun PointLine(text: String) {
    val c = circuitColors
    Row(verticalAlignment = Alignment.Top) {
        Box(Modifier.padding(top = 9.dp).size(6.dp).clip(CircleShape).background(c.accent))
        Text(
            text,
            style = MaterialTheme.typography.bodyLarge.copy(textDirection = TextDirection.Content, textAlign = TextAlign.Left),
            color = c.ink,
            modifier = Modifier.padding(start = 14.dp).weight(1f)
        )
    }
}

/** The cover's sticky action: one filled "Apply N changes" across the bottom. */
@Composable
private fun ApplyBar(changes: Int, busy: Boolean, layout: MomentLayout, onApply: () -> Unit) {
    Column(Modifier.fillMaxWidth().background(MaterialTheme.colorScheme.background)) {
        HorizontalDivider(thickness = 1.dp, color = MaterialTheme.colorScheme.outlineVariant)
        ApplyButton(changes, busy, Modifier.fillMaxWidth().padding(horizontal = layout.gutter, vertical = 12.dp), onApply)
    }
}

@Composable
private fun ApplyButton(changes: Int, busy: Boolean, modifier: Modifier = Modifier, onApply: () -> Unit) {
    val c = circuitColors
    val enabled = changes > 0 && !busy
    Box(
        modifier
            .heightIn(min = 52.dp)
            .clip(RoundedCornerShape(26.dp))
            .background(io.github.ronganam.dana.ui.components.accentFill(enabled))
            .clickable(enabled = enabled, role = Role.Button, onClick = onApply)
            .padding(horizontal = 24.dp, vertical = 14.dp),
        contentAlignment = Alignment.Center
    ) {
        if (busy) CircularProgressIndicator(Modifier.size(20.dp), strokeWidth = 2.dp, color = c.onAccentFilled)
        else Text(ReviewWords.applyLabel(changes), style = MaterialTheme.typography.labelLarge, color = c.onAccentFilled, maxLines = 1)
    }
}

/** A section: its title with "2 of 3 to change", a text "Tick all" / "Untick all", then its rows as one group. */
@Composable
private fun GroupBlock(g: ReviewGroup, listGroups: List<String>, c: ReviewController, modifier: Modifier = Modifier) {
    val cc = circuitColors
    val tickable = g.items.filter { it.action != "keep" }
    val allOn = tickable.isNotEmpty() && tickable.all { it.enabled }
    Column(modifier.fillMaxWidth()) {
        Row(verticalAlignment = Alignment.CenterVertically) {
            SectionHeader(g.title, Modifier.weight(1f), meta = if (g.more > 0) "${g.items.size} of ${g.items.size + g.more}" else g.items.size.toString())
            if (tickable.size > 1) Box(Modifier.padding(start = 4.dp, bottom = 8.dp)) {
                TextAction(if (allOn) "Untick all" else "Tick all", cc.accent) { c.setMany(g.items.map { it.ref }.toSet(), !allOn) }
            }
        }
        GroupedSection {
            g.items.forEach { item -> item(key = item.ref) { ReviewRow(item, listGroups, c) } }
        }
    }
}

/**
 * One proposal: the checkbox, the title (one line) and why it's here (one
 * line, the reason in warm when it slipped), then the proposed change as one
 * tonal control; a tap on the row ticks it.
 */
@Composable
private fun ReviewRow(item: ReviewItem, listGroups: List<String>, c: ReviewController) {
    val cc = circuitColors
    val today = LocalDate.now()
    val keep = item.action == "keep"
    var menu by remember { mutableStateOf(false) }
    var groupMenu by remember { mutableStateOf(false) }
    var picking by remember { mutableStateOf(false) }
    Row(
        Modifier
            .fillMaxWidth()
            .heightIn(min = 72.dp)
            .clickable(enabled = !keep, role = Role.Checkbox, onClickLabel = if (item.enabled) "Leave it out" else "Include it") { c.toggle(item.ref) }
            .semantics { stateDescription = if (item.changes) "Will change" else "Left as is" }
            .padding(start = 4.dp, end = 12.dp, top = 8.dp, bottom = 8.dp),
        verticalAlignment = Alignment.CenterVertically
    ) {
        Checkbox(
            checked = item.changes,
            onCheckedChange = { c.toggle(item.ref) },
            enabled = !keep,
            colors = CheckboxDefaults.colors(checkedColor = cc.accent, checkmarkColor = MaterialTheme.colorScheme.onPrimary, uncheckedColor = cc.mute)
        )
        Column(Modifier.weight(1f).padding(start = 4.dp)) {
            Text(
                item.title,
                style = MaterialTheme.typography.titleMedium.copy(textDirection = TextDirection.Content, textAlign = TextAlign.Left),
                color = if (item.changes) cc.ink else cc.inkSoft,
                maxLines = 1,
                overflow = TextOverflow.Ellipsis,
                modifier = Modifier.fillMaxWidth()
            )
            val (why, slipped) = ReviewWords.why(item)
            val more = ReviewWords.detail(item)
            if (why.isNotBlank() || more.isNotBlank()) Text(
                buildAnnotatedString {
                    if (why.isNotBlank()) withStyle(SpanStyle(color = if (slipped) cc.warm else cc.inkSoft)) { append(why) }
                    if (why.isNotBlank() && more.isNotBlank()) append(" · ")
                    if (more.isNotBlank()) append(io.github.ronganam.dana.ui.components.isolate(more))
                },
                style = MaterialTheme.typography.bodyMedium.copy(textAlign = TextAlign.Left),
                color = cc.inkSoft,
                maxLines = 1,
                overflow = TextOverflow.Ellipsis,
                modifier = Modifier.fillMaxWidth().padding(top = 2.dp)
            )
        }
        Spacer(Modifier.width(8.dp))
        Box {
            ChoiceControl(ReviewWords.choiceLabel(item, today), on = item.changes) { menu = true }
            DropdownMenu(
                expanded = menu, onDismissRequest = { menu = false },
                shape = RoundedCornerShape(14.dp), containerColor = MaterialTheme.colorScheme.surfaceContainerHigh
            ) {
                item.choices.filter { it != "move_group" || listGroups.size > 1 || (listGroups.size == 1 && listGroups[0] != item.group) }.forEach { a ->
                    DropdownMenuItem(
                        text = { Text(ReviewWords.menuLabel(a), style = MaterialTheme.typography.bodyLarge) },
                        trailingIcon = if (a == item.action) ({ Icon(Icons.Outlined.Check, contentDescription = "Chosen", tint = cc.accent) }) else null,
                        onClick = {
                            menu = false
                            c.choose(item.ref, a)
                            when {
                                a in ReviewItem.DATED -> picking = true
                                a == "move_group" && listGroups.size > 1 -> groupMenu = true
                            }
                        }
                    )
                }
            }
            DropdownMenu(
                expanded = groupMenu, onDismissRequest = { groupMenu = false },
                shape = RoundedCornerShape(14.dp), containerColor = MaterialTheme.colorScheme.surfaceContainerHigh
            ) {
                listGroups.forEach { g ->
                    DropdownMenuItem(
                        text = { Text(g, style = MaterialTheme.typography.bodyLarge.copy(textDirection = TextDirection.Content)) },
                        trailingIcon = if (g == item.group) ({ Icon(Icons.Outlined.Check, contentDescription = "Chosen", tint = cc.accent) }) else null,
                        onClick = { groupMenu = false; c.setGroup(item.ref, g) }
                    )
                }
            }
        }
    }
    if (picking) DatePick(item, onPick = { c.setDate(item.ref, it) }, onDone = { picking = false })
}

/** The proposed change as a tonal pill with ▾ (a quiet outline-less pill while the row is left out). */
@Composable
private fun ChoiceControl(label: String, on: Boolean, onClick: () -> Unit) {
    val c = circuitColors
    Box(
        Modifier.heightIn(min = 48.dp).clip(RoundedCornerShape(24.dp)).clickable(role = Role.DropdownList, onClickLabel = "Change what happens", onClick = onClick)
            .semantics { contentDescription = "$label. Change what happens" },
        contentAlignment = Alignment.Center
    ) {
        Row(
            Modifier
                .heightIn(min = 40.dp)
                .widthIn(max = 188.dp)
                .clip(RoundedCornerShape(20.dp))
                .background(if (on) c.accentTonal.copy(alpha = if (hues.dark) 0.85f else 1f) else MaterialTheme.colorScheme.surfaceContainerHigh)
                .padding(start = 14.dp, end = 8.dp),
            verticalAlignment = Alignment.CenterVertically
        ) {
            Text(
                label,
                style = MaterialTheme.typography.labelLarge,
                color = if (on) c.onAccentTonal else c.inkSoft,
                maxLines = 1,
                overflow = TextOverflow.Ellipsis,
                modifier = Modifier.weight(1f, fill = false)
            )
            Icon(Icons.Outlined.ArrowDropDown, contentDescription = null, tint = if (on) c.onAccentTonal else c.inkSoft, modifier = Modifier.size(20.dp))
        }
    }
}

@OptIn(ExperimentalMaterial3Api::class)
@Composable
private fun DatePick(item: ReviewItem, onPick: (LocalDate) -> Unit, onDone: () -> Unit) {
    val tomorrow = LocalDate.now().plusDays(1)
    val initial = runCatching { LocalDate.parse(item.dueDate?.take(10)) }.getOrNull()?.takeIf { !it.isBefore(tomorrow) } ?: tomorrow
    val state = rememberDatePickerState(
        initialSelectedDateMillis = initial.atStartOfDay(ZoneOffset.UTC).toInstant().toEpochMilli(),
        selectableDates = object : SelectableDates {
            override fun isSelectableDate(utcTimeMillis: Long) =
                !Instant.ofEpochMilli(utcTimeMillis).atZone(ZoneOffset.UTC).toLocalDate().isBefore(tomorrow)
        }
    )
    DatePickerDialog(
        onDismissRequest = onDone,
        confirmButton = {
            TextButton(onClick = {
                state.selectedDateMillis?.let { onPick(Instant.ofEpochMilli(it).atZone(ZoneOffset.UTC).toLocalDate()) }
                onDone()
            }) { Text("Set date") }
        },
        dismissButton = { TextButton(onClick = onDone) { Text("Cancel") } }
    ) {
        DatePicker(state, title = {
            Text(
                when (item.action) { "snooze" -> "Snooze until"; "reach_out" -> "Remind me to reach out on"; else -> "New date" },
                style = MaterialTheme.typography.titleMedium,
                modifier = Modifier.padding(start = 24.dp, end = 12.dp, top = 16.dp)
            )
        })
    }
}

/**
 * Wide: the week, Apply and the sections (each with its count and a tick
 * once looked at) on the left; the picked section's proposals on the right,
 * with "Next: …" leading through them.
 */
@Composable
private fun WideReview(r: WeeklyReview, groups: List<ReviewGroup>, changes: Int, busy: Boolean, layout: MomentLayout, c: ReviewController) {
    val cc = circuitColors
    var picked by rememberSaveable(r.id) { mutableStateOf(groups.firstOrNull()?.key) }
    var seen by rememberSaveable(r.id) { mutableStateOf(listOf<String>()) }
    val current = groups.firstOrNull { it.key == picked } ?: groups.firstOrNull()
    val pick: (String) -> Unit = { k -> current?.key?.let { if (it !in seen) seen = seen + it }; picked = k }
    Row(Modifier.fillMaxSize().padding(horizontal = layout.gutter), horizontalArrangement = Arrangement.spacedBy(32.dp)) {
        Column(
            Modifier.weight(0.42f).widthIn(max = 460.dp).fillMaxHeight().verticalScroll(rememberScrollState()).padding(bottom = 32.dp)
        ) {
            WeekHero(r)
            ApplyButton(changes, busy, Modifier.padding(top = 28.dp).fillMaxWidth()) { c.apply() }
            Box(Modifier.padding(top = 4.dp).align(Alignment.CenterHorizontally)) { TextAction("Skip this week", cc.accent) { c.dismiss() } }
            SectionHeader("Sections", Modifier.padding(top = 24.dp), meta = "${seen.count { k -> groups.any { it.key == k } }} of ${groups.size} looked at")
            GroupedSection {
                groups.forEach { g ->
                    item(key = "s_" + g.key) {
                        SectionRow(g, selected = g.key == current?.key, seen = g.key in seen) { pick(g.key) }
                    }
                }
            }
        }
        Column(Modifier.weight(0.58f).fillMaxHeight().verticalScroll(rememberScrollState()).padding(top = 8.dp, bottom = 32.dp)) {
            if (current != null) {
                GroupBlock(current, r.groups, c)
                val next = groups.getOrNull(groups.indexOf(current) + 1)
                Row(Modifier.fillMaxWidth().padding(top = 16.dp), horizontalArrangement = Arrangement.End) {
                    if (next != null) TonalAction("Next section") { pick(next.key) }
                    else if (current.key !in seen) TonalAction("Looks right") { seen = seen + current.key }
                }
            }
        }
    }
}

/** A section in the wide list: a tick once looked at (else its count), the title, how many will change. */
@Composable
private fun SectionRow(g: ReviewGroup, selected: Boolean, seen: Boolean, onClick: () -> Unit) {
    val c = circuitColors
    io.github.ronganam.dana.ui.screens.now.NowRowLayout(
        title = g.title,
        supporting = ReviewWords.sectionLine(g),
        leading = {
            if (seen) IconCircle(Icons.Outlined.Check, hues.sage)
            else Box(Modifier.size(40.dp).clip(CircleShape).background(MaterialTheme.colorScheme.surfaceContainerHigh), contentAlignment = Alignment.Center) {
                Text(g.items.size.toString(), style = MaterialTheme.typography.labelLarge, color = c.inkSoft)
            }
        },
        selected = selected,
        onClick = onClick
    )
}

/** No review yet: one sentence and the one filled action. */
@Composable
private fun NoReview(layout: MomentLayout, busy: Boolean, onMake: () -> Unit) {
    MomentColumn(layout) {
        MomentHeading("Your week", "No review yet")
        Text(
            "Dana goes through what slipped every Saturday evening and proposes what to do with each. You can make this week's now.",
            style = MomentLead.copy(fontSize = MaterialTheme.typography.titleLarge.fontSize, lineHeight = MaterialTheme.typography.titleLarge.lineHeight),
            color = circuitColors.inkSoft,
            modifier = Modifier.padding(top = 24.dp)
        )
        Box(Modifier.padding(top = 28.dp)) {
            if (busy) Row(verticalAlignment = Alignment.CenterVertically) {
                CircularProgressIndicator(Modifier.size(20.dp), strokeWidth = 2.dp)
                Text("Looking at your week…", style = MaterialTheme.typography.bodyLarge, color = circuitColors.inkSoft, modifier = Modifier.padding(start = 12.dp))
            } else FilledAction("Make one now", onMake)
        }
    }
}

/** Applied: "Done — 7 changes made", what changed (and what couldn't), Close. */
@Composable
private fun Finished(r: WeeklyReview, chosen: List<ReviewItem>, layout: MomentLayout, onClose: () -> Unit) {
    val today = LocalDate.now()
    val outcomes = r.result?.items.orEmpty()
    val title: @Composable () -> Unit = {
        MomentHeading(ReviewWords.doneTitle(r), ReviewWords.doneLine(r).ifBlank { null })
        if (r.headline.isNotBlank()) Text(r.headline, style = MomentLead, color = circuitColors.inkSoft, modifier = Modifier.padding(top = 24.dp))
        if (outcomes.isEmpty()) Text("Your choices are in your lists. Dana makes the next review on Saturday evening.", style = MaterialTheme.typography.bodyLarge, color = circuitColors.inkSoft, modifier = Modifier.padding(top = 16.dp))
        Box(Modifier.padding(top = 28.dp)) { FilledAction("Close", onClose) }
    }
    val list: @Composable (Modifier) -> Unit = { m ->
        if (outcomes.isNotEmpty()) Column(m) {
            SectionHeader("What changed", meta = outcomes.size.toString())
            GroupedSection {
                outcomes.forEach { o ->
                    item(key = o.ref) {
                        val name = r.items.firstOrNull { it.ref == o.ref }?.title ?: "An item"
                        io.github.ronganam.dana.ui.screens.now.NowRowLayout(
                            title = name,
                            supporting = ReviewWords.outcomeLine(o, chosen.firstOrNull { it.ref == o.ref }, today),
                            supportingColor = if (o.ok) circuitColors.inkSoft else MaterialTheme.colorScheme.error,
                            leading = {
                                if (o.ok) IconCircle(Icons.Outlined.Check, hues.sage)
                                else IconCircle(Icons.Outlined.Close, MaterialTheme.colorScheme.error)
                            }
                        )
                    }
                }
            }
        }
    }
    if (layout.wide) Row(Modifier.fillMaxSize().padding(horizontal = layout.gutter), horizontalArrangement = Arrangement.spacedBy(32.dp)) {
        Column(Modifier.weight(0.42f).padding(top = 8.dp)) { title() }
        Column(Modifier.weight(0.58f).fillMaxHeight().verticalScroll(rememberScrollState()).padding(top = 8.dp, bottom = 32.dp)) { list(Modifier) }
    } else MomentColumn(layout) {
        Column(Modifier.padding(top = 8.dp)) { title() }
        list(Modifier.padding(top = 32.dp))
    }
}

/** Skipped: says so, with a way to make a new one. */
@Composable
private fun Skipped(r: WeeklyReview, layout: MomentLayout, busy: Boolean, onAgain: () -> Unit, onClose: () -> Unit) {
    MomentColumn(layout) {
        Column(Modifier.padding(top = 8.dp)) {
            MomentHeading("Skipped this week", ReviewWords.weekLabel(r.week))
            Text(
                "Nothing was changed. Dana makes the next review on Saturday evening.",
                style = MaterialTheme.typography.bodyLarge, color = circuitColors.inkSoft, modifier = Modifier.padding(top = 20.dp)
            )
            Row(Modifier.padding(top = 28.dp), horizontalArrangement = Arrangement.spacedBy(12.dp), verticalAlignment = Alignment.CenterVertically) {
                FilledAction("Close", onClose)
                if (busy) CircularProgressIndicator(Modifier.size(20.dp), strokeWidth = 2.dp) else TonalAction("Make a new one", onAgain)
            }
        }
    }
}
