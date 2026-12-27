package io.github.ronganam.dana.ui.screens.browser

import androidx.compose.animation.AnimatedVisibility
import androidx.compose.animation.fadeIn
import androidx.compose.animation.fadeOut
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.BoxWithConstraints
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxHeight
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.BasicTextField
import androidx.compose.foundation.text.KeyboardActions
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.filled.ArrowBack
import androidx.compose.material.icons.automirrored.filled.ArrowForward
import androidx.compose.material.icons.automirrored.filled.Send
import androidx.compose.material.icons.automirrored.outlined.Notes
import androidx.compose.material.icons.filled.KeyboardArrowDown
import androidx.compose.material.icons.filled.KeyboardArrowUp
import androidx.compose.material.icons.outlined.Check
import androidx.compose.material.icons.outlined.FitScreen
import androidx.compose.material.icons.outlined.Keyboard
import androidx.compose.material.icons.outlined.PanTool
import androidx.compose.material.icons.outlined.Person
import androidx.compose.material.icons.outlined.Refresh
import androidx.compose.material.icons.outlined.TouchApp
import androidx.compose.material.icons.outlined.Visibility
import androidx.compose.material3.Button
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.DropdownMenu
import androidx.compose.material3.DropdownMenuItem
import androidx.compose.material3.FilledTonalButton
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.LinearProgressIndicator
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.SegmentedButton
import androidx.compose.material3.SegmentedButtonDefaults
import androidx.compose.material3.SingleChoiceSegmentedButtonRow
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.focus.onFocusChanged
import androidx.compose.ui.graphics.SolidColor
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.platform.LocalFocusManager
import androidx.compose.ui.text.TextRange
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.ImeAction
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.text.input.TextFieldValue
import androidx.compose.ui.text.style.TextDirection
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.IntSize
import androidx.compose.ui.unit.dp
import io.github.ronganam.dana.data.browser.AskMode
import io.github.ronganam.dana.data.browser.BrowserControl
import io.github.ronganam.dana.data.browser.BrowserGeometry
import io.github.ronganam.dana.data.browser.BrowserLiveView
import io.github.ronganam.dana.data.browser.BrowserPending
import io.github.ronganam.dana.data.browser.BrowserSession
import io.github.ronganam.dana.data.browser.BrowserStep
import io.github.ronganam.dana.data.browser.BrowserTask
import io.github.ronganam.dana.ui.components.MenuEntry
import io.github.ronganam.dana.ui.components.OverflowMenu
import io.github.ronganam.dana.ui.components.content
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics
import io.github.ronganam.dana.ui.screens.common.EmptyNote
import io.github.ronganam.dana.ui.screens.common.LoadingLine
import io.github.ronganam.dana.ui.screens.notifications.InboxModel
import io.github.ronganam.dana.ui.theme.circuitColors
import io.github.ronganam.dana.ui.theme.tabular
import io.github.ronganam.dana.ui.viewmodels.BrowserController
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.flowOf

/** From this stage width the task panel sits beside the live view instead of under it. */
private val SIDE_PANEL_MIN = 720.dp

/**
 * The open session (android/docs/browser.md): the toolbar (back, forward,
 * reload, the address, tabs, Take over / Hand back, Fit to screen, the
 * keyboard, Close), what the task waits on (Allow / Deny, Continue), the
 * live view, and the task panel with "Ask Dana to…" — under the view on a
 * narrow stage, beside it on a wide one. [onBack]: back to the list (the
 * cover), null beside the list.
 */
