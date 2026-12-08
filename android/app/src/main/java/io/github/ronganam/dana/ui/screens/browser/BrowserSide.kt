package io.github.ronganam.dana.ui.screens.browser

import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.navigationBarsPadding
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.outlined.AccountCircle
import androidx.compose.material.icons.outlined.Block
import androidx.compose.material.icons.outlined.Check
import androidx.compose.material.icons.outlined.Close
import androidx.compose.material.icons.outlined.Autorenew
import androidx.compose.material.icons.outlined.PanTool
import androidx.compose.material.icons.outlined.Shield
import androidx.compose.material.icons.outlined.Tune
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.ModalBottomSheet
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.material3.rememberModalBottomSheetState
import androidx.compose.runtime.Composable
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.unit.dp
import io.github.ronganam.dana.data.browser.AskMode
import io.github.ronganam.dana.data.browser.BrowserControl
import io.github.ronganam.dana.data.browser.BrowserOverview
import io.github.ronganam.dana.data.browser.BrowserPending
import io.github.ronganam.dana.data.browser.BrowserProfile
import io.github.ronganam.dana.data.browser.BrowserSession
import io.github.ronganam.dana.data.browser.BrowserSettings
import io.github.ronganam.dana.data.browser.BrowserTask
import io.github.ronganam.dana.data.browser.BrowserTaskStatus
import io.github.ronganam.dana.ui.components.MenuEntry
import io.github.ronganam.dana.ui.components.OverflowMenu
import io.github.ronganam.dana.ui.components.circuit.GroupedSection
import io.github.ronganam.dana.ui.components.circuit.LocalPageBack
import io.github.ronganam.dana.ui.components.circuit.PageHeader
import io.github.ronganam.dana.ui.components.circuit.SectionHeader
import io.github.ronganam.dana.ui.components.isolate
import io.github.ronganam.dana.ui.screens.common.EmptyNote
import io.github.ronganam.dana.ui.screens.common.LoadingLine
import io.github.ronganam.dana.ui.screens.notifications.InboxModel
import io.github.ronganam.dana.ui.screens.now.IconCircle
import io.github.ronganam.dana.ui.screens.now.NowRowLayout
import io.github.ronganam.dana.ui.screens.settings.RadioRow
import io.github.ronganam.dana.ui.screens.settings.SwitchRow
import io.github.ronganam.dana.ui.theme.Hue
import io.github.ronganam.dana.ui.theme.circuitColors
import io.github.ronganam.dana.ui.theme.hues
import io.github.ronganam.dana.ui.viewmodels.BrowserController
import io.github.ronganam.dana.ui.viewmodels.BrowserSide

/**
 * The Browser screen's list (android/docs/browser.md): the open sessions,
 * the recent tasks and a link to Profiles and defaults; or that page itself.
 * [openId] marks the session shown beside it (unfolded).
 */
@Composable
fun BrowserList(bc: BrowserController, openId: String?) {
    val side by bc.side.collectAsState()
    if (side == BrowserSide.PROFILES) BrowserProfilesPage(bc) else BrowserSessions(bc, openId)
    NewSessionSheet(bc)
}

@Composable
private fun BrowserSessions(bc: BrowserController, openId: String?) {
    val overview by bc.overview.collectAsState()
    val error by bc.error.collectAsState()
    val o = overview
    Column(Modifier.fillMaxSize().verticalScroll(rememberScrollState()).padding(bottom = 24.dp)) {
        PageHeader("Browser", onBack = LocalPageBack.current, supporting = "Watch Dana browse, or browse yourself")
        when {
            o == null && error != null -> EmptyNote(error!!, error = true, actionLabel = "Try again", onAction = { bc.retry() })
            o == null -> LoadingLine()
            else -> {
                val sections = Modifier.padding(start = 12.dp, end = 12.dp, top = 16.dp)
                Sessions(bc, o, openId, sections)
                Tasks(bc, o, sections)
                Column(sections) {
                    SectionHeader("Settings")
                    GroupedSection {
                        item(key = "profiles") {
                            NowRowLayout(
                                title = "Profiles and defaults",
                                supporting = defaultsLine(o),
                                leading = { IconCircle(Icons.Outlined.Tune, circuitColors.accent) },
                                onClick = { bc.showSide(BrowserSide.PROFILES) }
                            )
                        }
                    }
                }
            }
        }
    }
}

