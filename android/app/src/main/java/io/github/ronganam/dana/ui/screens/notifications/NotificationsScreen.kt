package io.github.ronganam.dana.ui.screens.notifications

import androidx.compose.foundation.Image
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.LazyListScope
import androidx.compose.foundation.lazy.itemsIndexed
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.selection.selectable
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.BasicTextField
import androidx.compose.foundation.text.KeyboardActions
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.outlined.KeyboardArrowRight
import androidx.compose.material.icons.outlined.Apps
import androidx.compose.material.icons.outlined.Autorenew
import androidx.compose.material.icons.outlined.CleaningServices
import androidx.compose.material.icons.outlined.NotificationsOff
import androidx.compose.material.icons.outlined.Tune
import androidx.compose.material3.Button
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.RadioButton
import androidx.compose.material3.RadioButtonDefaults
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.material3.pulltorefresh.PullToRefreshBox
import androidx.compose.material3.pulltorefresh.PullToRefreshDefaults
import androidx.compose.material3.pulltorefresh.rememberPullToRefreshState
import androidx.compose.runtime.*
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.draw.drawBehind
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.ImageBitmap
import androidx.compose.ui.graphics.SolidColor
import androidx.compose.ui.graphics.asImageBitmap
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.text.SpanStyle
import androidx.compose.ui.text.buildAnnotatedString
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.ImeAction
import androidx.compose.ui.text.input.KeyboardCapitalization
import androidx.compose.ui.text.style.TextDirection
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.text.withStyle
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.dp
import io.github.ronganam.dana.data.models.AlertChoice
import io.github.ronganam.dana.data.models.LoopCounts
import io.github.ronganam.dana.data.models.NotificationChoices
import io.github.ronganam.dana.data.models.NotificationsOverview
import io.github.ronganam.dana.data.models.OverviewApp
import io.github.ronganam.dana.data.models.PhoneNotification
import io.github.ronganam.dana.data.models.QuietConversation
import io.github.ronganam.dana.data.models.RuleSuggestion
import io.github.ronganam.dana.data.notifications.AppIcons
import io.github.ronganam.dana.data.notifications.PhoneNotificationActions
import io.github.ronganam.dana.ui.components.ContentTitle
import io.github.ronganam.dana.ui.components.MenuEntry
import io.github.ronganam.dana.ui.components.MetaLabel
import io.github.ronganam.dana.ui.components.OverflowMenu
import io.github.ronganam.dana.ui.components.arrive
import io.github.ronganam.dana.ui.components.circuit.GroupedSection
import io.github.ronganam.dana.ui.components.circuit.PageHeader
import io.github.ronganam.dana.ui.components.circuit.PlaceHeader
import io.github.ronganam.dana.ui.components.circuit.SectionHeader
import io.github.ronganam.dana.ui.components.circuit.groupItemShape
import io.github.ronganam.dana.ui.components.contentEdge
import io.github.ronganam.dana.ui.components.isolate
import io.github.ronganam.dana.ui.components.relativeAge
import io.github.ronganam.dana.ui.theme.circuitColors
import io.github.ronganam.dana.ui.theme.hues
import io.github.ronganam.dana.ui.viewmodels.AppRule
import io.github.ronganam.dana.ui.viewmodels.OverviewMath
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext

private val GUTTER = 16.dp

private val NEEDS_FLAG = Regex("""\s*\[needs [^\]]*\]\s*""", RegexOption.IGNORE_CASE)

/**
 * A summary point without the "[needs <name>]" flag the server's model sometimes
 * copies from its input (server/addons/phone/notifications/summary.py), and whether it had it.
 */
internal fun summaryPoint(raw: String): Pair<String, Boolean> =
    if (NEEDS_FLAG.containsMatchIn(raw)) NEEDS_FLAG.replace(raw, " ").trim() to true else raw to false

/** What the Notifications list and an app's page can do. */
class NotificationsActions(
    val refresh: () -> Unit,
    val openApp: (OverviewApp) -> Unit,
    val clearNoise: () -> Unit,
    val clearApp: (OverviewApp) -> Unit,
    val answer: (RuleSuggestion, Boolean) -> Unit,
    val toggleQuietApps: () -> Unit,
    val setRule: (OverviewApp, AppRule) -> Unit,
    val clearOne: (PhoneNotification) -> Unit,
    val snooze: (PhoneNotification) -> Unit,
    val open: (PhoneNotification) -> Unit,
    val reply: (PhoneNotification, String) -> Unit,
    val press: (PhoneNotification, String) -> Unit,
    val allowAccess: () -> Unit,
    /** The "Your choices" page (what is kept quiet, the alert kinds, Dana's offers). */
    val openChoices: () -> Unit = {},
    /** Open loops (they live in the Inbox: they come from your messages and calls); null without them. */
    val openLoops: (() -> Unit)? = null,
    val letThrough: (QuietConversation) -> Unit = {},
    val setAlertKind: (AlertChoice, String) -> Unit = { _, _ -> },
    /** Stop capturing an app on this phone (it stays listed in Settings → Apps → Never captured). */
    val stopCapturing: (OverviewApp) -> Unit = {}
)

/** What the Inbox list has open on the stage besides an app (unfolded: that row is lifted). */
enum class InboxOpen { NONE, CHOICES, LOOPS }

/** The Inbox header's line, in words: "12 on your phone · 2 need you" (or the noise when nothing needs you). */
internal fun inboxLine(total: Int, needsYou: Int, noise: Int): String = when {
    total == 0 -> "Nothing waiting on your phone"
    needsYou > 0 -> "$total on your phone · $needsYou ${if (needsYou == 1) "needs" else "need"} you"
    noise > 0 -> "$total on your phone · $noise noise"
    else -> "$total on your phone"
}