@Composable
fun BrowserStage(bc: BrowserController, onBack: (() -> Unit)?) {
    val overview by bc.overview.collectAsState()
    val openId by bc.openId.collectAsState()
    val closed by bc.closed.collectAsState()
    val session = overview?.session(openId)
    val c = circuitColors
    when {
        closed != null -> Column(Modifier.fillMaxSize()) {
            StageBar(onBack)
            EmptyNote(closed!!, supporting = "Open it again from the list, or ask Dana.", actionLabel = "Back to sessions", onAction = { bc.closeView() })
        }
        session == null && overview == null -> Column(Modifier.fillMaxSize()) { StageBar(onBack); LoadingLine() }
        session == null -> Column(Modifier.fillMaxSize()) {
            StageBar(onBack)
            Text(
                if (openId == null) "Open a session from the list, or start one." else "This session isn't open any more.",
                style = MaterialTheme.typography.bodyLarge, color = c.inkSoft,
                modifier = Modifier.padding(horizontal = 24.dp, vertical = 28.dp)
            )
        }
        else -> SessionStage(bc, session, overview!!.taskOf(session), onBack)
    }
}

/** Just the back arrow, for the stage's empty states on the cover. */
@Composable
private fun StageBar(onBack: (() -> Unit)?) {
    if (onBack != null) IconButton(onClick = onBack, modifier = Modifier.padding(4.dp).size(48.dp)) {
        Icon(Icons.AutoMirrored.Filled.ArrowBack, contentDescription = "Back", tint = circuitColors.ink)
    }
}

@Composable
private fun SessionStage(bc: BrowserController, session: BrowserSession, task: BrowserTask?, onBack: (() -> Unit)?) {
    val view by bc.view.collectAsState()
    val user = session.control == BrowserControl.USER
    var keyboard by remember { mutableIntStateOf(0) }
    var fit by remember { mutableIntStateOf(0) }
    var viewSize by remember { mutableStateOf(IntSize.Zero) }
    val density = LocalDensity.current.density
    BrowserKeyboard(if (user) keyboard else 0, BrowserKeySink(text = bc::typeText, key = { k, m -> bc.pressKey(k, m) }))
    BoxWithConstraints(Modifier.fillMaxSize()) {
        val beside = maxWidth >= SIDE_PANEL_MIN
        Column(Modifier.fillMaxSize()) {
            Toolbar(
                bc, session, onBack,
                onKeyboard = { keyboard++ },
                onFit = {
                    if (viewSize.width > 0) {
                        val (w, h) = BrowserGeometry.fitSize(viewSize.width.toFloat(), viewSize.height.toFloat(), density)
                        bc.resize(w, h)
                    }
                    fit++
                }
            )
            if (session.page.loading) LinearProgressIndicator(Modifier.fillMaxWidth(), trackColor = MaterialTheme.colorScheme.surfaceContainerHigh)
            if (task != null) Pending(bc, task)
            if (beside) Row(Modifier.weight(1f).fillMaxWidth()) {
                LiveArea(bc, view, user, fit, Modifier.weight(1f).fillMaxHeight()) { viewSize = it }
                Column(
                    Modifier.width(340.dp).fillMaxHeight().background(MaterialTheme.colorScheme.surfaceContainerLow)
                ) {
                    Column(Modifier.weight(1f).verticalScroll(rememberScrollState()).padding(top = 12.dp)) {
                        if (task != null) TaskDetails(bc, task) else NoTask()
                    }
                    AskField(bc, Modifier.padding(12.dp))
                }
            } else {
                LiveArea(bc, view, user, fit, Modifier.weight(1f).fillMaxWidth()) { viewSize = it }
                TaskPanel(bc, task)
            }
        }
    }
}

// ---------- toolbar ----------