/** "Ask when it matters · 2 profiles". */
private fun defaultsLine(o: BrowserOverview): String {
    val n = o.profiles.size
    return o.settings.ask.label + " · " + if (n == 1) "1 profile" else "$n profiles"
}

@Composable
private fun Sessions(bc: BrowserController, o: BrowserOverview, openId: String?, modifier: Modifier) {
    val c = circuitColors
    Column(modifier) {
        SectionHeader("Open sessions", action = {
            TextButton(onClick = { bc.showNewSession(true) }) { Text("New session") }
        })
        if (o.sessions.isEmpty()) Text(
            "None open. Ask Dana to look something up, or open one yourself.",
            style = MaterialTheme.typography.bodyMedium, color = c.inkSoft,
            modifier = Modifier.padding(start = 4.dp, end = 4.dp, bottom = 4.dp)
        ) else GroupedSection {
            o.sessions.forEach { s ->
                val task = o.taskOf(s)?.takeIf { it.status.open }
                val waits = task?.status?.waits == true
                item(key = s.id, color = if (waits) c.warmSurface else null) {
                    NowRowLayout(
                        title = s.page.label.ifBlank { "New tab" },
                        supporting = sessionLine(s, task),
                        supportingColor = if (waits) c.warm else Color.Unspecified,
                        leading = { IconCircle(if (s.fresh) Icons.Outlined.Shield else Icons.Outlined.AccountCircle, if (waits) c.warm else c.accent) },
                        trailing = { OverflowMenu(listOf(MenuEntry("Close session") { bc.closeSession(s.id) })) },
                        selected = s.id == openId,
                        onClick = { bc.open(s.id) }
                    )
                }
            }
        }
    }
}

/** "Default · Dana is browsing" / "Sandbox · Needs you: Sign in to the library". */
internal fun sessionLine(s: BrowserSession, task: BrowserTask?): String {
    val state = when {
        task?.pending is BrowserPending.User -> "Needs you: " + isolate((task.pending as BrowserPending.User).reason)
        task?.pending is BrowserPending.Approval -> "Asks: " + isolate((task.pending as BrowserPending.Approval).action)
        s.control == BrowserControl.USER -> "You're browsing"
        task != null -> "Dana is browsing"
        else -> "Idle"
    }
    return isolate(s.name) + " · " + state
}

@Composable
private fun Tasks(bc: BrowserController, o: BrowserOverview, modifier: Modifier) {
    if (o.tasks.isEmpty()) return
    val c = circuitColors
    val now = System.currentTimeMillis()
    Column(modifier) {
        SectionHeader("Recent tasks", meta = o.tasks.size.toString())
        GroupedSection {
            o.tasks.forEach { t ->
                val open = o.session(t.sessionId) != null
                item(key = t.id, color = if (t.status.waits) c.warmSurface else null) {
                    NowRowLayout(
                        title = t.text,
                        supporting = taskLine(t, now),
                        supportingColor = if (t.status.waits) c.warm else Color.Unspecified,
                        leading = { TaskLead(t.status) },
                        onClick = if (open) ({ bc.open(t.sessionId) }) else null
                    )
                }
            }
        }
    }
}

/** "Needs you · Sign in to the library", "Done · 08:01 · The pool is open…". */
private fun taskLine(t: BrowserTask, now: Long): String {
    val time = InboxModel.timeLabel(t.updatedAt, now)
    val what = when (val p = t.pending) {
        is BrowserPending.Approval -> isolate(p.action)
        is BrowserPending.User -> isolate(p.reason)
        null -> t.result.takeIf { it.isNotBlank() }?.let { isolate(it.lines().first()) }
    }
    return listOfNotNull(t.status.words, time.ifBlank { null }, what).joinToString(" · ")
}

