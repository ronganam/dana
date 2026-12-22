package io.github.ronganam.dana.ui.screens.review

import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.outlined.DriveFileMove
import androidx.compose.material.icons.automirrored.outlined.HelpOutline
import androidx.compose.material.icons.automirrored.outlined.Undo
import androidx.compose.material.icons.filled.MoreHoriz
import androidx.compose.material.icons.outlined.*
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.semantics.stateDescription
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.text.style.TextDirection
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import io.github.ronganam.dana.data.models.ReviewItem
import io.github.ronganam.dana.data.models.WeeklyReview
import io.github.ronganam.dana.ui.components.MenuEntry
import io.github.ronganam.dana.ui.components.OverflowMenu
import io.github.ronganam.dana.ui.components.circuit.FoldRow
import io.github.ronganam.dana.ui.components.circuit.GroupedSection
import io.github.ronganam.dana.ui.components.circuit.MomentColumn
import io.github.ronganam.dana.ui.components.circuit.MomentHeader
import io.github.ronganam.dana.ui.components.circuit.MomentLayout
import io.github.ronganam.dana.ui.components.circuit.MomentRow
import io.github.ronganam.dana.ui.components.circuit.MomentScaffold
import io.github.ronganam.dana.ui.components.circuit.SectionHeader
import io.github.ronganam.dana.ui.components.isolate
import io.github.ronganam.dana.ui.screens.common.LoadingLine
import io.github.ronganam.dana.ui.screens.now.FilledAction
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
 * The weekly review as a full page over the shell. What can't be taken back
 * lightly (a deletion, a money target) asks one by one and is never ticked
 * for you; everything else Dana proposes is one row per verb ("Give 3
 * reminders new dates") that unfolds into its items, each with its reason in
 * full and its choice; what stays as it is comes last. Then the week itself:
 * what was finished, spending, the coming days. One filled button says
 * exactly what it will do. Wide (≥ 700dp): the questions and the week on the
 * left, what Dana will do on the right, the button under both. After Apply
 * each change can be taken back.
 */
@Composable
fun ReviewScreen(viewModel: MainViewModel, onClose: () -> Unit) {
    LaunchedEffect(Unit) { viewModel.reviewController.fetch() }
    ReviewPage(viewModel.reviewController, onClose)
}

@Composable
fun ReviewPage(c: ReviewController, onClose: () -> Unit, today: LocalDate = LocalDate.now()) {
    val review by c.review.collectAsState()
    val items by c.items.collectAsState()
    val loaded by c.loaded.collectAsState()
    val busy by c.busy.collectAsState()

    val r = review
    val pending = r?.status == "pending"
    val plan = remember(r, items) { r?.let { ReviewPlanner.plan(it, items) } }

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
            if (pending && items.isNotEmpty() && plan != null) ApplyBar(plan, items, busy, layout.gutter) { c.apply() }
        }
    ) { layout ->
        when {
            r == null && !loaded -> LoadingLine()
            r == null || plan == null -> NoReview(layout, busy) { c.generate() }
            r.status == "applied" -> Applied(r, items, c, layout, today, onClose)
            r.status != "pending" -> Skipped(r, layout, busy, onAgain = { c.generate() }, onClose = onClose)
            layout.wide -> WideReview(r, plan, items, layout, c, today)
            else -> MomentColumn(layout, bottom = 24.dp) {
                WeekHeader(r, Modifier.padding(top = 4.dp))
                Column(Modifier.padding(top = 28.dp), verticalArrangement = Arrangement.spacedBy(28.dp)) {
                    Asks(plan, r, c, today)
                    Changes(plan, r, c, today)
                    if (items.isEmpty()) NothingToDecide()
                    WeekPanel(r)
                }
            }
        }
    }
}

/** "Your week · Week 50 · 7–13 Dec", Dana's headline, and her lines about it as plain text. */
@Composable
private fun WeekHeader(r: WeeklyReview, modifier: Modifier = Modifier) {
    Column(modifier.fillMaxWidth()) {
        MomentHeader(listOfNotNull("Your week", ReviewWords.weekLabel(r.week)).joinToString(" · "), r.headline.ifBlank { "Your week" })
        // At large text sizes the decisions come first; the week's panel says the same in numbers.
        if (LocalDensity.current.fontScale < 1.3f) r.summary.filter { it.isNotBlank() && it.trim() != r.headline.trim() }.forEachIndexed { i, line ->
            Text(
                line, style = MaterialTheme.typography.bodyLarge.copy(textDirection = TextDirection.Content, textAlign = TextAlign.Left),
                color = circuitColors.inkSoft, modifier = Modifier.fillMaxWidth().padding(top = if (i == 0) 12.dp else 4.dp)
            )
        }
    }
}

