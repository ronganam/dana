package io.github.ronganam.dana.ui.screens.watching

import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.unit.dp
import io.github.ronganam.dana.data.watches.Watch
import io.github.ronganam.dana.data.watches.WatchRun
import io.github.ronganam.dana.data.watches.WatchSection
import io.github.ronganam.dana.data.watches.kickerWords
import io.github.ronganam.dana.data.watches.rowWords
import io.github.ronganam.dana.data.watches.watchSections
import io.github.ronganam.dana.ui.components.arrive
import io.github.ronganam.dana.ui.components.circuit.GroupedSection
import io.github.ronganam.dana.ui.components.circuit.PlaceHeader
import io.github.ronganam.dana.ui.components.circuit.SectionHeader
import io.github.ronganam.dana.ui.theme.Space
import io.github.ronganam.dana.ui.theme.circuitColors
import io.github.ronganam.dana.ui.viewmodels.NewWatchPhase
import io.github.ronganam.dana.ui.viewmodels.WatchingController
import java.time.ZonedDateTime

/**
 * The Watching list (the web's Watching page, docs/design.md): the header
 * ("3 active · 2 paused"), a field to make a watch in words, then sections
 * the user knows: Needs you (a run waits for an OK, answered here),
 * Reminders (scheduled), Watches (event driven), Paused, Done and ended.
 * A row: the source's glyph in its hue, the name, one line in plain words
 * ([rowWords]) and the on / paused switch.
 */
@Composable
fun WatchingList(
    controller: WatchingController,
    selectedId: String?,
    onOpen: (String) -> Unit,
    onOpenRun: (WatchRun) -> Unit,
    modifier: Modifier = Modifier,
    /** Folded: the conversation button and Ask Dana, at the end of the header row. */
    headerAsk: (@Composable () -> Unit)? = null,
) {
    val watches by controller.watches.collectAsState()
    val loaded by controller.loaded.collectAsState()
    val failed by controller.failed.collectAsState()
    val off by controller.off.collectAsState()
    val runs by controller.runs.collectAsState()
    val drafts by controller.drafts.collectAsState()
    val acting by controller.acting.collectAsState()
    val newWatch by controller.newWatch.collectAsState()
    val c = circuitColors
    val now = ZonedDateTime.now()
    var words by rememberSaveable { mutableStateOf("") }
    val compiling = newWatch?.phase == NewWatchPhase.Compiling

    val waiting = runs.values.filter { it.waiting }.map { it.watchId }.toSet()
    val sections = watchSections(watches, waiting)

    Column(modifier.fillMaxSize().verticalScroll(rememberScrollState())) {
        val line = when {
            !loaded && off -> "Watches are off on your Dana. An admin turns them on under Add-ons."
            !loaded && failed -> "Couldn't reach Dana."
            !loaded -> "Loading…"
            else -> kickerWords(watches)
        }
        PlaceHeader("Watching", supporting = line, trailing = headerAsk)
        Column(Modifier.fillMaxWidth().padding(horizontal = Space.screen)) {
            if (!off) WordsPill(
                text = words,
                onText = { words = it },
                placeholder = "What should Dana watch for?",
                busy = compiling,
                onSend = {
                    controller.startNew()
                    controller.setNewText(words.trim())
                    controller.compileNew()
                    words = ""
                },
                modifier = Modifier.padding(top = 16.dp)
            )
            if (loaded && watches.isEmpty()) Text(
                "Nothing watched yet. Say it in your words, like “tell me when my card is charged over 500”.",
                style = MaterialTheme.typography.bodyLarge, color = c.inkSoft,
                modifier = Modifier.padding(top = 24.dp, start = 4.dp, end = 4.dp)
            )
            var index = 0
            sections.forEach { (section, list) ->
                SectionHeader(
                    section.title, Modifier.padding(top = 24.dp),
                    meta = list.size.toString(),
                    metaColor = if (section == WatchSection.NeedsYou) c.warm else c.inkSoft,
                    titleColor = if (section == WatchSection.NeedsYou) c.warm else androidx.compose.ui.graphics.Color.Unspecified,
                )
                GroupedSection {
                    list.forEach { w ->
                        val i = index++
                        val run = runs[w.id]
                        item(key = w.id, color = if (run?.waiting == true) c.warmSurface else null, modifier = Modifier.arrive("watching", i)) {
                            Column {
                                WatchListRow(w, run, now, selected = w.id == selectedId, onToggle = { on -> controller.setPaused(w.id, !on) }) { onOpen(w.id) }
                                if (run != null && run.waiting) RequestBlock(
                                    run, drafts[w.id], run.activityId in acting,
                                    onApprove = { controller.answer(run, true) },
                                    onDeny = { controller.answer(run, false) },
                                    onOpenRun = { onOpenRun(run) },
                                    modifier = Modifier.padding(start = 72.dp, end = 12.dp, bottom = 12.dp)
                                )
                            }
                        }
                    }
                }
            }
            Spacer(Modifier.height(32.dp))
        }
    }
}

/** One watch in the list: glyph, name, its line in words (a run going on says so), and the switch. */
@Composable
private fun WatchListRow(w: Watch, run: WatchRun?, now: ZonedDateTime, selected: Boolean, onToggle: (Boolean) -> Unit, onClick: () -> Unit) {
    val c = circuitColors
    val quiet = !w.isActive
    val line = when {
        run?.waiting == true -> "Waiting for your OK"
        run != null -> "Running now · ${run.text.removePrefix("Using ")}"
        else -> rowWords(w, now)
    }
    PlaceRow(
        title = w.title.ifBlank { "Watch" },
        supporting = line,
        selected = selected,
        titleColor = if (quiet) c.inkSoft else c.ink,
        supportingColor = when {
            run?.waiting == true -> c.warm
            run != null -> c.accent
            quiet -> c.mute
            else -> c.inkSoft
        },
        leading = { val k = w.source(); ToneIcon(k.icon(), k.hue(), quiet = quiet) },
        // No switch on a watch whose connected app can no longer act: it stays paused (the line says why).
        trailing = if (!w.switchable) null else ({ WatchSwitch(on = w.isActive, title = w.title, onChange = onToggle) }),
        onClick = onClick,
    )
}