/** A task's state as its lead: running (accent), waiting (warm), done (sage), failed (error), stopped (mute). */
@Composable
internal fun TaskLead(status: BrowserTaskStatus) {
    val c = circuitColors
    when (status) {
        BrowserTaskStatus.RUNNING -> IconCircle(Icons.Outlined.Autorenew, c.accent)
        BrowserTaskStatus.NEEDS_APPROVAL, BrowserTaskStatus.NEEDS_USER -> IconCircle(Icons.Outlined.PanTool, c.warm)
        BrowserTaskStatus.DONE -> IconCircle(Icons.Outlined.Check, hues.of(Hue.SAGE))
        BrowserTaskStatus.FAILED -> IconCircle(Icons.Outlined.Close, MaterialTheme.colorScheme.error)
        BrowserTaskStatus.STOPPED -> IconCircle(Icons.Outlined.Block, c.mute)
    }
}

/** New session: a profile (cookies and sign-ins kept) or a sandbox (nothing kept). */
@OptIn(ExperimentalMaterial3Api::class)
@Composable
private fun NewSessionSheet(bc: BrowserController) {
    val show by bc.newSession.collectAsState()
    val overview by bc.overview.collectAsState()
    if (!show) return
    val c = circuitColors
    ModalBottomSheet(
        onDismissRequest = { bc.showNewSession(false) },
        sheetState = rememberModalBottomSheetState(skipPartiallyExpanded = true),
        containerColor = MaterialTheme.colorScheme.surfaceContainerLow
    ) {
        Column(Modifier.fillMaxWidth().navigationBarsPadding().padding(start = 12.dp, end = 12.dp, bottom = 16.dp)) {
            Text(
                "New session", style = MaterialTheme.typography.titleLarge, color = c.ink,
                modifier = Modifier.padding(start = 4.dp, bottom = 12.dp)
            )
            GroupedSection {
                overview?.profiles.orEmpty().forEach { p ->
                    item(key = p.id) {
                        NowRowLayout(
                            title = p.name,
                            supporting = if (p.open) "Open now · cookies and sign-ins kept" else "Cookies and sign-ins kept",
                            leading = { IconCircle(Icons.Outlined.AccountCircle, c.accent) },
                            onClick = { bc.newSession(p.id) }
                        )
                    }
                }
                item(key = "fresh") {
                    NowRowLayout(
                        title = "Sandbox (nothing kept)",
                        supporting = "Removed when it closes",
                        leading = { IconCircle(Icons.Outlined.Shield, c.accent) },
                        onClick = { bc.newSession(null) }
                    )
                }
            }
        }
    }
}