@Composable
private fun NothingToDecide() {
    Text("Nothing to decide this week: your lists are in good shape.", style = MaterialTheme.typography.bodyLarge, color = circuitColors.inkSoft)
}

/** Apply, in the words of what it does, over a hairline; what still waits for a yes is said above it. */
@Composable
private fun ApplyBar(plan: ReviewPlan, items: List<ReviewItem>, busy: Boolean, gutter: androidx.compose.ui.unit.Dp, onApply: () -> Unit) {
    val open = plan.ask.count { ReviewPlanner.answer(it) == null }
    Column(Modifier.fillMaxWidth().background(MaterialTheme.colorScheme.background)) {
        HorizontalDivider(thickness = 1.dp, color = MaterialTheme.colorScheme.outlineVariant)
        if (open > 0) Text(
            if (open == 1) "1 unanswered stays as it is" else "$open unanswered stay as they are",
            style = MaterialTheme.typography.bodyMedium, color = circuitColors.inkSoft, textAlign = TextAlign.Center,
            modifier = Modifier.fillMaxWidth().padding(start = gutter, end = gutter, top = 10.dp)
        )
        ApplyButton(items, busy, Modifier.align(Alignment.CenterHorizontally).widthIn(max = 560.dp).fillMaxWidth().padding(horizontal = gutter, vertical = 12.dp), onApply)
    }
}

@Composable
private fun ApplyButton(items: List<ReviewItem>, busy: Boolean, modifier: Modifier = Modifier, onApply: () -> Unit) {
    val c = circuitColors
    val enabled = items.any { it.changes } && !busy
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
        else Text(ReviewWords.applyLabel(items), style = MaterialTheme.typography.labelLarge, color = c.onAccentFilled, textAlign = TextAlign.Center)
    }
}

/** The proposals that wait for a yes, each with its whole reason and both answers. */
@Composable
private fun Asks(plan: ReviewPlan, r: WeeklyReview, c: ReviewController, today: LocalDate) {
    if (plan.ask.isEmpty()) return
    val open = plan.ask.count { ReviewPlanner.answer(it) == null }
    Column {
        SectionHeader("Needs your OK", meta = open.takeIf { it > 0 }?.toString(), metaColor = circuitColors.warm)
        GroupedSection { plan.ask.forEach { i -> item(key = i.ref) { AskRow(i, r, c, today) } } }
    }
}

@Composable
private fun AskRow(item: ReviewItem, r: WeeklyReview, c: ReviewController, today: LocalDate) {
    val cc = circuitColors
    val error = MaterialTheme.colorScheme.error
    val answer = ReviewPlanner.answer(item)
    if (answer != null) {
        val deletes = answer && item.action == "delete"
        MomentRow(
            item.title, supporting = if (!answer) "Stays as it is" else if (deletes) "Will be deleted" else ReviewWords.choiceLabel(item, today),
            icon = if (!answer) Icons.Outlined.Remove else if (deletes) Icons.Outlined.DeleteOutline else Icons.Outlined.Check,
            iconTint = if (deletes) error else if (answer) cc.accent else cc.inkSoft,
            supportingColor = if (deletes) error else cc.inkSoft,
            trailing = { TextAction("Change", cc.accent) { c.reopen(item.ref) } }
        )
        return
    }
    val deletes = item.action == "delete"
    Row(Modifier.fillMaxWidth().padding(start = 16.dp, end = 8.dp, top = 16.dp, bottom = 8.dp)) {
        Box(Modifier.width(28.dp), contentAlignment = Alignment.TopCenter) {
            Icon(
                when { deletes -> Icons.Outlined.DeleteOutline; item.type == "saving" -> Icons.Outlined.Savings; else -> Icons.AutoMirrored.Outlined.HelpOutline },
                contentDescription = null, tint = if (deletes) error else cc.warm, modifier = Modifier.size(24.dp)
            )
        }
        Column(Modifier.weight(1f).padding(start = 14.dp)) {
            Text(
                ReviewWords.question(item), style = MaterialTheme.typography.bodyLarge.copy(fontWeight = FontWeight.Medium, textAlign = TextAlign.Left),
                color = cc.ink, modifier = Modifier.fillMaxWidth().padding(end = 8.dp)
            )
            ItemWords(item, Modifier.padding(top = 4.dp, end = 8.dp), titled = false, soft = true)
            Row(Modifier.fillMaxWidth().padding(top = 8.dp), verticalAlignment = Alignment.CenterVertically) {
                FlowRow(Modifier.weight(1f), horizontalArrangement = Arrangement.spacedBy(8.dp), itemVerticalAlignment = Alignment.CenterVertically) {
                    if (deletes) OutlineAction(ReviewWords.yes(item), error) { c.decide(item.ref, true) }
                    else TonalAction(ReviewWords.yes(item)) { c.decide(item.ref, true) }
                    TextAction(if (deletes) "Keep it" else "Not now", cc.accent) { c.decide(item.ref, false) }
                }
                ChangeMenu(item, r, c, today, without = setOf(item.action, "keep")) { open ->
                    IconButton(onClick = open, modifier = Modifier.size(48.dp)) { Icon(Icons.Filled.MoreHoriz, contentDescription = "Something else", tint = cc.inkSoft, modifier = Modifier.size(20.dp)) }
                }
            }
        }
    }
}