/** The noise row's words: "12 are noise" and where most of it comes from ("Mostly X, Instagram and Messages"). */
internal fun noiseWords(noise: Int, noisiest: List<String>): Pair<String, String> = when {
    noise <= 0 -> "No noise" to "What's left is worth a look."
    else -> "$noise ${if (noise == 1) "is" else "are"} noise" to when (noisiest.size) {
        0 -> "Dana can clear them for you."
        1 -> "Mostly ${isolate(noisiest[0])}"
        else -> "Mostly " + noisiest.dropLast(1).joinToString(", ") { isolate(it) } + " and " + isolate(noisiest.last())
    }
}

/**
 * The Inbox, the list (docs/design.md: sections of tonal groups): the noise
 * as one plain row with "Clear the noise · N" as its one filled action,
 * **Needs you** (apps with something that needs you), **Dana noticed** (an
 * offer to keep an app quiet), **By app** (the rest, the quiet apps folded at
 * the end), then Open loops and Your choices.
 */
@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun NotificationsListPane(
    overview: NotificationsOverview?,
    selected: String?,
    wide: Boolean,
    loading: Boolean,
    failed: Boolean,
    accessGranted: Boolean,
    quietOpen: Boolean,
    actions: NotificationsActions,
    headerAsk: (@Composable () -> Unit)? = null,
    /** Open loops' counts (a row at the end), null without them. */
    loops: LoopCounts? = null,
    /** What the stage shows besides an app (unfolded: that row is lifted). */
    open: InboxOpen = InboxOpen.NONE
) {
    val pull = rememberPullToRefreshState()
    var pullRefreshing by remember { mutableStateOf(false) }
    LaunchedEffect(loading) { if (!loading) pullRefreshing = false }
    val counts = overview?.counts

    PullToRefreshBox(
        isRefreshing = pullRefreshing, onRefresh = { pullRefreshing = true; actions.refresh() }, state = pull, modifier = Modifier.fillMaxSize(),
        indicator = {
            PullToRefreshDefaults.Indicator(
                state = pull, isRefreshing = pullRefreshing, modifier = Modifier.align(Alignment.TopCenter),
                containerColor = MaterialTheme.colorScheme.surfaceContainerHigh, color = MaterialTheme.colorScheme.primary
            )
        }
    ) {
        LazyColumn(Modifier.fillMaxSize(), contentPadding = PaddingValues(top = 0.dp, bottom = 32.dp)) {
            item(key = "head") {
                // The header buttons (folded: the conversation and Ask Dana) on the 16dp margin, as on every place.
                PlaceHeader(
                    "Inbox",
                    supporting = if (counts != null) inboxLine(counts.total, counts.needsYou, counts.noise) else "Your phone's notifications",
                    trailing = headerAsk
                )
            }
            if (!accessGranted) item(key = "access") {
                Box(Modifier.padding(horizontal = GUTTER).padding(top = 8.dp)) { AccessRow(actions.allowAccess) }
            }
            when {
                overview == null && failed -> item(key = "unreachable") {
                    Calm("Can't reach Dana.", "Your apps show here once the server answers.", Modifier.padding(horizontal = GUTTER).padding(top = 16.dp))
                }
                overview == null -> item(key = "loading") {
                    Text("Looking…", style = MaterialTheme.typography.bodyMedium, color = MaterialTheme.colorScheme.onSurfaceVariant,
                        modifier = Modifier.padding(horizontal = GUTTER, vertical = 16.dp))
                }
                else -> inboxSections(overview, selected, wide, quietOpen, actions, loops, open)
            }
        }
    }
}