/** Profiles and defaults: when Dana asks, the network, the default session, the profiles. */
@Composable
private fun BrowserProfilesPage(bc: BrowserController) {
    val overview by bc.overview.collectAsState()
    val o = overview
    var adding by rememberSaveable { mutableStateOf(false) }
    var renaming by remember { mutableStateOf<BrowserProfile?>(null) }
    var deleting by remember { mutableStateOf<BrowserProfile?>(null) }
    androidx.activity.compose.BackHandler { bc.showSide(BrowserSide.SESSIONS) }
    Column(Modifier.fillMaxSize().verticalScroll(rememberScrollState()).padding(bottom = 24.dp)) {
        PageHeader(
            "Profiles and defaults", onBack = { bc.showSide(BrowserSide.SESSIONS) },
            actions = { TextButton(onClick = { adding = true }) { Text("Add profile") } }
        )
        if (o == null) LoadingLine() else {
            val sections = Modifier.padding(start = 12.dp, end = 12.dp, top = 16.dp)
            Column(sections) {
                SectionHeader("When Dana asks first")
                GroupedSection {
                    AskMode.entries.forEach { m ->
                        item(key = m.wire) { RadioRow(m.label, o.settings.ask == m, onClick = { bc.setDefaultAsk(m) }, supporting = m.line) }
                    }
                }
            }
            Column(sections) {
                SectionHeader("Network")
                GroupedSection {
                    item(key = "lan") {
                        SwitchRow(
                            "Reach your home network", o.settings.lan, onChange = { bc.setLan(it) },
                            supporting = "Lets the browser open devices and pages on your local network"
                        )
                    }
                }
            }
            Column(sections) {
                SectionHeader("Dana browses in")
                GroupedSection {
                    item(key = "first") {
                        RadioRow("The first profile", o.settings.defaultSession == "", onClick = { bc.setDefaultSession("") }, supporting = o.profiles.firstOrNull()?.name)
                    }
                    o.profiles.forEach { p ->
                        item(key = "d-" + p.id) { RadioRow(p.name, o.settings.defaultSession == p.id, onClick = { bc.setDefaultSession(p.id) }) }
                    }
                    item(key = "fresh") {
                        RadioRow(
                            "Sandbox (nothing kept)", o.settings.defaultSession == BrowserSettings.FRESH,
                            onClick = { bc.setDefaultSession(BrowserSettings.FRESH) }, supporting = "A new one for each task"
                        )
                    }
                }
            }
            Column(sections) {
                SectionHeader("Profiles", meta = o.profiles.size.toString())
                if (o.profiles.isEmpty()) Text(
                    "No profiles yet. A profile keeps cookies and sign-ins, like your own browser.",
                    style = MaterialTheme.typography.bodyMedium, color = circuitColors.inkSoft, modifier = Modifier.padding(horizontal = 4.dp)
                ) else GroupedSection {
                    o.profiles.forEach { p ->
                        item(key = "p-" + p.id) {
                            NowRowLayout(
                                title = p.name,
                                supporting = when {
                                    p.open -> "Open now"
                                    p.lastUsedAt != null -> "Last used " + InboxModel.timeLabel(p.lastUsedAt, System.currentTimeMillis())
                                    else -> "Not used yet"
                                },
                                leading = { IconCircle(Icons.Outlined.AccountCircle, circuitColors.accent) },
                                trailing = {
                                    OverflowMenu(listOf(MenuEntry("Rename") { renaming = p }, MenuEntry("Delete") { deleting = p }), divideBefore = 1)
                                },
                                onLongClick = { renaming = p }
                            )
                        }
                    }
                }
            }
            Spacer(Modifier.height(8.dp))
        }
    }
    if (adding) NameDialog("Add a profile", "", confirm = "Add", onDone = { adding = false; if (it != null) bc.addProfile(it) })
    renaming?.let { p -> NameDialog("Rename the profile", p.name, confirm = "Rename", onDone = { renaming = null; if (it != null) bc.renameProfile(p.id, it) }) }
    deleting?.let { p ->
        AlertDialog(
            onDismissRequest = { deleting = null },
            title = { Text("Delete ${isolate(p.name)}?") },
            text = { Text("Its cookies and sign-ins are deleted too. An open session of it closes.") },
            confirmButton = { TextButton(onClick = { deleting = null; bc.deleteProfile(p.id) }) { Text("Delete", color = MaterialTheme.colorScheme.error) } },
            dismissButton = { TextButton(onClick = { deleting = null }) { Text("Keep it") } }
        )
    }
}

/** A profile's name; [onDone] gets it, or null when cancelled. */
@Composable
private fun NameDialog(title: String, initial: String, confirm: String, onDone: (String?) -> Unit) {
    var name by rememberSaveable { mutableStateOf(initial) }
    AlertDialog(
        onDismissRequest = { onDone(null) },
        title = { Text(title) },
        text = {
            OutlinedTextField(
                value = name, onValueChange = { name = it }, singleLine = true, label = { Text("Name") },
                textStyle = MaterialTheme.typography.bodyLarge.copy(textDirection = androidx.compose.ui.text.style.TextDirection.Content)
            )
        },
        confirmButton = { TextButton(onClick = { onDone(name.trim()) }, enabled = name.isNotBlank()) { Text(confirm) } },
        dismissButton = { TextButton(onClick = { onDone(null) }) { Text("Cancel") } }
    )
}