@Composable
private fun Toolbar(bc: BrowserController, session: BrowserSession, onBack: (() -> Unit)?, onKeyboard: () -> Unit, onFit: () -> Unit) {
    val c = circuitColors
    val user = session.control == BrowserControl.USER
    Column(Modifier.fillMaxWidth().padding(top = 4.dp)) {
        Row(Modifier.fillMaxWidth().padding(start = if (onBack != null) 4.dp else 12.dp, end = 4.dp), verticalAlignment = Alignment.CenterVertically) {
            if (onBack != null) IconButton(onClick = onBack, modifier = Modifier.size(48.dp)) {
                Icon(Icons.AutoMirrored.Filled.ArrowBack, contentDescription = "Back to sessions", tint = c.ink)
            }
            AddressField(session.page.url, enabled = user, onGo = bc::navigate, modifier = Modifier.weight(1f).padding(horizontal = 4.dp))
            Tabs(bc, session)
            OverflowMenu(listOf(MenuEntry("Close session") { bc.closeSession(session.id) }))
        }
        Row(Modifier.fillMaxWidth().padding(start = 4.dp, end = 12.dp), verticalAlignment = Alignment.CenterVertically) {
            ToolIcon(Icons.AutoMirrored.Filled.ArrowBack, "Go back", user) { bc.back() }
            ToolIcon(Icons.AutoMirrored.Filled.ArrowForward, "Go forward", user) { bc.forward() }
            ToolIcon(Icons.Outlined.Refresh, "Reload", user) { bc.reload() }
            ToolIcon(Icons.Outlined.FitScreen, "Fit to screen", true, onFit)
            ToolIcon(Icons.Outlined.Keyboard, "Keyboard", user, onKeyboard)
            Spacer(Modifier.weight(1f))
            if (user) FilledTonalButton(onClick = { bc.handBack() }) { Text("Hand back") }
            else FilledTonalButton(onClick = { bc.takeOver() }) { Text("Take over") }
        }
    }
}

@Composable
private fun ToolIcon(icon: androidx.compose.ui.graphics.vector.ImageVector, label: String, enabled: Boolean, onClick: () -> Unit) {
    IconButton(onClick = onClick, enabled = enabled, modifier = Modifier.size(48.dp)) {
        Icon(icon, contentDescription = label, tint = if (enabled) circuitColors.inkSoft else circuitColors.mute.copy(alpha = 0.5f))
    }
}

/** The page's address: shows where it is; typed into while the user drives, Go opens it. */
@Composable
private fun AddressField(url: String, enabled: Boolean, onGo: (String) -> Unit, modifier: Modifier = Modifier) {
    val c = circuitColors
    val focus = LocalFocusManager.current
    var focused by remember { mutableStateOf(false) }
    var value by remember(url) { mutableStateOf(TextFieldValue(url)) }
    BasicTextField(
        value = if (focused) value else TextFieldValue(shownAddress(url)),
        onValueChange = { value = it },
        enabled = enabled,
        singleLine = true,
        textStyle = MaterialTheme.typography.bodyLarge.copy(color = if (enabled) c.ink else c.inkSoft, textDirection = TextDirection.Ltr),
        cursorBrush = SolidColor(c.accent),
        keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Uri, imeAction = ImeAction.Go, autoCorrectEnabled = false),
        keyboardActions = KeyboardActions(onGo = { onGo(value.text); focus.clearFocus() }),
        modifier = modifier.heightIn(min = 48.dp).onFocusChanged {
            if (it.isFocused && !focused) value = TextFieldValue(url, TextRange(0, url.length))
            focused = it.isFocused
        },
        decorationBox = { inner ->
            Box(
                Modifier.fillMaxWidth().heightIn(min = 44.dp).clip(RoundedCornerShape(22.dp))
                    .background(MaterialTheme.colorScheme.surfaceContainerHigh).padding(horizontal = 16.dp),
                contentAlignment = Alignment.CenterStart
            ) {
                if (url.isEmpty() && !focused) Text("Address", style = MaterialTheme.typography.bodyLarge, color = c.mute)
                Box(Modifier.fillMaxWidth(), propagateMinConstraints = true) { inner() }
            }
        }
    )
}

/** "shop.example/cart" for "https://shop.example/cart"; about:blank stays. */
internal fun shownAddress(url: String): String = url.removePrefix("https://").removePrefix("http://").removePrefix("www.").trimEnd('/')