private fun LazyListScope.inboxSections(
    o: NotificationsOverview,
    selected: String?,
    wide: Boolean,
    quietOpen: Boolean,
    actions: NotificationsActions,
    loops: LoopCounts?,
    open: InboxOpen
) {
    val needing = o.apps.filter { it.needsYou > 0 && it.rule != "quiet" }
    val others = o.apps.filter { it !in needing }
    val appOpen = { a: OverviewApp -> wide && open == InboxOpen.NONE && selected == a.packageName }
    item(key = "noise") {
        Box(Modifier.padding(horizontal = GUTTER).padding(top = 8.dp)) { NoiseRow(o, actions.clearNoise) }
    }
    if (needing.isNotEmpty()) {
        item(key = "needs_head") {
            SectionHeader(
                "Needs you", Modifier.padding(horizontal = GUTTER).padding(top = 24.dp),
                meta = needing.sumOf { it.needsYou }.toString(), metaColor = circuitColors.warm
            )
        }
        itemsIndexed(needing, key = { _, a -> "n_" + a.packageName }) { i, a ->
            GroupTile(i, needing.size, selected = appOpen(a), modifier = Modifier.arrive("notifications", i)) {
                AppRow(a) { actions.openApp(a) }
            }
        }
    }
    val offers = OverviewMath.offers(o).take(1)
    if (offers.isNotEmpty()) {
        item(key = "noticed_head") { SectionHeader("Dana noticed", Modifier.padding(horizontal = GUTTER).padding(top = 24.dp)) }
        offers.forEach { s -> item(key = "offer_" + s.packageName + s.sender) { Box(Modifier.padding(horizontal = GUTTER)) { NoticedRow(s, actions.answer) } } }
    }
    item(key = "apps_head") {
        SectionHeader("By app", Modifier.padding(horizontal = GUTTER).padding(top = 24.dp), meta = others.size.takeIf { it > 0 }?.toString())
    }
    val quietRows = if (o.quietApps.isEmpty()) 0 else if (quietOpen) o.quietApps.size + 1 else 1
    val total = others.size + quietRows
    if (others.isEmpty()) item(key = "clear") {
        Calm(if (needing.isEmpty()) "All clear." else "Nothing else waiting.", "Apps with something waiting show here.", Modifier.padding(horizontal = GUTTER))
    }
    itemsIndexed(others, key = { _, a -> "a_" + a.packageName }) { i, a ->
        GroupTile(i, total, selected = appOpen(a), modifier = Modifier.arrive("notifications", needing.size + i)) {
            AppRow(a) { actions.openApp(a) }
        }
    }
    if (o.quietApps.isNotEmpty()) {
        item(key = "quiet_fold") {
            GroupTile(others.size, total, selected = false) {
                LinkRow(
                    "Quiet apps", "${o.quietApps.size} kept quiet", Icons.Outlined.NotificationsOff,
                    trailingWord = if (quietOpen) "Hide" else "Show", onClick = actions.toggleQuietApps
                )
            }
        }
        if (quietOpen) itemsIndexed(o.quietApps, key = { _, a -> "qa_" + a.packageName }) { i, a ->
            GroupTile(others.size + 1 + i, total, selected = appOpen(a)) {
                AppRow(a) { actions.openApp(a) }
            }
        }
    }
    // Open loops live here, once (not also in More): they come from your messages and calls.
    val showLoops = loops != null && actions.openLoops != null
    val links = if (showLoops) 2 else 1
    item(key = "links_gap") { Spacer(Modifier.height(24.dp)) }
    if (loops != null && actions.openLoops != null) item(key = "link_loops") {
        GroupTile(0, links, selected = wide && open == InboxOpen.LOOPS) {
            LinkRow(
                "Open loops",
                "${loops.waitingOnMe} waiting on you · ${loops.waitingOnThem} on others",
                Icons.Outlined.Autorenew,
                warm = loops.waitingOnMe > 0,
                onClick = actions.openLoops
            )
        }
    }
    item(key = "link_choices") {
        GroupTile(links - 1, links, selected = wide && open == InboxOpen.CHOICES) {
            val n = OverviewMath.choiceCount(o)
            LinkRow(
                "Your choices",
                if (n > 0) "$n kept quiet, alerts and offers" else "What you kept quiet and Dana's offers",
                Icons.Outlined.Tune,
                onClick = actions.openChoices
            )
        }
    }
}

/**
 * One joined row of a tonal group inside a lazy list (the group's corners on
 * its outside, 2dp between rows), on the 16dp margin; [selected] (unfolded,
 * what is on the stage) lifts it with the accent bar at its start.
 */
@Composable
private fun GroupTile(index: Int, count: Int, selected: Boolean, modifier: Modifier = Modifier, content: @Composable () -> Unit) {
    val accent = MaterialTheme.colorScheme.primary
    Box(
        modifier
            .padding(horizontal = GUTTER)
            .padding(bottom = if (index < count - 1) 2.dp else 0.dp)
            .fillMaxWidth()
            .clip(groupItemShape(index, count))
            .background(if (selected) MaterialTheme.colorScheme.background else MaterialTheme.colorScheme.surfaceContainerLow)
            .then(
                if (selected) Modifier.drawBehind {
                    drawLine(accent, Offset(1.5.dp.toPx(), 0f), Offset(1.5.dp.toPx(), size.height), 3.dp.toPx())
                } else Modifier
            )
    ) { content() }
}

/** A 32dp leading glyph of a row (an icon on the group, no circle). */
@Composable
private fun Lead(icon: ImageVector, tint: Color = circuitColors.inkSoft) {
    Box(Modifier.size(32.dp), contentAlignment = Alignment.Center) { Icon(icon, contentDescription = null, tint = tint, modifier = Modifier.size(24.dp)) }
}

/**
 * Notification access is off: one warm row with the one thing to do. Allow
 * sits beside the words where there is room, else under them (the narrow
 * list pane unfolded), so the title never shortens.
 */
@Composable
private fun AccessRow(onAllow: () -> Unit) {
    val c = circuitColors
    GroupedSection {
        item(color = c.warmSurface) {
            androidx.compose.foundation.layout.BoxWithConstraints(Modifier.fillMaxWidth()) {
                val beside = maxWidth >= 440.dp
                Column(Modifier.fillMaxWidth().padding(start = 16.dp, end = 12.dp, top = 12.dp, bottom = 12.dp)) {
                    Row(Modifier.fillMaxWidth().heightIn(min = 48.dp), verticalAlignment = Alignment.CenterVertically) {
                        Lead(Icons.Outlined.NotificationsOff, c.warm)
                        Spacer(Modifier.width(12.dp))
                        ContentTitle(
                            "Notification access is off", Modifier.weight(1f),
                            supporting = "Nothing new reaches Dana until you allow it.", titleColor = c.ink, supportingColor = c.inkSoft, supportingLines = 3
                        )
                        if (beside) {
                            Spacer(Modifier.width(8.dp))
                            FilledButton("Allow", onClick = onAllow)
                        }
                    }
                    if (!beside) Row(Modifier.fillMaxWidth().padding(top = 8.dp), horizontalArrangement = Arrangement.End) {
                        FilledButton("Allow", onClick = onAllow)
                    }
                }
            }
        }
    }
}

