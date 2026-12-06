package io.github.ronganam.dana.ui.screens.about

import androidx.compose.foundation.background
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.BasicTextField
import androidx.compose.foundation.text.KeyboardActions
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.filled.KeyboardArrowRight
import androidx.compose.material.icons.filled.Close
import androidx.compose.material.icons.outlined.Bolt
import androidx.compose.material.icons.outlined.Home
import androidx.compose.material.icons.outlined.Info
import androidx.compose.material.icons.outlined.People
import androidx.compose.material.icons.outlined.Repeat
import androidx.compose.material.icons.outlined.CheckCircle
import androidx.compose.material.icons.outlined.ErrorOutline
import androidx.compose.material.icons.outlined.NotificationsPaused
import androidx.compose.material.icons.outlined.TaskAlt
import androidx.compose.material.icons.outlined.Undo
import androidx.compose.material3.Button
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.*
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.focus.onFocusChanged
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.SolidColor
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.platform.LocalFocusManager
import androidx.compose.ui.text.input.ImeAction
import androidx.compose.ui.text.input.KeyboardCapitalization
import androidx.compose.ui.text.style.TextDirection
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import io.github.ronganam.dana.data.models.AboutFact
import io.github.ronganam.dana.data.models.LearnedPhrase
import io.github.ronganam.dana.data.models.SelfCheck
import io.github.ronganam.dana.ui.components.ContentTitle
import io.github.ronganam.dana.ui.components.circuit.GroupRow
import io.github.ronganam.dana.ui.components.circuit.GroupedSection
import io.github.ronganam.dana.ui.components.circuit.PageHeader
import io.github.ronganam.dana.ui.components.content
import io.github.ronganam.dana.ui.components.contentEdge
import io.github.ronganam.dana.ui.components.quoted
import io.github.ronganam.dana.ui.screens.now.IconCircle
import io.github.ronganam.dana.ui.theme.circuitColors
import io.github.ronganam.dana.ui.theme.hues
import io.github.ronganam.dana.ui.viewmodels.MainViewModel

/** Source kinds Dana learned on its own (only their facts carry a caption saying where from). */
private val LEARNED = setOf("chat", "call", "imported")

/** The caption under a fact: where Dana learned it, or nothing when you added it yourself. */
internal fun factCaption(fact: AboutFact): String? = fact.sourceLine.takeIf { fact.sourceKind in LEARNED && it.isNotBlank() }

/** Dana's setup in words, for About you's link row and the Setup page's header: "All set" / "2 need you" / "Checking…". */
internal fun setupWords(checks: List<SelfCheck>, loading: Boolean): Pair<String, Boolean> {
    val failing = checks.count { it.failing }
    return when {
        checks.isEmpty() -> (if (loading) "Checking…" else "No checks from your server") to false
        failing == 1 -> "1 needs you" to true
        failing > 1 -> "$failing need you" to true
        else -> "All set" to false
    }
}

/**
 * About you: what Dana keeps about the owner as tonal groups of editable
 * lines (saved when the line is left or on Done, × forgets it with Undo; a
 * caption only on what Dana learned), how Dana acts, the phrases it runs
 * without the model, and one row to Dana's setup ([SetupScreen], the same
 * page Now's "Dana needs setup" row opens). One reading-width column.
 */