/** A destructive yes: outlined in its colour, so it is never the loudest thing on the page. 40dp tall inside a 48dp touch target. */
@Composable
private fun OutlineAction(text: String, color: Color, onClick: () -> Unit) {
    Box(
        Modifier.heightIn(min = 48.dp).clip(CircleShape).clickable(role = Role.Button, onClick = onClick),
        contentAlignment = Alignment.Center
    ) {
        Box(
            Modifier.heightIn(min = 40.dp).border(1.dp, color.copy(alpha = 0.6f), CircleShape).padding(horizontal = 16.dp, vertical = 10.dp),
            contentAlignment = Alignment.Center
        ) { Text(text, style = MaterialTheme.typography.labelLarge, color = color) }
    }
}

/** The title, Dana's reason in full, and the facts behind it. */
@Composable
private fun ItemWords(item: ReviewItem, modifier: Modifier = Modifier, dim: Boolean = false, titled: Boolean = true, soft: Boolean = false) {
    val cc = circuitColors
    Column(modifier.fillMaxWidth()) {
        if (titled) Text(
            item.title, style = MaterialTheme.typography.bodyLarge.copy(fontWeight = FontWeight.Medium, textDirection = TextDirection.Content, textAlign = TextAlign.Left),
            color = if (dim) cc.inkSoft else cc.ink, modifier = Modifier.fillMaxWidth()
        )
        if (item.reason.isNotBlank()) Text(
            item.reason, style = MaterialTheme.typography.bodyMedium.copy(textDirection = TextDirection.Content, textAlign = TextAlign.Left),
            color = if (titled || dim || soft) cc.inkSoft else cc.ink, modifier = Modifier.fillMaxWidth().padding(top = if (titled) 2.dp else 0.dp)
        )
        val facts = ReviewWords.facts(item)
        if (facts.isNotBlank()) Text(
            facts, style = MaterialTheme.typography.bodyMedium.copy(textAlign = TextAlign.Left),
            color = cc.mute, modifier = Modifier.fillMaxWidth().padding(top = 2.dp)
        )
    }
}

/**
 * What Dana does on Apply: one row per verb ("Give 3 reminders new dates"),
 * or the thing itself when there is one ("Renew the passport · Good moment"),
 * each unfolding into its items. What stays as it is sits under them, apart.
 */