/** The noise as one plain row: how much and from where, and "Clear the noise · N" as the one filled action. */
@Composable
private fun NoiseRow(o: NotificationsOverview, onClear: () -> Unit) {
    val c = circuitColors
    val noise = o.counts.noise
    val noisiest = (o.apps + o.quietApps).filter { it.noise > 0 }.sortedByDescending { it.noise }.take(3).map { it.app }
    val (title, line) = noiseWords(noise, noisiest)
    GroupedSection {
        item {
            Column(Modifier.fillMaxWidth().padding(start = 16.dp, end = 12.dp, top = 12.dp, bottom = 12.dp)) {
                Row(verticalAlignment = Alignment.CenterVertically) {
                    Lead(Icons.Outlined.CleaningServices)
                    Spacer(Modifier.width(12.dp))
                    ContentTitle(title, Modifier.weight(1f), supporting = line, titleColor = c.ink, supportingColor = c.inkSoft, supportingLines = 2)
                }
                if (noise > 0) Row(Modifier.fillMaxWidth().padding(top = 8.dp), horizontalArrangement = Arrangement.End) {
                    FilledButton("Clear the noise · $noise", onClick = onClear)
                }
            }
        }
    }
}

/** The Inbox's filled button (one per region). */
@Composable
private fun FilledButton(text: String, modifier: Modifier = Modifier, enabled: Boolean = true, onClick: () -> Unit) {
    val c = circuitColors
    Button(
        onClick = onClick,
        enabled = enabled,
        colors = ButtonDefaults.buttonColors(containerColor = c.accentFilled, contentColor = c.onAccentFilled),
        modifier = modifier.heightIn(min = 48.dp)
    ) { Text(text, style = MaterialTheme.typography.labelLarge, maxLines = 1) }
}

/** A row that opens another page or folds a list: its icon, name, one line, then a chevron (or a word: Show / Hide). */
@Composable
private fun LinkRow(title: String, line: String, icon: ImageVector, warm: Boolean = false, trailingWord: String? = null, onClick: () -> Unit) {
    val c = circuitColors
    Row(
        Modifier.fillMaxWidth().clickable(onClick = onClick).heightIn(min = 64.dp).padding(start = 16.dp, end = 12.dp, top = 8.dp, bottom = 8.dp),
        verticalAlignment = Alignment.CenterVertically
    ) {
        Lead(icon, if (warm) c.warm else c.inkSoft)
        Spacer(Modifier.width(12.dp))
        Column(Modifier.weight(1f)) {
            Text(title, style = MaterialTheme.typography.titleMedium, color = c.ink)
            Text(line, style = MaterialTheme.typography.bodyMedium, color = if (warm) c.warm else c.inkSoft)
        }
        if (trailingWord != null) Text(trailingWord, style = MaterialTheme.typography.labelLarge, color = c.accent, modifier = Modifier.padding(start = 8.dp))
        else Icon(Icons.AutoMirrored.Outlined.KeyboardArrowRight, contentDescription = null, tint = c.mute, modifier = Modifier.size(24.dp))
    }
}

/** "Dana noticed": the server saw a pattern and offers a rule; Keep it quiet / No, thanks as text (the choice stays in Your choices). */
@Composable
private fun NoticedRow(s: RuleSuggestion, onAnswer: (RuleSuggestion, Boolean) -> Unit) {
    val c = circuitColors
    GroupedSection {
        item {
            Column(Modifier.fillMaxWidth().padding(start = 16.dp, end = 12.dp, top = 12.dp, bottom = 4.dp)) {
                Row(verticalAlignment = Alignment.Top) {
                    AppIcon(s.packageName)
                    Spacer(Modifier.width(12.dp))
                    ContentTitle(
                        if (s.sender.isNotEmpty()) "${isolate(s.sender)} · ${s.app}" else s.app,
                        Modifier.weight(1f),
                        supporting = s.reason, titleColor = c.ink, supportingColor = c.inkSoft, supportingLines = 3
                    )
                }
                Row(Modifier.fillMaxWidth().padding(top = 4.dp), horizontalArrangement = Arrangement.End, verticalAlignment = Alignment.CenterVertically) {
                    TextButton(onClick = { onAnswer(s, false) }, modifier = Modifier.heightIn(min = 48.dp)) { Text("No, thanks", color = c.inkSoft) }
                    TextButton(onClick = { onAnswer(s, true) }, modifier = Modifier.heightIn(min = 48.dp)) { Text("Keep it quiet", color = c.accent) }
                }
            }
        }
    }
}

@Composable
private fun Calm(title: String, line: String, modifier: Modifier = Modifier) {
    Column(modifier.padding(top = 4.dp, bottom = 10.dp)) {
        Text(title, style = MaterialTheme.typography.titleMedium, color = circuitColors.ink)
        Text(line, style = MaterialTheme.typography.bodyMedium, color = MaterialTheme.colorScheme.onSurfaceVariant, modifier = Modifier.padding(top = 2.dp))
    }
}

/**
 * The app's real launcher icon (synced from the phone's notifications and
 * cached by [AppIcons]), else a neutral app glyph on a tonal square: never
 * letters, which would read like a person's initials.
 */
@Composable
fun AppIcon(pkg: String, size: Dp = 32.dp) {
    val ctx = LocalContext.current.applicationContext
    val icon by produceState<ImageBitmap?>(AppIcons.cached(pkg)?.asImageBitmap(), pkg) {
        if (value == null) value = withContext(Dispatchers.IO) { AppIcons.load(ctx, pkg) }?.asImageBitmap()
    }
    val bmp = icon
    Box(
        Modifier.size(size).clip(RoundedCornerShape(8.dp)).background(if (bmp == null) MaterialTheme.colorScheme.surfaceContainerHighest else Color.Transparent),
        contentAlignment = Alignment.Center
    ) {
        if (bmp != null) Image(bmp, contentDescription = null, modifier = Modifier.fillMaxSize())
        else Icon(Icons.Outlined.Apps, contentDescription = null, tint = circuitColors.inkSoft, modifier = Modifier.size(size * 0.6f))
    }
}