/** The tabs: their count as the button, a menu to switch. */
@Composable
private fun Tabs(bc: BrowserController, session: BrowserSession) {
    val c = circuitColors
    var open by remember { mutableStateOf(false) }
    val tabs = session.page.tabs
    Box {
        val label = if (tabs.size == 1) "1 tab" else "${tabs.size} tabs"
        IconButton(onClick = { open = true }, modifier = Modifier.size(48.dp).semantics { contentDescription = label }) {
            Box(
                Modifier.size(22.dp).border(2.dp, c.inkSoft, RoundedCornerShape(6.dp)),
                contentAlignment = Alignment.Center
            ) {
                Text(
                    tabs.size.coerceAtLeast(1).toString(),
                    style = MaterialTheme.typography.labelMedium.copy(fontWeight = FontWeight.SemiBold).tabular(),
                    color = c.inkSoft
                )
            }
        }
        DropdownMenu(expanded = open, onDismissRequest = { open = false }, containerColor = MaterialTheme.colorScheme.surfaceContainerHigh) {
            tabs.forEach { t ->
                DropdownMenuItem(
                    text = {
                        Column {
                            Text(t.title.ifBlank { "New tab" }, style = MaterialTheme.typography.bodyLarge.content(), maxLines = 1, overflow = TextOverflow.Ellipsis)
                            Text(shownAddress(t.url), style = MaterialTheme.typography.bodyMedium, color = c.inkSoft, maxLines = 1, overflow = TextOverflow.Ellipsis)
                        }
                    },
                    leadingIcon = { if (t.active) Icon(Icons.Outlined.Check, contentDescription = "Shown", tint = c.accent) else Spacer(Modifier.size(24.dp)) },
                    onClick = { open = false; if (!t.active) bc.switchTab(t.id) }
                )
            }
        }
    }
}

// ---------- what the task waits on ----------

/** Above the live view: the step that asks (Allow / Deny), or Needs you (Continue). */
@Composable
private fun Pending(bc: BrowserController, task: BrowserTask) {
    val c = circuitColors
    val p = task.pending ?: return
    Column(
        Modifier.fillMaxWidth().padding(start = 12.dp, end = 12.dp, top = 4.dp, bottom = 8.dp)
            .clip(RoundedCornerShape(20.dp)).background(c.warmSurface).padding(start = 16.dp, end = 12.dp, top = 12.dp, bottom = 8.dp)
    ) {
        when (p) {
            is BrowserPending.Approval -> {
                Text("Dana asks first", style = MaterialTheme.typography.bodyMedium, color = c.warm)
                Text(p.action, style = MaterialTheme.typography.titleMedium.content(), color = c.ink, modifier = Modifier.padding(top = 2.dp))
                if (p.detail.isNotBlank()) Text(p.detail, style = MaterialTheme.typography.bodyMedium.content(), color = c.inkSoft, maxLines = 2, overflow = TextOverflow.Ellipsis)
                Row(Modifier.fillMaxWidth().padding(top = 8.dp), horizontalArrangement = Arrangement.End, verticalAlignment = Alignment.CenterVertically) {
                    TextButton(onClick = { bc.answer(task, false) }) { Text("Deny") }
                    Spacer(Modifier.width(8.dp))
                    Button(onClick = { bc.answer(task, true) }) { Text("Allow") }
                }
            }
            is BrowserPending.User -> {
                Text("Needs you", style = MaterialTheme.typography.bodyMedium, color = c.warm)
                Text(p.reason, style = MaterialTheme.typography.titleMedium.content(), color = c.ink, modifier = Modifier.padding(top = 2.dp))
                Text("The browser is yours. Continue when you're done.", style = MaterialTheme.typography.bodyMedium, color = c.inkSoft)
                Row(Modifier.fillMaxWidth().padding(top = 8.dp), horizontalArrangement = Arrangement.End) {
                    Button(onClick = { bc.resumeTask(task) }) { Text("Continue") }
                }
            }
        }
    }
}

// ---------- the live view ----------