@Composable
private fun Changes(plan: ReviewPlan, r: WeeklyReview, c: ReviewController, today: LocalDate) {
    val stays = plan.kept.size + plan.leftOut.size
    if (plan.groups.isEmpty() && stays == 0) return
    var open by rememberSaveable(r.id) { mutableStateOf(listOf<String>()) }
    val toggle = { k: String -> open = if (k in open) open - k else open + k }
    Column(verticalArrangement = Arrangement.spacedBy(12.dp)) {
        if (plan.groups.isNotEmpty()) Column {
            SectionHeader("Dana will")
            GroupedSection {
                plan.groups.forEach { g ->
                    val one = g.items.singleOrNull()
                    val title = one?.title ?: ReviewWords.groupTitle(g.action, g.type, g.items.size)
                    val names = g.items.joinToString(" · ") { isolate(ReviewWords.shortName(it)) }
                    val line = when {
                        one != null -> listOf(ReviewWords.willDo(one, today), one.reason.takeIf { one.changes }.orEmpty()).filter { it.isNotBlank() }.joinToString(" · ") { isolate(it) }
                        g.on < g.items.size -> "${g.on} of ${g.items.size} · $names"
                        else -> names
                    }
                    item(key = g.key) { FoldRow(title, line, verbIcon(g.action, g.type), g.key in open) { toggle(g.key) } }
                    if (g.key in open) g.items.forEach { i -> item(key = i.ref) { ItemRow(i, r, c, today, titled = one == null) } }
                }
            }
        }
        if (stays > 0) GroupedSection {
            val changed = plan.kept.count { it.changes }
            val names = (plan.kept.map { it.title } + plan.leftOut).joinToString(" · ") { isolate(it) }
            item(key = ReviewPlan.KEPT) {
                FoldRow(if (stays == 1) "1 stays as it is" else "$stays stay as they are", if (changed > 0) "$changed changed · $names" else names, Icons.Outlined.PushPin, ReviewPlan.KEPT in open) { toggle(ReviewPlan.KEPT) }
            }
            if (ReviewPlan.KEPT in open) {
                plan.kept.forEach { i -> item(key = i.ref) { ItemRow(i, r, c, today) } }
                plan.leftOut.forEachIndexed { n, t -> item(key = "left$n") { LeftOut(t) } }
            }
        }
    }
}

@Composable
private fun LeftOut(title: String) {
    MomentRow(title, Modifier.padding(start = 42.dp), supporting = "Looked at, nothing to suggest", dim = true)
}

private fun verbIcon(action: String, type: String): ImageVector = when (action) {
    "reschedule" -> Icons.Outlined.EditCalendar
    "remind_at_moment" -> Icons.Outlined.Schedule
    "reach_out" -> Icons.Outlined.ChatBubbleOutline
    "break_down" -> Icons.Outlined.Checklist
    "complete", "done" -> Icons.Outlined.TaskAlt
    "move_group" -> Icons.AutoMirrored.Outlined.DriveFileMove
    "to_project" -> Icons.Outlined.Folder
    "someday" -> Icons.Outlined.Bedtime
    "accept" -> if (type == "person_proposal") Icons.Outlined.PersonOutline else Icons.Outlined.Add
    "dismiss" -> Icons.Outlined.Close
    "snooze" -> Icons.Outlined.Snooze
    else -> Icons.Outlined.AutoAwesome
}

/** One proposal in full: its tick, its words, and under them what will happen, which opens the other choices. */
@Composable
private fun ItemRow(item: ReviewItem, r: WeeklyReview, c: ReviewController, today: LocalDate, titled: Boolean = true) {
    val cc = circuitColors
    val keep = item.action == "keep"
    Row(
        Modifier
            .fillMaxWidth()
            .clickable(enabled = !keep, role = Role.Checkbox, onClickLabel = if (item.enabled) "Leave it out" else "Include it") { c.toggle(item.ref) }
            .semantics { stateDescription = if (item.changes) "Will change" else "Left as is" }
            .padding(start = 6.dp, end = 16.dp, top = 8.dp, bottom = 6.dp)
    ) {
        Checkbox(
            checked = item.changes, onCheckedChange = { c.toggle(item.ref) }, enabled = !keep,
            colors = CheckboxDefaults.colors(checkedColor = cc.accent, checkmarkColor = MaterialTheme.colorScheme.onPrimary, uncheckedColor = cc.mute)
        )
        Column(Modifier.weight(1f).padding(start = 4.dp, top = 10.dp)) {
            ItemWords(item, dim = !item.changes && !keep, titled = titled)
            ChangeMenu(item, r, c, today) { open -> ChoiceControl(ReviewWords.choiceLabel(item, today), on = item.changes, open) }
        }
    }
}

/**
 * The choices for an item under [trigger]: what the server allows, then, for a
 * dated one, the coming days with how full each is (or any other date), and
 * for a move the lists.
 */