/**
 * What an app's row says under its name, in words: "3 waiting · 1 needs you
 * · Always tells you" (sentence case; only "needs you" warm).
 */
internal fun appWaitingWords(a: OverviewApp): List<Pair<String, Boolean>> = buildList {
    add("${a.count} waiting" to false)
    if (a.needsYou > 0) add("${a.needsYou} needs you" to true)
    when (a.rule) {
        "alert" -> add("Always tells you" to false)
        "quiet" -> add("Kept quiet" to false)
    }
}

/** A short time for a row's end: "14:02" today, "Tue" this week, "3 Dec" before (null when unknown). */
internal fun rowTime(at: java.time.LocalDateTime?, now: java.time.LocalDateTime = java.time.LocalDateTime.now()): String? {
    val t = at ?: return null
    val days = java.time.temporal.ChronoUnit.DAYS.between(t.toLocalDate(), now.toLocalDate())
    val en = java.util.Locale.ENGLISH
    return when {
        days <= 0L -> java.time.format.DateTimeFormatter.ofPattern("HH:mm", en).format(t)
        days in 1..6 -> java.time.format.DateTimeFormatter.ofPattern("EEE", en).format(t)
        else -> java.time.format.DateTimeFormatter.ofPattern("d MMM", en).format(t)
    }
}

/** One app: its icon | name, what waits in words, the summary's first point | the newest one's time. */
@Composable
private fun AppRow(a: OverviewApp, onOpen: () -> Unit) {
    val c = circuitColors
    Row(
        Modifier.fillMaxWidth().clickable(onClick = onOpen).heightIn(min = 64.dp).padding(start = 16.dp, end = 16.dp, top = 12.dp, bottom = 12.dp),
        verticalAlignment = Alignment.Top
    ) {
        AppIcon(a.packageName)
        Spacer(Modifier.width(12.dp))
        Column(Modifier.weight(1f)) {
            Row(verticalAlignment = Alignment.CenterVertically) {
                Text(a.app, style = MaterialTheme.typography.titleMedium.copy(textDirection = TextDirection.Content), color = c.ink, maxLines = 1,
                    overflow = TextOverflow.Ellipsis, modifier = Modifier.weight(1f, fill = false))
                Spacer(Modifier.weight(1f))
                rowTime(io.github.ronganam.dana.ui.components.parseLocalDateTime(a.latestAt))?.let {
                    Text(it, style = MaterialTheme.typography.bodyMedium, color = c.inkSoft, maxLines = 1, modifier = Modifier.padding(start = 12.dp))
                }
            }
            Text(
                buildAnnotatedString {
                    appWaitingWords(a).forEachIndexed { i, (w, warm) ->
                        if (i > 0) append(" · ")
                        if (warm) withStyle(SpanStyle(color = c.warm, fontWeight = FontWeight.Medium)) { append(w) } else append(w)
                    }
                },
                style = MaterialTheme.typography.bodyMedium,
                color = c.inkSoft,
                maxLines = 1,
                overflow = TextOverflow.Ellipsis
            )
            a.summary.firstOrNull()?.let { raw ->
                val (p, flagged) = summaryPoint(raw)
                Text(
                    p,
                    style = MaterialTheme.typography.bodyMedium.copy(textDirection = TextDirection.Content, textAlign = contentEdge(p)),
                    color = if (flagged) c.ink else c.inkSoft,
                    maxLines = 2,
                    overflow = TextOverflow.Ellipsis,
                    modifier = Modifier.fillMaxWidth().padding(top = 4.dp)
                )
            }
        }
    }
}

/**
 * One app (the stage): what waits first (each item with one filled primary
 * and text secondaries, like Now's opened row), its summary, how Dana treats
 * it as one single-choice list in the same three words as Settings → Apps,
 * and Stop capturing as a separate destructive text action. Clear all is the
 * header's text action.
 */