@Composable
private fun LiveArea(bc: BrowserController, view: BrowserLiveView?, user: Boolean, fit: Int, modifier: Modifier, onViewSize: (IntSize) -> Unit) {
    val c = circuitColors
    val frame by (view?.frame ?: remember { flowOf(null) }).collectAsState(null)
    val status by (view?.status ?: remember { flowOf(BrowserLiveView.Status.CONNECTING) }).collectAsState(BrowserLiveView.Status.CONNECTING)
    val viewport by bc.viewport.collectAsState()
    val offer by bc.offerTakeOver.collectAsState()
    var offering by remember { mutableStateOf(false) }
    LaunchedEffect(offer) {
        if (offer > 0) {
            offering = true
            delay(4_000)
            offering = false
        }
    }
    Box(modifier.clip(RoundedCornerShape(0.dp)).background(MaterialTheme.colorScheme.surfaceContainerLowest)) {
        BrowserLiveCanvas(
            frame = frame,
            page = viewport,
            userDrives = user,
            fit = fit,
            gestures = BrowserGestures(
                onTap = bc::click,
                onLongPress = bc::rightClick,
                onWheel = bc::wheel,
                onDrag = bc::drag,
                onAgentTap = bc::askToTakeOver
            ),
            onViewSize = onViewSize
        )
        when {
            frame == null && status != BrowserLiveView.Status.RETRYING -> Column(Modifier.align(Alignment.TopCenter).fillMaxWidth()) {
                LoadingLine()
                Text("Connecting to the browser…", style = MaterialTheme.typography.bodyMedium, color = c.inkSoft, modifier = Modifier.padding(horizontal = 16.dp))
            }
            status == BrowserLiveView.Status.RETRYING -> Note("Reconnecting…", Modifier.align(Alignment.TopCenter).padding(top = 12.dp))
        }
        AnimatedVisibility(offering && !user, enter = fadeIn(), exit = fadeOut(), modifier = Modifier.align(Alignment.BottomCenter).padding(12.dp)) {
            Row(
                Modifier.clip(RoundedCornerShape(16.dp)).background(MaterialTheme.colorScheme.inverseSurface).padding(start = 16.dp, end = 8.dp, top = 4.dp, bottom = 4.dp),
                verticalAlignment = Alignment.CenterVertically
            ) {
                Text("Dana is using the browser", style = MaterialTheme.typography.bodyMedium, color = MaterialTheme.colorScheme.inverseOnSurface)
                TextButton(
                    onClick = { offering = false; bc.takeOver() },
                    colors = ButtonDefaults.textButtonColors(contentColor = MaterialTheme.colorScheme.inversePrimary)
                ) { Text("Take over") }
            }
        }
    }
}

@Composable
private fun Note(text: String, modifier: Modifier = Modifier) {
    Text(
        text, style = MaterialTheme.typography.bodyMedium, color = MaterialTheme.colorScheme.inverseOnSurface,
        modifier = modifier.clip(RoundedCornerShape(16.dp)).background(MaterialTheme.colorScheme.inverseSurface).padding(horizontal = 14.dp, vertical = 8.dp)
    )
}

// ---------- the task ----------

