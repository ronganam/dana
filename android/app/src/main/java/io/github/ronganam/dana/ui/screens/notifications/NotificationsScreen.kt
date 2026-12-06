package io.github.ronganam.dana.ui.screens.notifications

import io.github.ronganam.dana.ui.components.circuit.GroupedSection
import io.github.ronganam.dana.ui.components.circuit.GroupRow
import io.github.ronganam.dana.ui.components.circuit.SectionHeader
import io.github.ronganam.dana.ui.components.circuit.PageHeader
import io.github.ronganam.dana.ui.components.circuit.groupItemShape
import io.github.ronganam.dana.ui.components.ContentTitle
import io.github.ronganam.dana.ui.components.contentEdge
import io.github.ronganam.dana.ui.components.isolate
import io.github.ronganam.dana.ui.theme.circuitColors
import androidx.compose.material3.Button
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.TextButton
import androidx.compose.material3.FilledTonalButton
import androidx.compose.material3.RadioButton
import androidx.compose.material3.RadioButtonDefaults
import androidx.compose.material3.Icon
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.outlined.KeyboardArrowRight
import androidx.compose.foundation.selection.selectable
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.text.withStyle
import io.github.ronganam.dana.ui.components.circuit.PlaceHeader
import androidx.compose.foundation.lazy.itemsIndexed
import io.github.ronganam.dana.ui.components.RollingText
import io.github.ronganam.dana.ui.components.arrive
import io.github.ronganam.dana.ui.components.flashOnChange
import io.github.ronganam.dana.ui.theme.hues
import androidx.compose.foundation.Image
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.BasicTextField
import androidx.compose.foundation.text.KeyboardActions
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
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
import androidx.compose.ui.graphics.ImageBitmap
import androidx.compose.ui.graphics.SolidColor
import androidx.compose.ui.graphics.asImageBitmap
import androidx.compose.ui.input.nestedscroll.nestedScroll
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.SpanStyle
import androidx.compose.ui.text.buildAnnotatedString
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.ImeAction
import androidx.compose.ui.text.input.KeyboardCapitalization
import androidx.compose.ui.text.style.TextDirection
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import io.github.ronganam.dana.data.models.AlertChoice
import io.github.ronganam.dana.data.models.LoopCounts
import io.github.ronganam.dana.data.models.NotificationChoices
import io.github.ronganam.dana.data.models.NotificationsOverview
import io.github.ronganam.dana.data.models.QuietConversation
import io.github.ronganam.dana.data.models.OverviewApp
import io.github.ronganam.dana.data.models.PhoneNotification
import io.github.ronganam.dana.data.models.RuleSuggestion
import io.github.ronganam.dana.data.notifications.AppIcons
import io.github.ronganam.dana.data.notifications.PhoneNotificationActions
import io.github.ronganam.dana.ui.components.InkButton
import io.github.ronganam.dana.ui.components.InkChoice
import io.github.ronganam.dana.ui.components.InkEmphasis
import io.github.ronganam.dana.ui.components.MetaLabel
import io.github.ronganam.dana.ui.components.Rule
import io.github.ronganam.dana.ui.components.relativeAge
import io.github.ronganam.dana.ui.screens.common.byScript
import io.github.ronganam.dana.ui.viewmodels.AppRule
import io.github.ronganam.dana.ui.viewmodels.OverviewMath
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext

private val GUTTER = 18.dp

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
    /** Open loops (More → Open loops); null without them. */
    val openLoops: (() -> Unit)? = null,
    val letThrough: (QuietConversation) -> Unit = {},
    val setAlertKind: (AlertChoice, String) -> Unit = { _, _ -> }
)