@Composable
fun AppDetail(app: OverviewApp, items: List<PhoneNotification>?, onBack: (() -> Unit)?, actions: NotificationsActions) {
    val c = circuitColors
    var confirmStop by remember(app.packageName) { mutableStateOf(false) }
    Column(Modifier.fillMaxSize(), horizontalAlignment = Alignment.CenterHorizontally) {
        PageHeader(
            app.app,
            onBack = onBack,
            supporting = appWaitingWords(app).joinToString(" · ") { it.first },
            modifier = Modifier.widthIn(max = 760.dp)
        ) {
            if (app.count > 0) TextButton(onClick = { actions.clearApp(app) }, modifier = Modifier.heightIn(min = 48.dp)) { Text("Clear all", color = c.accent) }
        }
        Column(
            Modifier.weight(1f).widthIn(max = 720.dp).fillMaxWidth().verticalScroll(rememberScrollState())
                .padding(horizontal = GUTTER).padding(bottom = 24.dp)
        ) {
            if (app.summary.isNotEmpty() && app.summarySource == "ai") Column(Modifier.padding(top = 4.dp, bottom = 8.dp)) {
                app.summary.forEach { raw ->
                    val p = summaryPoint(raw).first
                    Text(
                        p,
                        style = MaterialTheme.typography.bodyLarge.copy(textDirection = TextDirection.Content, textAlign = contentEdge(p)),
                        color = c.ink,
                        modifier = Modifier.fillMaxWidth().padding(vertical = 2.dp)
                    )
                }
            }

            SectionHeader("Waiting", Modifier.padding(top = 16.dp), meta = if (app.count > 0) app.count.toString() else null)
            when {
                items == null && app.count > 0 -> Text("Loading…", style = MaterialTheme.typography.bodyMedium,
                    color = c.inkSoft, modifier = Modifier.padding(vertical = 12.dp))
                items.isNullOrEmpty() -> Text("Nothing waiting from this app.", style = MaterialTheme.typography.bodyMedium,
                    color = c.inkSoft, modifier = Modifier.padding(vertical = 12.dp))
                else -> GroupedSection {
                    items.forEach { n ->
                        val needs = n.bucket == "needs_you" && app.rule != "quiet"
                        item(key = n.id, color = if (needs) c.warmSurface else null) { WaitingItem(n, app.rule == "quiet", actions) }
                    }
                }
            }

            SectionHeader("How Dana treats it", Modifier.padding(top = 28.dp))
            val rule = AppRule.of(app.rule)
            GroupedSection {
                AppRule.values().forEach { r ->
                    item(key = r.word) { RuleChoice(r, selected = r == rule) { actions.setRule(app, r) } }
                }
            }
            Row(Modifier.fillMaxWidth().padding(top = 12.dp), verticalAlignment = Alignment.CenterVertically) {
                Text(
                    "Dana stops reading this app's notifications. You can capture it again in Settings.",
                    style = MaterialTheme.typography.bodyMedium, color = c.inkSoft, modifier = Modifier.weight(1f).padding(start = 4.dp)
                )
                TextButton(onClick = { confirmStop = true }, modifier = Modifier.heightIn(min = 48.dp)) {
                    Text("Stop capturing", color = MaterialTheme.colorScheme.error)
                }
            }
        }
    }
    if (confirmStop) androidx.compose.material3.AlertDialog(
        onDismissRequest = { confirmStop = false },
        title = { Text("Stop capturing ${isolate(app.app)}?") },
        text = { Text("Dana stops reading its notifications on this phone and forgets the ones it has. It stays listed under Settings → Apps → Never captured.") },
        confirmButton = {
            Button(
                onClick = { confirmStop = false; actions.stopCapturing(app) },
                colors = ButtonDefaults.buttonColors(containerColor = MaterialTheme.colorScheme.error, contentColor = MaterialTheme.colorScheme.onError)
            ) { Text("Stop capturing") }
        },
        dismissButton = { TextButton(onClick = { confirmStop = false }) { Text("Keep capturing") } }
    )
}

/** One choice of a single-choice list: the radio, its name and its sentence; the whole row is the target. */
@Composable
internal fun RuleChoice(rule: AppRule, selected: Boolean, onPick: () -> Unit) {
    val c = circuitColors
    Row(
        Modifier.fillMaxWidth()
            .selectable(selected = selected, role = Role.RadioButton, onClick = onPick)
            .heightIn(min = 56.dp)
            .padding(start = 8.dp, end = 16.dp, top = 8.dp, bottom = 8.dp),
        verticalAlignment = Alignment.CenterVertically
    ) {
        RadioButton(selected = selected, onClick = null, colors = RadioButtonDefaults.colors(selectedColor = c.accent), modifier = Modifier.size(48.dp))
        Column(Modifier.weight(1f)) {
            Text(rule.label, style = MaterialTheme.typography.titleMedium, color = c.ink)
            Text(rule.sentence, style = MaterialTheme.typography.bodyMedium, color = c.inkSoft)
        }
    }
}

/** "14m ago · Needs you": when it came and how Dana filed it, in sentence case (only "Needs you" warm). */
internal fun waitingWords(age: String, bucket: String?, quietApp: Boolean): List<Pair<String, Boolean>> = buildList {
    if (age.isNotBlank()) add(age.replaceFirstChar { it.uppercase() } to false)
    if (bucket == "needs_you" && !quietApp) add("Needs you" to true)
    if (bucket == "dismiss" || quietApp) add("Noise" to false)
}

/** An item's buttons: the one filled primary (Reply when it can be answered from here, else Open), then text secondaries; the app's own buttons in ⋯. */
internal data class ItemButtons(val primary: String, val secondaries: List<String>, val overflow: List<String>)

internal fun itemButtons(canReply: Boolean, appButtons: List<String>): ItemButtons =
    if (canReply) ItemButtons("Reply", listOf("Open", "In 1 h", "Clear"), appButtons)
    else ItemButtons("Open", listOf("In 1 h", "Clear"), appButtons)