/** Under the live view (a narrow stage): the task in one line, opened for its details; "Ask Dana to…" under it. */
@Composable
private fun TaskPanel(bc: BrowserController, task: BrowserTask?) {
    val c = circuitColors
    var open by rememberSaveable(task?.id) { mutableStateOf(false) }
    Column(
        Modifier.fillMaxWidth().clip(RoundedCornerShape(topStart = 24.dp, topEnd = 24.dp))
            .background(MaterialTheme.colorScheme.surfaceContainerLow).padding(bottom = 8.dp)
    ) {
        if (task != null) {
            Row(
                Modifier.fillMaxWidth().heightIn(min = 64.dp).padding(start = 16.dp, end = 4.dp, top = 8.dp),
                verticalAlignment = Alignment.CenterVertically
            ) {
                TaskLead(task.status)
                Column(Modifier.weight(1f).padding(start = 12.dp)) {
                    Text(task.text, style = MaterialTheme.typography.titleMedium.content(), color = c.ink, maxLines = 1, overflow = TextOverflow.Ellipsis)
                    Text(taskState(task), style = MaterialTheme.typography.bodyMedium, color = if (task.status.waits) c.warm else c.inkSoft, maxLines = 1, overflow = TextOverflow.Ellipsis)
                }
                IconButton(onClick = { open = !open }, modifier = Modifier.size(48.dp)) {
                    Icon(if (open) Icons.Filled.KeyboardArrowDown else Icons.Filled.KeyboardArrowUp, contentDescription = if (open) "Hide the task" else "Show the task", tint = c.inkSoft)
                }
            }
            if (open) Column(Modifier.heightIn(max = 320.dp).verticalScroll(rememberScrollState())) { TaskDetails(bc, task, header = false) }
        }
        AskField(bc, Modifier.padding(start = 12.dp, end = 12.dp, top = 8.dp))
    }
}

/** "Working · 5 steps", "Done · 08:01". */
private fun taskState(t: BrowserTask): String {
    val n = t.steps.size
    val steps = if (n == 1) "1 step" else "$n steps"
    return when {
        t.status.open -> t.status.words + " · " + steps
        else -> t.status.words + " · " + InboxModel.timeLabel(t.updatedAt, System.currentTimeMillis())
    }
}

@Composable
private fun NoTask() {
    Text(
        "No task in this session. Ask Dana to do something here, or browse yourself.",
        style = MaterialTheme.typography.bodyMedium, color = circuitColors.inkSoft,
        modifier = Modifier.padding(horizontal = 16.dp, vertical = 8.dp)
    )
}

/** The task: its request and state ([header]), when Dana asks, the result, the steps, Stop. */
@Composable
private fun TaskDetails(bc: BrowserController, task: BrowserTask, header: Boolean = true) {
    val c = circuitColors
    Column(Modifier.fillMaxWidth().padding(horizontal = 16.dp)) {
        if (header) {
            Row(verticalAlignment = Alignment.CenterVertically) {
                TaskLead(task.status)
                Text(taskState(task), style = MaterialTheme.typography.bodyMedium, color = if (task.status.waits) c.warm else c.inkSoft, modifier = Modifier.padding(start = 12.dp))
            }
            Text(task.text, style = MaterialTheme.typography.titleMedium.content(), color = c.ink, modifier = Modifier.padding(top = 8.dp))
        }
        if (task.result.isNotBlank()) Text(
            task.result, style = MaterialTheme.typography.bodyLarge.content(), color = c.ink, modifier = Modifier.padding(top = 12.dp)
        )
        if (task.status.open) {
            Text("When Dana asks first", style = MaterialTheme.typography.bodyMedium, color = c.inkSoft, modifier = Modifier.padding(top = 16.dp, bottom = 6.dp))
            AskModes(task.ask) { bc.setAsk(task, it) }
            Text(task.ask.line, style = MaterialTheme.typography.bodyMedium, color = c.inkSoft, modifier = Modifier.padding(top = 6.dp))
        }
        if (task.steps.isNotEmpty()) {
            Text("Steps", style = MaterialTheme.typography.titleMedium.copy(fontWeight = FontWeight.SemiBold), color = c.ink, modifier = Modifier.padding(top = 16.dp, bottom = 4.dp))
            task.steps.takeLast(30).forEach { StepLine(it) }
        }
        if (task.status.open) TextButton(onClick = { bc.stopTask(task) }, modifier = Modifier.padding(top = 4.dp)) {
            Text("Stop", color = MaterialTheme.colorScheme.error)
        }
    }
}