@Composable
fun AboutScreen(viewModel: MainViewModel, onBack: (() -> Unit)?, onOpenSetup: () -> Unit = {}) {
    val about = viewModel.aboutController
    val page by about.page.collectAsState()
    val phrases by about.phrases.collectAsState()
    val checks by about.checks.collectAsState()
    val loading by about.loading.collectAsState()
    val failed by about.failed.collectAsState()
    val c = circuitColors
    LaunchedEffect(Unit) { about.refresh() }

    Column(Modifier.fillMaxSize(), horizontalAlignment = Alignment.CenterHorizontally) {
        PageHeader("About you", onBack, supporting = "What Dana keeps about you. Edit any line.")
        Column(
            Modifier
                .widthIn(max = 680.dp)
                .fillMaxWidth()
                .weight(1f)
                .verticalScroll(rememberScrollState())
                .imePadding()
                .padding(horizontal = 16.dp)
                .padding(top = 8.dp, bottom = 32.dp),
            verticalArrangement = Arrangement.spacedBy(24.dp)
        ) {
            val p = page
            if (p == null) Column {
                Note(if (failed) "Couldn't load what Dana keeps. Check the connection, then try again." else "Loading…")
                if (failed && !loading) Button(onClick = { about.refresh() }, modifier = Modifier.heightIn(min = 48.dp)) { Text("Try again") }
            } else {
                val filled = p.sections.filter { it.facts.isNotEmpty() }
                if (filled.isEmpty()) Note("Nothing yet. Tell Dana something about you, or add it below.")
                filled.forEach { section ->
                    GroupedSection(title = section.label, meta = section.facts.size.toString()) {
                        section.facts.forEach { fact ->
                            item(key = fact.id) { FactRow(fact, sectionIcon(section.key), onSave = { about.edit(fact, it) }, onForget = { about.remove(fact) }) }
                        }
                    }
                }
                Column {
                    AddRow(onAdd = { about.add(it) })
                    if (p.maxChars > 0) Text(
                        "${p.usedChars} of ${p.maxChars} characters",
                        style = MaterialTheme.typography.bodyMedium, color = c.inkSoft, modifier = Modifier.padding(start = 4.dp, top = 8.dp)
                    )
                }
            }

            GroupedSection(title = "How Dana acts") {
                item { PlainRow(Icons.Outlined.Undo, "Acts at once", "Does things right away and shows Undo") }
                item { PlainRow(Icons.Outlined.TaskAlt, "Asks first", "Only before sending a message or deleting") }
                item { PlainRow(Icons.Outlined.NotificationsPaused, "Interrupts only when urgent", "The rest waits in Now") }
            }

            val learned = phrases.filter { it.active }
            if (learned.isEmpty()) Column {
                io.github.ronganam.dana.ui.components.circuit.SectionHeader("Learned phrases")
                Note("Nothing yet. When you ask for the same thing a few times, Dana learns to do it at once.")
            } else GroupedSection(title = "Learned phrases", meta = learned.size.toString()) {
                learned.forEach { ph -> item(key = ph.id) { PhraseRow(ph, onRemove = { about.removePhrase(ph) }) } }
            }

            val (state, needs) = setupWords(checks, loading)
            GroupedSection(title = "Dana's setup") {
                item(color = if (needs) c.warmSurface else null) {
                    GroupRow(
                        "Self-check",
                        subtitle = state,
                        leading = { IconCircle(if (needs) Icons.Outlined.ErrorOutline else Icons.Outlined.CheckCircle, if (needs) c.warm else c.accent) },
                        trailing = { Icon(Icons.AutoMirrored.Filled.KeyboardArrowRight, null, tint = c.mute) },
                        onClick = onOpenSetup
                    )
                }
            }
        }
    }
}

/**
 * Dana's setup: the server's self-checks (`GET /api/checks`) as one tonal
 * group, each with its state as an icon and a word line, and "Ignore for a
 * week" on a failing one. Now's "Dana needs setup" row and About you open it.
 */
@Composable
fun SetupScreen(viewModel: MainViewModel, onBack: (() -> Unit)?) {
    val about = viewModel.aboutController
    val checks by about.checks.collectAsState()
    val loading by about.loading.collectAsState()
    LaunchedEffect(Unit) { about.refresh() }
    val (state, _) = setupWords(checks, loading)
    Column(Modifier.fillMaxSize(), horizontalAlignment = Alignment.CenterHorizontally) {
        PageHeader("Dana's setup", onBack, supporting = state)
        Column(
            Modifier.widthIn(max = 680.dp).fillMaxWidth().weight(1f).verticalScroll(rememberScrollState())
                .padding(horizontal = 16.dp).padding(top = 8.dp, bottom = 32.dp)
        ) {
            val sorted = checks.sortedBy { if (it.failing) 0 else if (!it.ok) 1 else 2 }
            if (sorted.isNotEmpty()) GroupedSection {
                sorted.forEach { ch -> item(key = ch.key) { CheckRow(ch, onIgnore = { about.ignore(ch) }) } }
            }
            Text(
                "Dana checks these on your server. Fixing one usually happens on the web, in Settings.",
                style = MaterialTheme.typography.bodyMedium, color = circuitColors.inkSoft, modifier = Modifier.padding(start = 4.dp, top = 12.dp)
            )
        }
    }
}