@OptIn(ExperimentalLayoutApi::class)
@Composable
private fun WaitingItem(n: PhoneNotification, quietApp: Boolean, actions: NotificationsActions) {
    val c = circuitColors
    val replyButton = remember(n.key) { PhoneNotificationActions.replyButton(n.key) }
    val quick = remember(n.key, replyButton) { if (replyButton == null) emptyList() else PhoneNotificationActions.quickReplies(n.key) }
    val appButtons = remember(n.key) { PhoneNotificationActions.buttons(n.key) }
    var replying by rememberSaveable(n.id) { mutableStateOf(false) }
    var text by rememberSaveable(n.id) { mutableStateOf("") }
    val who = n.sender ?: n.title ?: n.appName
    val body = listOfNotNull(n.title?.takeIf { it != who && n.sender != null }, n.text).joinToString(" · ")
    val edge = contentEdge(who)
    val buttons = itemButtons(replyButton != null, appButtons)
    val run: (String) -> Unit = { label ->
        when (label) {
            "Reply" -> replying = !replying
            "Open" -> actions.open(n)
            "In 1 h" -> actions.snooze(n)
            "Clear" -> actions.clearOne(n)
            else -> actions.press(n, label)
        }
    }
    Column(Modifier.fillMaxWidth().padding(start = 16.dp, end = 12.dp, top = 12.dp, bottom = 8.dp)) {
        // Who, then when and how it is filed on the same edge, then the words in their own direction.
        Text(
            who,
            style = MaterialTheme.typography.titleMedium.copy(textDirection = TextDirection.Content, textAlign = edge),
            color = c.ink,
            modifier = Modifier.fillMaxWidth()
        )
        Text(
            buildAnnotatedString {
                waitingWords(relativeAge(n.postedAt), n.bucket, quietApp).forEachIndexed { i, (w, warm) ->
                    if (i > 0) append(" · ")
                    if (warm) withStyle(SpanStyle(color = c.warm, fontWeight = FontWeight.Medium)) { append(w) } else append(w)
                }
            },
            style = MaterialTheme.typography.bodyMedium.copy(textAlign = edge),
            color = c.inkSoft,
            modifier = Modifier.fillMaxWidth()
        )
        if (body.isNotBlank()) Text(
            body,
            style = MaterialTheme.typography.bodyLarge.copy(textDirection = TextDirection.Content, textAlign = contentEdge(body)),
            color = c.ink,
            maxLines = 6,
            overflow = TextOverflow.Ellipsis,
            modifier = Modifier.fillMaxWidth().padding(top = 4.dp)
        )
        n.transcript?.let { Transcript(it, Modifier.padding(top = 8.dp)) }
        // One filled primary, then text secondaries; the app's own buttons in ⋯.
        FlowRow(Modifier.fillMaxWidth().padding(top = 8.dp), itemVerticalAlignment = Alignment.CenterVertically) {
            FilledButton(buttons.primary, Modifier.padding(end = 4.dp)) { run(buttons.primary) }
            buttons.secondaries.forEach { t -> ItemAction(t) { run(t) } }
            if (buttons.overflow.isNotEmpty()) OverflowMenu(buttons.overflow.map { t -> MenuEntry(t) { run(t) } }, label = "More actions")
        }
        if (replying && replyButton != null) {
            if (quick.isNotEmpty()) FlowRow(Modifier.padding(top = 4.dp).offset(x = (-8).dp)) {
                quick.forEach { q -> ItemAction(q) { text = q } }
            }
            val shape = RoundedCornerShape(16.dp)
            val send = {
                if (text.isNotBlank()) {
                    actions.reply(n, text.trim())
                    text = ""
                    replying = false
                }
            }
            Row(Modifier.fillMaxWidth().padding(top = 8.dp), verticalAlignment = Alignment.Bottom) {
                BasicTextField(
                    value = text,
                    onValueChange = { text = it },
                    textStyle = MaterialTheme.typography.bodyLarge.copy(color = c.ink, textDirection = TextDirection.Content),
                    cursorBrush = SolidColor(c.accent),
                    maxLines = 4,
                    keyboardOptions = KeyboardOptions(capitalization = KeyboardCapitalization.Sentences, imeAction = ImeAction.Send),
                    keyboardActions = KeyboardActions(onSend = { send() }),
                    modifier = Modifier.weight(1f),
                    decorationBox = { inner ->
                        Box(
                            Modifier.fillMaxWidth().heightIn(min = 48.dp).clip(shape).background(MaterialTheme.colorScheme.surfaceContainerHighest)
                                .padding(horizontal = 14.dp, vertical = 12.dp)
                        ) {
                            if (text.isEmpty()) Text("Reply to ${isolate(who)}…", style = MaterialTheme.typography.bodyLarge, color = c.mute)
                            // The field fills its box, so typed Hebrew starts at the right.
                            Box(Modifier.fillMaxWidth(), propagateMinConstraints = true) { inner() }
                        }
                    }
                )
                Spacer(Modifier.width(8.dp))
                TextButton(onClick = { send() }, enabled = text.isNotBlank(), modifier = Modifier.heightIn(min = 48.dp)) {
                    Text("Send", color = if (text.isNotBlank()) c.accent else c.mute)
                }
            }
        }
    }
}

@Composable
private fun ItemAction(text: String, onClick: () -> Unit) {
    TextButton(onClick = onClick, modifier = Modifier.heightIn(min = 48.dp)) {
        Text(text, style = MaterialTheme.typography.labelLarge.copy(textDirection = TextDirection.Content), color = circuitColors.accent, maxLines = 1)
    }
}

/** A WhatsApp voice note's words under its row: a teal start rule, "Voice note", the transcript. */
@Composable
internal fun Transcript(text: String, modifier: Modifier = Modifier) {
    val teal = hues.teal
    Column(
        modifier.fillMaxWidth().drawBehind {
            drawLine(teal, Offset(1.dp.toPx(), 0f), Offset(1.dp.toPx(), size.height), 2.dp.toPx())
        }.padding(start = 12.dp)
    ) {
        MetaLabel("Voice note", color = hues.text(teal))
        Text(text, style = MaterialTheme.typography.bodyMedium.copy(textDirection = TextDirection.Content, textAlign = contentEdge(text)), maxLines = 12, overflow = TextOverflow.Ellipsis,
            modifier = Modifier.fillMaxWidth().padding(top = 2.dp))
    }
}