/**
 * The Inbox, the list: counts, "Inbox", the noise (Clear the noise · M, or
 * the calm line when there is none), "Dana noticed" for the first rule
 * suggestion, the apps (name, what waits in words, summary, Clear) as one
 * tonal group, and the quiet apps folded at the end.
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
    /** Open loops' counts (a row under the noise box), null without them. */
    loops: LoopCounts? = null,
    /** "Your choices" is on the stage. */
    choicesOpen: Boolean = false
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
                    supporting = if (counts != null) "${counts.total} on your phone · ${counts.noise} noise" else "Your phone's notifications",
                    trailing = headerAsk
                )
                Column(Modifier.padding(horizontal = GUTTER), verticalArrangement = Arrangement.spacedBy(12.dp)) {
                    Spacer(Modifier.height(4.dp))
                    if (!accessGranted) AccessBox(actions.allowAccess)
                    if (overview != null) NoiseBox(overview, actions.clearNoise)
                    overview?.let { o -> OverviewMath.offers(o).firstOrNull() }?.let { s -> NoticedBox(s, actions.answer) }
                    if (loops != null && actions.openLoops != null) GroupedSection {
                        item {
                            LinkRow(
                                "Open loops",
                                "${loops.waitingOnMe} waiting on you · ${loops.waitingOnThem} on others",
                                warm = loops.waitingOnMe > 0,
                                onClick = actions.openLoops
                            )
                        }
                    }
                }
            }
            when {
                overview == null && failed -> item(key = "unreachable") {
                    Calm("Can't reach Dana.", "Your apps show here once the server answers.", Modifier.padding(horizontal = GUTTER))
                }
                overview == null -> item(key = "loading") {
                    Text("Looking…", style = MaterialTheme.typography.bodyMedium, color = MaterialTheme.colorScheme.onSurfaceVariant,
                        modifier = Modifier.padding(horizontal = GUTTER, vertical = 16.dp))
                }
                else -> {
                    item(key = "apps_head") {
                        SectionHeader("By app", Modifier.padding(horizontal = GUTTER).padding(top = 24.dp), meta = overview.apps.size.toString())
                    }
                    if (overview.apps.isEmpty()) item(key = "clear") {
                        Calm("All clear.", "Nothing is waiting on your phone.", Modifier.padding(horizontal = GUTTER))
                    }
                    itemsIndexed(overview.apps, key = { _, a -> "a_" + a.packageName }) { i, a ->
                        GroupTile(i, overview.apps.size, selected = wide && selected == a.packageName, modifier = Modifier.arrive("notifications", i)) {
                            AppRow(a, onOpen = { actions.openApp(a) }, onClear = { actions.clearApp(a) })
                        }
                    }
                    if (overview.quietApps.isNotEmpty()) {
                        val rows = if (quietOpen) overview.quietApps.size + 1 else 1
                        item(key = "quiet_fold") {
                            Spacer(Modifier.height(12.dp))
                            GroupTile(0, rows, selected = false) {
                                GroupRow(
                                    "Quiet apps",
                                    subtitle = "${overview.quietApps.size} kept quiet",
                                    trailing = { Text(if (quietOpen) "Hide" else "Show", style = MaterialTheme.typography.labelLarge, color = circuitColors.accent) },
                                    onClick = actions.toggleQuietApps
                                )
                            }
                        }
                        if (quietOpen) itemsIndexed(overview.quietApps, key = { _, a -> "qa_" + a.packageName }) { i, a ->
                            GroupTile(i + 1, rows, selected = wide && selected == a.packageName) {
                                AppRow(a, onOpen = { actions.openApp(a) }, onClear = { actions.clearApp(a) })
                            }
                        }
                    }
                    item(key = "choices") {
                        val n = OverviewMath.choiceCount(overview)
                        Spacer(Modifier.height(12.dp))
                        GroupTile(0, 1, selected = wide && choicesOpen) {
                            LinkRow("Your choices", if (n > 0) "$n kept quiet, alerts and offers" else "What you kept quiet and Dana's offers",
                                warm = false, onClick = actions.openChoices)
                        }
                    }
                }
            }
        }
    }
}