@Composable
private fun Note(text: String) {
    Text(text, style = MaterialTheme.typography.bodyMedium, color = circuitColors.inkSoft, modifier = Modifier.padding(vertical = 4.dp, horizontal = 4.dp))
}

@Composable
private fun PlainRow(icon: ImageVector, title: String, supporting: String) {
    GroupRow(title, subtitle = supporting, leading = { IconCircle(icon, circuitColors.accent) }, modifier = Modifier.heightIn(min = 72.dp))
}

/** A section's icon for its facts' rows (the server's section keys; others get the generic one). */
private fun sectionIcon(key: String): ImageVector = when (key) {
    "people" -> Icons.Outlined.People
    "home" -> Icons.Outlined.Home
    "habits" -> Icons.Outlined.Repeat
    else -> Icons.Outlined.Info
}

/** A fact, editable in place: saved when the line is left or on Done; × forgets it. */
@Composable
private fun FactRow(fact: AboutFact, icon: ImageVector, onSave: (String) -> Unit, onForget: () -> Unit) {
    val c = circuitColors
    var text by rememberSaveable(fact.id, fact.text) { mutableStateOf(fact.text) }
    var focused by remember { mutableStateOf(false) }
    val focus = LocalFocusManager.current
    val edge = contentEdge(text)
    Row(Modifier.fillMaxWidth().heightIn(min = 72.dp).padding(start = 16.dp, end = 4.dp, top = 8.dp, bottom = 8.dp), verticalAlignment = Alignment.CenterVertically) {
        IconCircle(icon, c.accent)
        Spacer(Modifier.width(12.dp))
        Column(Modifier.weight(1f)) {
            BasicTextField(
                value = text,
                onValueChange = { text = it },
                textStyle = MaterialTheme.typography.bodyLarge.content().copy(color = c.ink, textAlign = edge),
                cursorBrush = SolidColor(c.accent),
                keyboardOptions = KeyboardOptions(capitalization = KeyboardCapitalization.Sentences, imeAction = ImeAction.Done),
                keyboardActions = KeyboardActions(onDone = { focus.clearFocus() }),
                modifier = Modifier.fillMaxWidth().onFocusChanged { f ->
                    if (focused && !f.isFocused) {
                        if (text.isBlank()) text = fact.text else if (text != fact.text) onSave(text)
                    }
                    focused = f.isFocused
                }
            )
            // Where it came from, only when Dana learned it (a call, a chat, an import): what you added needs no caption.
            val caption = if (focused) "Editing · Done saves" else factCaption(fact)
            if (!caption.isNullOrBlank()) Text(
                caption,
                style = MaterialTheme.typography.bodyMedium.copy(textDirection = TextDirection.Content, textAlign = edge),
                color = c.inkSoft, maxLines = 2, overflow = TextOverflow.Ellipsis,
                modifier = Modifier.fillMaxWidth().padding(top = 2.dp)
            )
        }
        IconButton(onClick = onForget, modifier = Modifier.size(48.dp)) {
            Icon(Icons.Filled.Close, contentDescription = "Forget this", tint = c.inkSoft, modifier = Modifier.size(20.dp))
        }
    }
}