/**
 * Your choices (`GET /api/notifications/choices`): Dana's offers to keep an
 * app or a conversation quiet (Keep quiet; "Don't suggest this" in ⋯), the
 * kinds of alert Dana stopped (Alert again) or that alert again (⋯ Stop
 * alerting), and everything kept quiet (Let through). Each change has Undo;
 * nothing is hidden for good.
 */
@Composable
fun ChoicesPage(choices: NotificationChoices?, onBack: (() -> Unit)?, actions: NotificationsActions) {
    Column(Modifier.fillMaxSize()) {
        PageHeader("Your choices", onBack = onBack, modifier = Modifier.widthIn(max = 760.dp))
        Column(
            Modifier.weight(1f).fillMaxWidth().verticalScroll(rememberScrollState())
                .padding(horizontal = GUTTER).padding(bottom = 24.dp).widthIn(max = 720.dp)
        ) {
            Text("What Dana keeps quiet for you, the alerts it stopped, and what it offers to quiet. Everything here can be changed back.",
                style = MaterialTheme.typography.bodyMedium, color = MaterialTheme.colorScheme.onSurfaceVariant)
            if (choices == null) Text("Loading…", style = MaterialTheme.typography.bodyMedium, color = MaterialTheme.colorScheme.onSurfaceVariant,
                modifier = Modifier.padding(vertical = 16.dp))
            else ChoicesBody(choices, actions)
        }
    }
}

@Composable
private fun ChoicesBody(choices: NotificationChoices, actions: NotificationsActions) {
    Column {
        SectionHeader("Dana offers", Modifier.padding(top = 24.dp), meta = choices.offers.size.toString())
        if (choices.offers.isEmpty()) ChoiceEmpty("No offers right now. Dana offers to quiet an app or a busy conversation you never open.")
        else GroupedSection {
            choices.offers.forEach { o ->
                item {
                    ChoiceRow(
                        title = if (o.sender.isNotEmpty()) "${isolate(o.sender)} · ${o.app}" else o.app,
                        line = o.reason,
                        primary = "Keep quiet" to { actions.answer(o, true) },
                        more = listOf(io.github.ronganam.dana.ui.components.MenuEntry("Don't suggest this") { actions.answer(o, false) })
                    )
                }
            }
        }
        SectionHeader("Alerts", Modifier.padding(top = 24.dp), meta = choices.alerts.size.toString())
        if (choices.alerts.isEmpty()) ChoiceEmpty("Dana stops alerting for a kind of notification you keep ignoring, and says so here.")
        else GroupedSection {
            choices.alerts.forEach { a ->
                val stopped = a.state == "stopped"
                item {
                    ChoiceRow(
                        title = a.app,
                        line = a.message,
                        primary = if (stopped) "Alert again" to { actions.setAlertKind(a, "alerting") } else null,
                        more = if (stopped) emptyList() else listOf(io.github.ronganam.dana.ui.components.MenuEntry("Stop alerting for these") { actions.setAlertKind(a, "stopped") })
                    )
                }
            }
        }
        SectionHeader("Kept quiet", Modifier.padding(top = 24.dp), meta = choices.quiet.size.toString())
        if (choices.quiet.isEmpty()) ChoiceEmpty("Nothing is kept quiet. An app or a conversation you quiet never needs you and never interrupts.")
        else GroupedSection {
            choices.quiet.forEach { q ->
                item {
                    ChoiceRow(
                        title = if (q.sender.isNotEmpty()) "${isolate(q.sender)} · ${q.app}" else q.app,
                        line = (if (q.sender.isNotEmpty()) "This conversation" else "The whole app") + (q.since?.let { " · since ${relativeAge(it).ifBlank { it.take(10) }}" } ?: ""),
                        primary = "Let through" to { actions.letThrough(q) },
                        more = emptyList()
                    )
                }
            }
        }
    }
}

@Composable
private fun ChoiceEmpty(text: String) {
    Text(text, style = MaterialTheme.typography.bodyMedium, color = MaterialTheme.colorScheme.onSurfaceVariant, modifier = Modifier.padding(vertical = 4.dp))
}

@Composable
private fun ChoiceRow(title: String, line: String, primary: Pair<String, () -> Unit>?, more: List<io.github.ronganam.dana.ui.components.MenuEntry>) {
    val c = circuitColors
    Row(Modifier.fillMaxWidth().heightIn(min = 56.dp).padding(start = 16.dp, end = 4.dp, top = 8.dp, bottom = 8.dp), verticalAlignment = Alignment.CenterVertically) {
        ContentTitle(
            title,
            Modifier.weight(1f),
            supporting = line,
            titleColor = c.ink,
            supportingColor = c.inkSoft,
            titleLines = 2,
            supportingLines = 3
        )
        if (primary != null) TextButton(onClick = primary.second, modifier = Modifier.padding(start = 4.dp).heightIn(min = 48.dp)) {
            Text(primary.first, color = c.accent, maxLines = 1)
        }
        if (more.isNotEmpty()) io.github.ronganam.dana.ui.components.OverflowMenu(more)
    }
}

/** The stage with no app picked (unfolded): calm. */
@Composable
fun NoAppPicked(allClear: Boolean) {
    Column(Modifier.padding(horizontal = 26.dp, vertical = 28.dp)) {
        Text(
            if (allClear) "All clear." else "Pick an app on the left.",
            style = MaterialTheme.typography.titleLarge
        )
        Text(
            if (allClear) "Nothing is waiting on your phone." else "Its notifications and how it behaves open here.",
            style = MaterialTheme.typography.bodyMedium,
            color = MaterialTheme.colorScheme.onSurfaceVariant
        )
    }
}