@Composable
private fun ChangeMenu(
    item: ReviewItem, r: WeeklyReview, c: ReviewController, today: LocalDate, without: Set<String> = emptySet(),
    trigger: @Composable (open: () -> Unit) -> Unit
) {
    val cc = circuitColors
    var menu by remember { mutableStateOf(false) }
    var groupMenu by remember { mutableStateOf(false) }
    var dayMenu by remember { mutableStateOf(false) }
    var picking by remember { mutableStateOf(false) }
    val groups = r.groups
    val days = r.nextWeek?.days.orEmpty().filter { d -> runCatching { LocalDate.parse(d.date.take(10)).isAfter(today) }.getOrDefault(false) }
    Box {
        trigger { menu = true }
        Menu(menu, { menu = false }) {
            item.choices.filter { it !in without && (it != "move_group" || groups.any { g -> g != item.group }) }.forEach { a ->
                MenuRow(ReviewWords.menuLabel(a), chosen = a == item.action) {
                    menu = false
                    c.choose(item.ref, a)
                    when {
                        a == "snooze" || (a in ReviewItem.DATED && days.isEmpty()) -> picking = true
                        a in ReviewItem.DATED -> dayMenu = true
                        a == "move_group" && groups.size > 1 -> groupMenu = true
                    }
                }
            }
        }
        Menu(dayMenu, { dayMenu = false }) {
            days.forEach { d ->
                MenuRow(ReviewWords.weekday(d), chosen = d.date.take(10) == item.dueDate?.take(10), detail = ReviewWords.events(d.count)) {
                    dayMenu = false
                    c.setDate(item.ref, LocalDate.parse(d.date.take(10)))
                }
            }
            HorizontalDivider(color = MaterialTheme.colorScheme.outlineVariant)
            MenuRow("Another date…", chosen = false) { dayMenu = false; picking = true }
        }
        Menu(groupMenu, { groupMenu = false }) {
            groups.forEach { g -> MenuRow(g, chosen = g == item.group) { groupMenu = false; c.setGroup(item.ref, g) } }
        }
    }
    if (picking) DatePick(item, today, onPick = { c.setDate(item.ref, it) }, onDone = { picking = false })
}

@Composable
private fun Menu(open: Boolean, onClose: () -> Unit, content: @Composable ColumnScope.() -> Unit) {
    DropdownMenu(expanded = open, onDismissRequest = onClose, shape = RoundedCornerShape(14.dp), containerColor = MaterialTheme.colorScheme.surfaceContainerHigh, content = content)
}