/**
 * One joined row of a tonal group inside a lazy list (the group's corners on
 * its outside, 2dp between rows), on the 16dp margin; [selected] (unfolded,
 * the app on the stage) lifts it with the accent bar at its start.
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

/** Notification access is off: one tonal row with the one thing to do. */
@Composable
private fun AccessBox(onAllow: () -> Unit) {
    val c = circuitColors
    GroupedSection {
        item {
            Column(Modifier.fillMaxWidth().padding(16.dp)) {
                Text("Notification access is off", style = MaterialTheme.typography.titleMedium, color = c.ink)
                Text("Nothing new reaches Dana until you allow it.", style = MaterialTheme.typography.bodyMedium, color = c.inkSoft, modifier = Modifier.padding(top = 2.dp))
                FilledButton("Allow access", Modifier.padding(top = 12.dp), onClick = onAllow)
            }
        }
    }
}

/** "M are noise: X, Instagram, Messages." with Clear the noise · M; or the calm line. */
@Composable
private fun NoiseBox(o: NotificationsOverview, onClear: () -> Unit) {
    val c = circuitColors
    val noise = o.counts.noise
    val noisiest = (o.apps + o.quietApps).filter { it.noise > 0 }.sortedByDescending { it.noise }.take(3).map { it.app }
    GroupedSection {
        item {
            Column(Modifier.fillMaxWidth().padding(16.dp)) {
                Text(
                    if (noise > 0) "$noise ${if (noise == 1) "is" else "are"} noise" +
                        (if (noisiest.isNotEmpty()) ": ${noisiest.joinToString(", ") { isolate(it) }}." else ".")
                    else "No noise left. What remains is worth a look.",
                    style = MaterialTheme.typography.bodyLarge,
                    color = c.ink
                )
                if (noise > 0) FilledButton("Clear the noise · $noise", Modifier.padding(top = 12.dp), onClick = onClear)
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

/** A row that opens another page (Open loops, Your choices): its name, one line, a chevron. */
@Composable
private fun LinkRow(title: String, line: String, warm: Boolean, onClick: () -> Unit) {
    val c = circuitColors
    Row(
        Modifier.fillMaxWidth().clickable(onClick = onClick).heightIn(min = 56.dp).padding(start = 16.dp, end = 8.dp, top = 8.dp, bottom = 8.dp),
        verticalAlignment = Alignment.CenterVertically
    ) {
        Column(Modifier.weight(1f)) {
            Text(title, style = MaterialTheme.typography.titleMedium, color = c.ink)
            Text(line, style = MaterialTheme.typography.bodyMedium, color = if (warm) c.warm else c.inkSoft)
        }
        Icon(Icons.AutoMirrored.Outlined.KeyboardArrowRight, contentDescription = null, tint = c.inkSoft, modifier = Modifier.size(24.dp))
    }
}

/** "Dana noticed": the server saw a pattern and offers a rule. */
@Composable
private fun NoticedBox(s: RuleSuggestion, onAnswer: (RuleSuggestion, Boolean) -> Unit) {
    val c = circuitColors
    GroupedSection {
        item {
            Column(Modifier.fillMaxWidth().padding(start = 16.dp, end = 16.dp, top = 16.dp, bottom = 8.dp)) {
                Text("Dana noticed", style = MaterialTheme.typography.titleMedium, color = c.ink)
                Text(
                    "${s.reason} Keep it quiet?",
                    style = MaterialTheme.typography.bodyMedium.copy(textDirection = TextDirection.Content),
                    color = c.inkSoft,
                    modifier = Modifier.padding(top = 2.dp)
                )
                Row(Modifier.padding(top = 8.dp).offset(x = (-12).dp), verticalAlignment = Alignment.CenterVertically) {
                    TextButton(onClick = { onAnswer(s, true) }, modifier = Modifier.heightIn(min = 48.dp)) { Text("Keep it quiet", color = c.accent) }
                    TextButton(onClick = { onAnswer(s, false) }, modifier = Modifier.heightIn(min = 48.dp)) { Text("No", color = c.inkSoft) }
                }
            }
        }
    }
}

@Composable
private fun Calm(title: String, line: String, modifier: Modifier = Modifier) {
    Column(modifier.padding(top = 20.dp, bottom = 10.dp)) {
        Text(title, style = MaterialTheme.typography.titleLarge)
        Text(line, style = MaterialTheme.typography.bodyMedium, color = MaterialTheme.colorScheme.onSurfaceVariant, modifier = Modifier.padding(top = 4.dp))
    }
}

/** The app's real launcher icon (cached by [AppIcons]), else its first two letters on a tile. */
@Composable
fun AppTile(pkg: String, name: String, size: Dp = 32.dp) {
    val ctx = LocalContext.current.applicationContext
    val icon by produceState<ImageBitmap?>(AppIcons.cached(pkg)?.asImageBitmap(), pkg) {
        if (value == null) value = withContext(Dispatchers.IO) { AppIcons.load(ctx, pkg) }?.asImageBitmap()
    }
    val bmp = icon
    // Without an icon: the letters on a hue picked from the app's name.
    val h = hues
    val hue = h.forName(name.ifBlank { pkg })
    Box(
        Modifier.size(size).clip(RoundedCornerShape(8.dp)).background(h.tint(hue)),
        contentAlignment = Alignment.Center
    ) {
        if (bmp != null) Image(bmp, contentDescription = null, modifier = Modifier.fillMaxSize())
        else Text(name.take(2), style = MaterialTheme.typography.labelMedium, color = h.text(hue))
    }
}

/**
 * What an app's row says under its name, in words: "3 waiting · 1 needs you
 * · Interrupts" (sentence case; only "needs you" warm).
 */
internal fun appWaitingWords(a: OverviewApp): List<Pair<String, Boolean>> = buildList {
    add("${a.count} waiting" to false)
    if (a.needsYou > 0) add("${a.needsYou} needs you" to true)
    if (a.rule == "alert") add("Interrupts" to false)
}

/** One app: its tile | name, what waits in words and up to two summary points | Clear. */
@Composable
private fun AppRow(a: OverviewApp, onOpen: () -> Unit, onClear: () -> Unit) {
    val c = circuitColors
    Row(
        Modifier.fillMaxWidth().clickable(onClick = onOpen).heightIn(min = 56.dp).padding(start = 16.dp, end = 4.dp, top = 12.dp, bottom = 12.dp),
        verticalAlignment = Alignment.Top
    ) {
        AppTile(a.packageName, a.app)
        Spacer(Modifier.width(12.dp))
        Column(Modifier.weight(1f)) {
            Text(a.app, style = MaterialTheme.typography.titleMedium.copy(textDirection = TextDirection.Content), color = c.ink, maxLines = 1, overflow = TextOverflow.Ellipsis)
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
            a.summary.take(2).forEach { raw ->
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
        if (a.count > 0) TextButton(onClick = onClear, modifier = Modifier.heightIn(min = 48.dp)) { Text("Clear", color = c.inkSoft) }
    }
}

/**
 * One app: its summary, how it behaves (Interrupt me / Let Dana decide /
 * Keep quiet as one single-choice list, each with its sentence), what's
 * waiting with Reply (when it can be answered from here) / Open / In 1 h /
 * Clear, and Clear all in the header.
 */
@Composable
fun AppDetail(app: OverviewApp, items: List<PhoneNotification>?, onBack: (() -> Unit)?, actions: NotificationsActions) {
    val c = circuitColors
    Column(Modifier.fillMaxSize()) {
        PageHeader(
            app.app,
            onBack = onBack,
            supporting = "${app.count} waiting",
            modifier = Modifier.widthIn(max = 760.dp)
        ) {
            if (app.count > 0) TextButton(onClick = { actions.clearApp(app) }, modifier = Modifier.heightIn(min = 48.dp)) { Text("Clear all", color = c.accent) }
        }
        Column(
            Modifier.weight(1f).fillMaxWidth().verticalScroll(rememberScrollState())
                .padding(horizontal = GUTTER).padding(bottom = 24.dp).widthIn(max = 720.dp)
        ) {
            if (app.summary.isNotEmpty() && app.summarySource == "ai") Column(Modifier.padding(top = 8.dp)) {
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

            SectionHeader("From this app", Modifier.padding(top = 24.dp))
            val rule = AppRule.of(app.rule)
            GroupedSection {
                AppRule.values().forEach { r ->
                    item(key = r.word) {
                        RuleChoice(r, selected = r == rule) { actions.setRule(app, r) }
                    }
                }
            }

            SectionHeader("Waiting", Modifier.padding(top = 24.dp), meta = if (app.count > 0) app.count.toString() else null)
            when {
                items == null && app.count > 0 -> Text("Loading…", style = MaterialTheme.typography.bodyMedium,
                    color = c.inkSoft, modifier = Modifier.padding(vertical = 12.dp))
                items.isNullOrEmpty() -> Text("Nothing waiting from this app.", style = MaterialTheme.typography.bodyMedium,
                    color = c.inkSoft, modifier = Modifier.padding(vertical = 12.dp))
                else -> GroupedSection {
                    items.forEach { n -> item(key = n.id) { WaitingItem(n, app.rule == "quiet", actions) } }
                }
            }
        }
    }
}

/** One choice of a single-choice list: the radio, its name and its sentence; the whole row is the target. */
@Composable
private fun RuleChoice(rule: AppRule, selected: Boolean, onPick: () -> Unit) {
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
    Column(Modifier.fillMaxWidth().padding(start = 16.dp, end = 12.dp, top = 12.dp, bottom = 4.dp)) {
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
        // The item's actions: text buttons (Reply tonal when the app can be answered from here); none filled.
        FlowRow(Modifier.padding(top = 4.dp).offset(x = (-8).dp), horizontalArrangement = Arrangement.spacedBy(0.dp), itemVerticalAlignment = Alignment.CenterVertically) {
            if (replyButton != null) FilledTonalButton(onClick = { replying = !replying }, modifier = Modifier.padding(start = 8.dp, end = 4.dp).heightIn(min = 40.dp)) { Text("Reply") }
            appButtons.forEach { t -> ItemAction(t) { actions.press(n, t) } }
            ItemAction("Open") { actions.open(n) }
            ItemAction("In 1 h") { actions.snooze(n) }
            ItemAction("Clear") { actions.clearOne(n) }
        }
        if (replying && replyButton != null) {
            if (quick.isNotEmpty()) FlowRow(Modifier.padding(top = 4.dp).offset(x = (-8).dp)) {
                quick.forEach { q -> ItemAction(q) { text = q } }
            }
            val shape = RoundedCornerShape(16.dp)
            fun send() {
                if (text.isBlank()) return
                actions.reply(n, text.trim())
                text = ""
                replying = false
            }
            BasicTextField(
                value = text,
                onValueChange = { text = it },
                textStyle = MaterialTheme.typography.bodyLarge.copy(color = c.ink, textDirection = TextDirection.Content),
                cursorBrush = SolidColor(c.accent),
                maxLines = 4,
                keyboardOptions = KeyboardOptions(capitalization = KeyboardCapitalization.Sentences, imeAction = ImeAction.Send),
                keyboardActions = KeyboardActions(onSend = { send() }),
                modifier = Modifier.fillMaxWidth().padding(top = 8.dp),
                decorationBox = { inner ->
                    Box(
                        Modifier.fillMaxWidth().heightIn(min = 48.dp).clip(shape).background(MaterialTheme.colorScheme.surfaceContainerHighest)
                            .padding(horizontal = 14.dp, vertical = 12.dp)
                    ) {
                        if (text.isEmpty()) Text("Reply to ${isolate(who)}…", style = MaterialTheme.typography.bodyLarge, color = c.mute)
                        // The field fills its box, so typed Hebrew starts at the right.
                        androidx.compose.foundation.layout.Box(Modifier.fillMaxWidth(), propagateMinConstraints = true) { inner() }
                    }
                }
            )
            FilledButton("Send", Modifier.padding(top = 8.dp, bottom = 8.dp), enabled = text.isNotBlank()) { send() }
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