/** "Something Dana should know…" and Add (the region's one filled action). */
@Composable
private fun AddRow(onAdd: (String) -> Unit) {
    val c = circuitColors
    var text by rememberSaveable { mutableStateOf("") }
    val add = {
        if (text.isNotBlank()) {
            onAdd(text)
            text = ""
        }
    }
    Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(8.dp)) {
        BasicTextField(
            value = text,
            onValueChange = { text = it },
            textStyle = MaterialTheme.typography.bodyLarge.content().copy(color = c.ink),
            cursorBrush = SolidColor(c.accent),
            keyboardOptions = KeyboardOptions(capitalization = KeyboardCapitalization.Sentences, imeAction = ImeAction.Done),
            keyboardActions = KeyboardActions(onDone = { add() }),
            modifier = Modifier.weight(1f),
            decorationBox = { inner ->
                Box(
                    Modifier
                        .heightIn(min = 48.dp)
                        .background(MaterialTheme.colorScheme.surfaceContainerHigh, RoundedCornerShape(24.dp))
                        .padding(horizontal = 16.dp, vertical = 12.dp),
                    contentAlignment = Alignment.CenterStart
                ) {
                    if (text.isEmpty()) Text("Something Dana should know…", style = MaterialTheme.typography.bodyLarge, color = c.mute)
                    // Full width, so a Hebrew line starts at the right.
                    Box(Modifier.fillMaxWidth(), propagateMinConstraints = true) { inner() }
                }
            }
        )
        Button(onClick = { add() }, enabled = text.isNotBlank(), modifier = Modifier.heightIn(min = 48.dp)) { Text("Add") }
    }
}

@Composable
private fun PhraseRow(p: LearnedPhrase, onRemove: () -> Unit) {
    val c = circuitColors
    val used = when (p.timesUsed) {
        0 -> "Not used yet"
        1 -> "Used once"
        else -> "Used ${p.timesUsed} times"
    }
    Row(Modifier.fillMaxWidth().heightIn(min = 72.dp).padding(start = 16.dp, end = 4.dp, top = 8.dp, bottom = 8.dp), verticalAlignment = Alignment.CenterVertically) {
        IconCircle(Icons.Outlined.Bolt, c.accent)
        Spacer(Modifier.width(12.dp))
        ContentTitle(
            quoted(p.phrase), Modifier.weight(1f),
            supporting = listOf(p.does, used).filter { it.isNotBlank() }.joinToString(" · "),
            titleColor = c.ink, supportingColor = c.inkSoft, titleLines = 1, supportingLines = 1
        )
        IconButton(onClick = onRemove, modifier = Modifier.size(48.dp)) {
            Icon(Icons.Filled.Close, contentDescription = "Send this phrase through Dana again", tint = c.inkSoft, modifier = Modifier.size(20.dp))
        }
    }
}

/** A self-check: its state as an icon (done green, needs you warm, ignored muted), the label and its detail, Ignore for a week. */
@Composable
private fun CheckRow(ch: SelfCheck, onIgnore: () -> Unit) {
    val c = circuitColors
    val (icon, tint: Color) = when {
        ch.ok -> Icons.Outlined.CheckCircle to hues.sage
        ch.ignoredUntil != null -> Icons.Outlined.NotificationsPaused to c.mute
        else -> Icons.Outlined.ErrorOutline to c.warm
    }
    val detail = when {
        ch.ignoredUntil != null && !ch.ok -> listOf(ch.detail, "Ignored until ${ch.ignoredUntil.take(10)}").filter { it.isNotBlank() }.joinToString(" · ")
        ch.ok && ch.detail.isBlank() -> "Working"
        else -> ch.detail
    }
    Column(Modifier.fillMaxWidth().padding(start = 16.dp, end = 12.dp, top = 12.dp, bottom = if (ch.failing) 4.dp else 12.dp)) {
        Row(verticalAlignment = Alignment.Top) {
            IconCircle(icon, tint)
            Spacer(Modifier.width(12.dp))
            ContentTitle(ch.label, Modifier.weight(1f), supporting = detail.ifBlank { null }, titleColor = c.ink, supportingColor = c.inkSoft, titleLines = 2, supportingLines = 4)
        }
        if (ch.failing) Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.End) {
            TextButton(onClick = onIgnore, modifier = Modifier.heightIn(min = 48.dp)) { Text("Ignore for a week", color = c.accent) }
        }
    }
}