@Composable
private fun MenuRow(text: String, chosen: Boolean, detail: String? = null, onClick: () -> Unit) {
    DropdownMenuItem(
        text = {
            Column {
                Text(text, style = MaterialTheme.typography.bodyLarge.copy(textDirection = TextDirection.Content))
                if (detail != null) Text(detail, style = MaterialTheme.typography.bodyMedium, color = circuitColors.inkSoft)
            }
        },
        trailingIcon = if (chosen) ({ Icon(Icons.Outlined.Check, contentDescription = "Chosen", tint = circuitColors.accent) }) else null,
        onClick = onClick
    )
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
private fun DatePick(item: ReviewItem, today: LocalDate, onPick: (LocalDate) -> Unit, onDone: () -> Unit) {
    val tomorrow = today.plusDays(1)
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

/** Wide: what is asked and the week on the left, everything Dana will do on the right, one button under both. */
@Composable
private fun WideReview(r: WeeklyReview, plan: ReviewPlan, items: List<ReviewItem>, layout: MomentLayout, c: ReviewController, today: LocalDate) {
    // With nothing to decide on the right, the week takes that side.
    val decides = plan.groups.isNotEmpty() || plan.kept.isNotEmpty() || plan.leftOut.isNotEmpty()
    Row(Modifier.fillMaxSize().padding(horizontal = layout.gutter), horizontalArrangement = Arrangement.spacedBy(32.dp)) {
        Column(Modifier.weight(0.5f).fillMaxHeight().verticalScroll(rememberScrollState()).padding(top = 8.dp, bottom = 32.dp), verticalArrangement = Arrangement.spacedBy(28.dp)) {
            WeekHeader(r)
            Asks(plan, r, c, today)
            if (items.isEmpty()) NothingToDecide()
            if (decides) WeekPanel(r)
        }
        Column(Modifier.weight(0.5f).fillMaxHeight().verticalScroll(rememberScrollState()).padding(top = 8.dp, bottom = 32.dp)) {
            if (decides) Changes(plan, r, c, today) else WeekPanel(r)
        }
    }
}

/** No review yet: one sentence and the one filled action. */
@Composable
private fun NoReview(layout: MomentLayout, busy: Boolean, onMake: () -> Unit) {
    MomentColumn(layout) {
        MomentHeader("Your week", "No review yet", Modifier.padding(top = 4.dp))
        Text(
            "Dana goes through what slipped every Saturday evening and proposes what to do with each. You can make this week's now.",
            style = MaterialTheme.typography.bodyLarge, color = circuitColors.inkSoft, modifier = Modifier.padding(top = 12.dp)
        )
        Box(Modifier.padding(top = 28.dp)) {
            if (busy) Row(verticalAlignment = Alignment.CenterVertically) {
                CircularProgressIndicator(Modifier.size(20.dp), strokeWidth = 2.dp)
                Text("Looking at your week…", style = MaterialTheme.typography.bodyLarge, color = circuitColors.inkSoft, modifier = Modifier.padding(start = 12.dp))
            } else FilledAction("Make one now", onClick = onMake)
        }
    }
}

/** Applied: what changed, each with its Undo, what couldn't be changed first; then the week. */
@Composable
private fun Applied(r: WeeklyReview, chosen: List<ReviewItem>, c: ReviewController, layout: MomentLayout, today: LocalDate, onClose: () -> Unit) {
    val undone by c.undone.collectAsState()
    val cc = circuitColors
    val error = MaterialTheme.colorScheme.error
    val outcomes = r.result?.items.orEmpty().sortedBy { it.ok }
    val head: @Composable () -> Unit = {
        MomentHeader(listOfNotNull("Your week", ReviewWords.weekLabel(r.week)).joinToString(" · "), ReviewWords.doneTitle(r))
        Text(
            listOfNotNull(ReviewWords.failedLine(r), "The next review comes on Saturday evening.").joinToString(" "),
            style = MaterialTheme.typography.bodyLarge, color = cc.inkSoft, modifier = Modifier.padding(top = 12.dp)
        )
        Box(Modifier.padding(top = 16.dp)) { TonalAction("Close", onClose) }
    }
    val list: @Composable () -> Unit = {
        if (outcomes.isNotEmpty()) Column {
            SectionHeader("What changed")
            GroupedSection {
                outcomes.forEach { o ->
                    item(key = o.ref) {
                        val was = chosen.firstOrNull { it.ref == o.ref }
                        val back = o.ref in undone
                        val failed = !o.ok && !ReviewWords.alreadyDone(o)
                        MomentRow(
                            was?.title ?: "An item",
                            supporting = if (back) "Undone, as it was before" else ReviewWords.outcomeLine(o, was, today),
                            supportingColor = if (failed) error else cc.inkSoft,
                            icon = if (back) Icons.AutoMirrored.Outlined.Undo else if (o.ok) Icons.Outlined.Check else if (failed) Icons.Outlined.ErrorOutline else Icons.Outlined.Remove,
                            iconTint = if (failed) error else if (o.ok && !back) cc.accent else cc.inkSoft, dim = back,
                            trailing = if (o.ok && !back && o.undoId != null) ({ TextAction("Undo", cc.accent) { c.undoChange(o) } }) else null
                        )
                    }
                }
            }
        }
    }
    if (layout.wide) Row(Modifier.fillMaxSize().padding(horizontal = layout.gutter), horizontalArrangement = Arrangement.spacedBy(32.dp)) {
        Column(Modifier.weight(0.5f).fillMaxHeight().verticalScroll(rememberScrollState()).padding(top = 8.dp, bottom = 32.dp)) {
            head()
            Box(Modifier.padding(top = 28.dp)) { list() }
        }
        Column(Modifier.weight(0.5f).fillMaxHeight().verticalScroll(rememberScrollState()).padding(top = 8.dp, bottom = 32.dp)) { WeekPanel(r) }
    } else MomentColumn(layout) {
        Column(Modifier.padding(top = 4.dp), verticalArrangement = Arrangement.spacedBy(28.dp)) {
            Column { head() }
            list()
            WeekPanel(r)
        }
    }
}

/** Skipped: says so, with a way to make a new one. */
@Composable
private fun Skipped(r: WeeklyReview, layout: MomentLayout, busy: Boolean, onAgain: () -> Unit, onClose: () -> Unit) {
    MomentColumn(layout) {
        MomentHeader(listOfNotNull("Your week", ReviewWords.weekLabel(r.week)).joinToString(" · "), "Skipped this week", Modifier.padding(top = 4.dp))
        Text(
            "Nothing was changed. Dana makes the next review on Saturday evening.",
            style = MaterialTheme.typography.bodyLarge, color = circuitColors.inkSoft, modifier = Modifier.padding(top = 12.dp)
        )
        Row(Modifier.padding(top = 28.dp, bottom = 28.dp), horizontalArrangement = Arrangement.spacedBy(12.dp), verticalAlignment = Alignment.CenterVertically) {
            FilledAction("Close", onClick = onClose)
            if (busy) CircularProgressIndicator(Modifier.size(20.dp), strokeWidth = 2.dp) else TonalAction("Make a new one", onAgain)
        }
        WeekPanel(r)
    }
}