/** The ask mode as a three-way segmented button. */
@Composable
private fun AskModes(mode: AskMode, onPick: (AskMode) -> Unit) {
    SingleChoiceSegmentedButtonRow(Modifier.fillMaxWidth()) {
        AskMode.entries.forEachIndexed { i, m ->
            SegmentedButton(
                selected = m == mode,
                onClick = { onPick(m) },
                shape = SegmentedButtonDefaults.itemShape(i, AskMode.entries.size),
                icon = {},
                label = {
                    Text(
                        when (m) { AskMode.NEVER -> "Never"; AskMode.AUTO -> "When it matters"; AskMode.ALWAYS -> "Every step" },
                        maxLines = 1, overflow = TextOverflow.Ellipsis
                    )
                },
                modifier = Modifier.weight(if (m == AskMode.AUTO) 1.4f else 1f)
            )
        }
    }
}

@Composable
private fun StepLine(step: BrowserStep) {
    val c = circuitColors
    val color = if (!step.ok) MaterialTheme.colorScheme.error else if (step.kind == "ask" || step.kind == "user") c.warm else c.inkSoft
    Row(Modifier.fillMaxWidth().heightIn(min = 36.dp).padding(vertical = 4.dp), verticalAlignment = Alignment.CenterVertically) {
        Icon(
            when (step.kind) {
                "look" -> Icons.Outlined.Visibility
                "note" -> Icons.AutoMirrored.Outlined.Notes
                "ask" -> Icons.Outlined.PanTool
                "user" -> Icons.Outlined.Person
                else -> Icons.Outlined.TouchApp
            },
            contentDescription = null, tint = color, modifier = Modifier.size(18.dp)
        )
        Text(
            step.text, style = MaterialTheme.typography.bodyMedium.content(), color = if (step.ok) c.ink else MaterialTheme.colorScheme.error,
            modifier = Modifier.weight(1f).padding(start = 12.dp)
        )
        Text(clock(step.at), style = MaterialTheme.typography.labelMedium, color = c.mute, modifier = Modifier.padding(start = 8.dp))
    }
}

/** "09:32" of "2026-12-08T09:32:10+02:00" (the time as the server wrote it). */
internal fun clock(iso: String): String = Regex("""T(\d{2}:\d{2})""").find(iso)?.groupValues?.get(1).orEmpty()

/** "Ask Dana to…": a task in this session. */
@Composable
private fun AskField(bc: BrowserController, modifier: Modifier = Modifier) {
    val c = circuitColors
    var text by rememberSaveable { mutableStateOf("") }
    val send = { if (text.isNotBlank()) { bc.startTask(text); text = "" } }
    BasicTextField(
        value = text,
        onValueChange = { text = it },
        textStyle = MaterialTheme.typography.bodyLarge.copy(color = c.ink, textDirection = TextDirection.Content),
        cursorBrush = SolidColor(c.accent),
        maxLines = 4,
        keyboardOptions = KeyboardOptions(imeAction = ImeAction.Send),
        keyboardActions = KeyboardActions(onSend = { send() }),
        modifier = modifier.fillMaxWidth(),
        decorationBox = { inner ->
            Row(
                Modifier.fillMaxWidth().heightIn(min = 52.dp).clip(RoundedCornerShape(26.dp))
                    .background(MaterialTheme.colorScheme.surfaceContainerHigh).padding(start = 18.dp, end = 4.dp),
                verticalAlignment = Alignment.CenterVertically
            ) {
                Box(Modifier.weight(1f).padding(vertical = 12.dp)) {
                    if (text.isEmpty()) Text("Ask Dana to…", style = MaterialTheme.typography.bodyLarge, color = c.mute, maxLines = 1)
                    Box(Modifier.fillMaxWidth(), propagateMinConstraints = true) { inner() }
                }
                IconButton(onClick = send, enabled = text.isNotBlank(), modifier = Modifier.size(48.dp)) {
                    Icon(Icons.AutoMirrored.Filled.Send, contentDescription = "Ask Dana", tint = if (text.isNotBlank()) c.accent else c.mute)
                }
            }
        }
    )
}
