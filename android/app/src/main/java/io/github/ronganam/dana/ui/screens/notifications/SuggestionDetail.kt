package io.github.ronganam.dana.ui.screens.notifications

import android.app.DatePickerDialog
import android.app.TimePickerDialog
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.text.BasicTextField
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.outlined.KeyboardArrowRight
import androidx.compose.material.icons.automirrored.outlined.Notes
import androidx.compose.material.icons.outlined.Alarm
import androidx.compose.material.icons.outlined.CalendarMonth
import androidx.compose.material.icons.outlined.EventAvailable
import androidx.compose.material.icons.outlined.Flag
import androidx.compose.material.icons.outlined.NotificationAdd
import androidx.compose.material.icons.outlined.Phone
import androidx.compose.material.icons.outlined.Place
import androidx.compose.material.icons.outlined.Schedule
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.*
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.SolidColor
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.SpanStyle
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.buildAnnotatedString
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.KeyboardCapitalization
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.text.style.TextDirection
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import io.github.ronganam.dana.data.models.CallSuggestion
import io.github.ronganam.dana.data.models.Triggers
import io.github.ronganam.dana.data.network.SuggestionEdits
import io.github.ronganam.dana.ui.components.MenuEntry
import io.github.ronganam.dana.ui.components.OverflowMenu
import io.github.ronganam.dana.ui.components.acceptLabel
import io.github.ronganam.dana.ui.components.circuit.GroupedSection
import io.github.ronganam.dana.ui.components.circuit.PageHeader
import io.github.ronganam.dana.ui.components.circuit.SectionHeader
import io.github.ronganam.dana.ui.components.isolate
import io.github.ronganam.dana.ui.components.momentNote
import io.github.ronganam.dana.ui.theme.circuitColors
import io.github.ronganam.dana.ui.theme.hues
import java.time.LocalDateTime

/**
 * One of Dana's suggestions, all of it (the web Inbox opens a suggestion to
 * review it before adding): what Dana suggests — its title edited in place,
 * when, the due day, priority, list and notes for a reminder; start, end and
 * place for an event — its one filled verb (Add reminder / Add to calendar,
 * with what was changed) beside Dismiss, and **Why**: the message or call it
 * came from, its whole text with the words Dana read marked. Ask Dana is in ⋯;
 * for an update to a reminder already on the list ("Already on your list: …",
 * "Add to the reminder"), ⋯ also offers "A new task instead" (accept `{as_new}`).
 */
@Composable
fun SuggestionDetail(
    s: CallSuggestion,
    busy: Boolean,
    appOf: (String) -> String?,
    onBack: (() -> Unit)?,
    actions: InboxActions
) {
    val c = circuitColors
    val now = remember(s.id) { System.currentTimeMillis() }
    val context = LocalContext.current
    val isEvent = s.kind == "event"
    val isTask = s.kind == "task"
    val editable = isEvent || isTask
    val words = InboxModel.suggText(s, now, appOf)

    // What can change before it is added (the accept route's overrides).
    var title by rememberSaveable(s.id) { mutableStateOf(s.title) }
    var notes by rememberSaveable(s.id) { mutableStateOf(s.description.orEmpty()) }
    var remindAt by rememberSaveable(s.id) { mutableStateOf(s.triggers.time?.let(::stamp).orEmpty()) }
    var start by rememberSaveable(s.id) { mutableStateOf(s.start?.let(::stamp).orEmpty()) }
    var end by rememberSaveable(s.id) { mutableStateOf(s.end?.let(::stamp).orEmpty()) }
    var place by rememberSaveable(s.id) { mutableStateOf(s.location.orEmpty()) }
    val changed = title.trim() != s.title || notes.trim() != s.description.orEmpty() ||
        remindAt != s.triggers.time?.let(::stamp).orEmpty() || start != s.start?.let(::stamp).orEmpty() ||
        end != s.end?.let(::stamp).orEmpty() || place.trim() != s.location.orEmpty()

    fun pick(current: String, onSet: (String) -> Unit) {
        val at = parseStamp(current) ?: LocalDateTime.now().plusHours(1).withMinute(0)
        DatePickerDialog(context, { _, y, m, d ->
            TimePickerDialog(context, { _, h, min -> onSet("%04d-%02d-%02d %02d:%02d".format(y, m + 1, d, h, min)) }, at.hour, at.minute, true).show()
        }, at.year, at.monthValue - 1, at.dayOfMonth).show()
    }

    fun accept() {
        if (!changed || !editable) return actions.acceptSuggestion(s)
        val edits = if (isEvent) SuggestionEdits.Event(
            title = title.trim().ifEmpty { s.title },
            start = start.ifEmpty { s.start?.let(::stamp).orEmpty() }.replace(' ', 'T') + ":00",
            end = end.ifEmpty { null }?.let { it.replace(' ', 'T') + ":00" },
            location = place.trim().ifEmpty { null }
        ) else SuggestionEdits.Task(
            title = title.trim().ifEmpty { s.title },
            dueDate = s.dueDate,
            priority = s.priority,
            group = s.group,
            triggers = s.triggers.copy(time = remindAt.ifEmpty { null }),
            description = notes.trim()
        )
        actions.acceptEdited(s, edits)
    }

    Column(Modifier.fillMaxSize()) {
        PageHeader(
            "Dana suggests",
            onBack = onBack,
            supporting = words.line,
            modifier = Modifier.widthIn(max = 760.dp)
        ) {
            OverflowMenu(
                listOfNotNull(
                    MenuEntry("A new task instead") { actions.acceptEdited(s, SuggestionEdits.AsNew) }.takeIf { s.kind == "task_update" && !busy },
                    MenuEntry("Ask Dana") { actions.askSuggestion(s) },
                    MenuEntry("Dismiss") { actions.dismissSuggestions(listOf(s)) }
                ),
                label = "More for ${s.title}"
            )
        }
        Column(
            Modifier.weight(1f).widthIn(max = 720.dp).fillMaxWidth().verticalScroll(rememberScrollState())
                .padding(horizontal = 16.dp).padding(bottom = 32.dp)
        ) {
            // The kind's tonal circle beside the title, edited in place.
            val hue = if (isEvent) hues.sky else hues.plum
            Row(Modifier.padding(top = 8.dp), verticalAlignment = Alignment.CenterVertically) {
                Box(Modifier.size(40.dp).clip(CircleShape).background(hues.tint(hue)), contentAlignment = Alignment.Center) {
                    Icon(if (isEvent) Icons.Outlined.EventAvailable else Icons.Outlined.NotificationAdd, null, tint = hues.text(hue), modifier = Modifier.size(20.dp))
                }
                Spacer(Modifier.width(14.dp))
                if (editable) PlainField(
                    title, { title = it }, "Title",
                    MaterialTheme.typography.titleLarge.copy(fontSize = 22.sp, lineHeight = 28.sp, fontWeight = FontWeight.SemiBold),
                    Modifier.weight(1f)
                ) else Text(
                    s.alertText ?: s.title,
                    style = MaterialTheme.typography.titleLarge.copy(textDirection = TextDirection.Content, textAlign = TextAlign.Start),
                    color = c.ink, modifier = Modifier.weight(1f)
                )
            }

            // The one filled verb, Dismiss beside it.
            Row(Modifier.padding(top = 20.dp), horizontalArrangement = Arrangement.spacedBy(8.dp), verticalAlignment = Alignment.CenterVertically) {
                FilledButton(s.acceptLabel("Add reminder"), enabled = !busy && title.isNotBlank()) { accept() }
                TonalButton("Dismiss", enabled = !busy) { actions.dismissSuggestions(listOf(s)) }
            }
            if (changed) Text(
                "Your changes are added with it.",
                style = MaterialTheme.typography.bodyMedium, color = c.inkSoft, modifier = Modifier.padding(top = 8.dp)
            )

            if (editable) {
                SectionHeader(if (isEvent) "The event" else "The reminder", Modifier.padding(top = 28.dp))
                GroupedSection {
                    if (isEvent) {
                        item { FieldRow(Icons.Outlined.CalendarMonth, start.ifEmpty { null }?.let { InboxModel.whenLabel(it.replace(' ', 'T'), now) } ?: "Pick a time", "Starts") { pick(start) { start = it } } }
                        item { FieldRow(Icons.Outlined.Schedule, end.ifEmpty { null }?.let { InboxModel.whenLabel(it.replace(' ', 'T'), now) } ?: "No end time", "Ends") { pick(end.ifEmpty { start }) { end = it } } }
                        item {
                            FieldShell(Icons.Outlined.Place, "Where") {
                                PlainField(place, { place = it }, "Add a place", MaterialTheme.typography.bodyLarge)
                            }
                        }
                    } else {
                        item {
                            FieldRow(
                                Icons.Outlined.Alarm,
                                remindAt.ifEmpty { null }?.let { InboxModel.whenLabel(it.replace(' ', 'T'), now) } ?: momentWords(s.triggers) ?: "No time set",
                                listOfNotNull("Reminds you", s.momentNote().takeIf { remindAt == s.triggers.time?.let(::stamp).orEmpty() }).joinToString(" · ")
                            ) { pick(remindAt) { remindAt = it } }
                        }
                        s.dueDate?.let { d -> item { FieldRow(Icons.Outlined.CalendarMonth, InboxModel.dateLabel(d, now), "Due") } }
                        item { FieldRow(Icons.Outlined.Flag, when (s.priority) { "high" -> "Important"; "low" -> "Low"; else -> "Normal" }, "Priority") }
                        item {
                            FieldShell(Icons.AutoMirrored.Outlined.Notes, "Notes") {
                                PlainField(notes, { notes = it }, "Add a note", MaterialTheme.typography.bodyLarge, singleLine = false)
                            }
                        }
                    }
                }
            }

            // Why: what it came from, all of it.
            SectionHeader("Why", Modifier.padding(top = 28.dp))
            SourceBlock(s, now, appOf, actions)
        }
    }
}

/** Where the suggestion came from: the app (or call) and who, when; its whole text with the words Dana read marked; a way to open it. */
@Composable
private fun SourceBlock(s: CallSuggestion, now: Long, appOf: (String) -> String?, actions: InboxActions) {
    val c = circuitColors
    val src = s.source
    val text = src?.text?.trim().orEmpty()
    val quote = s.evidence?.trim().orEmpty()
    val at = if (quote.length >= 4) text.indexOf(quote, ignoreCase = true) else -1
    val mark = c.accentTonal
    val body = remember(text, quote, at, mark) {
        buildAnnotatedString {
            append(text)
            if (at >= 0) addStyle(SpanStyle(background = mark, color = c.onAccentTonal), at, at + quote.length)
        }
    }
    GroupedSection {
        item {
            Row(Modifier.fillMaxWidth().heightIn(min = 72.dp).padding(horizontal = 16.dp, vertical = 12.dp), verticalAlignment = Alignment.CenterVertically) {
                if (s.fromNotification && src?.packageName != null) {
                    val app = appOf(src.packageName) ?: InboxModel.appName(null, src.packageName)
                    AppTile(src.packageName, app)
                } else Box(Modifier.size(40.dp).clip(CircleShape).background(MaterialTheme.colorScheme.surfaceContainerHighest), contentAlignment = Alignment.Center) {
                    Icon(Icons.Outlined.Phone, null, tint = c.inkSoft, modifier = Modifier.size(20.dp))
                }
                Spacer(Modifier.width(14.dp))
                Column(Modifier.weight(1f)) {
                    val who = if (s.fromNotification) src?.sender?.takeIf { it.isNotBlank() } ?: src?.title?.takeIf { it.isNotBlank() } ?: "A notification"
                    else "Call with ${src?.contact?.takeIf { it.isNotBlank() }?.let(::isolate) ?: "someone"}"
                    Text(
                        who, style = MaterialTheme.typography.titleMedium.copy(textDirection = TextDirection.Content, textAlign = TextAlign.Left),
                        color = c.ink, maxLines = 1, overflow = TextOverflow.Ellipsis, modifier = Modifier.fillMaxWidth()
                    )
                    val app = src?.packageName?.let { appOf(it) ?: InboxModel.appName(null, it) }
                    Text(
                        listOfNotNull(if (s.fromNotification) app else "Phone call", InboxModel.timeLabel(src?.callTimestamp, now).takeIf { it.isNotBlank() }).joinToString(" · "),
                        style = MaterialTheme.typography.bodyMedium, color = c.inkSoft, maxLines = 1
                    )
                }
            }
        }
        if (text.isNotEmpty()) item {
            Text(
                body,
                style = MaterialTheme.typography.bodyLarge.copy(textDirection = TextDirection.Content, textAlign = TextAlign.Start, lineHeight = 26.sp),
                color = c.ink,
                modifier = Modifier.fillMaxWidth().padding(16.dp)
            )
        }
        if (quote.isNotEmpty() && at < 0) item {
            Column(Modifier.fillMaxWidth().padding(16.dp)) {
                Text("What Dana read", style = MaterialTheme.typography.bodyMedium, color = c.inkSoft)
                Text(
                    quote, style = MaterialTheme.typography.bodyLarge.copy(textDirection = TextDirection.Content, textAlign = TextAlign.Start),
                    color = c.ink, modifier = Modifier.fillMaxWidth().padding(top = 4.dp)
                )
            }
        }
        if (s.sourceId.isNotBlank()) item {
            Row(
                Modifier.fillMaxWidth().clickable { actions.openSuggestionSource(s) }.heightIn(min = 56.dp).padding(horizontal = 16.dp),
                verticalAlignment = Alignment.CenterVertically
            ) {
                Text(
                    if (s.fromNotification) "Open the notification" else "Open the call",
                    style = MaterialTheme.typography.labelLarge, color = c.accent, modifier = Modifier.weight(1f)
                )
                Icon(Icons.AutoMirrored.Outlined.KeyboardArrowRight, null, tint = c.mute)
            }
        }
    }
}

/** A row of the suggestion's group: a glyph, the value, what it is; a tap changes it (when it can). */
@Composable
private fun FieldRow(icon: ImageVector, value: String, label: String, onClick: (() -> Unit)? = null) {
    val c = circuitColors
    Row(
        Modifier.fillMaxWidth().then(if (onClick != null) Modifier.clickable(onClick = onClick) else Modifier)
            .heightIn(min = 72.dp).padding(horizontal = 16.dp, vertical = 10.dp),
        verticalAlignment = Alignment.CenterVertically
    ) {
        Icon(icon, null, tint = c.inkSoft, modifier = Modifier.size(22.dp))
        Spacer(Modifier.width(16.dp))
        Column(Modifier.weight(1f)) {
            Text(value, style = MaterialTheme.typography.bodyLarge.copy(textDirection = TextDirection.Content, textAlign = TextAlign.Left), color = c.ink, modifier = Modifier.fillMaxWidth())
            Text(label, style = MaterialTheme.typography.bodyMedium, color = c.inkSoft)
        }
        if (onClick != null) Icon(Icons.AutoMirrored.Outlined.KeyboardArrowRight, null, tint = c.mute)
    }
}

/** A row holding a field typed in place (Where, Notes): its glyph, the field, its name under it. */
@Composable
private fun FieldShell(icon: ImageVector, label: String, field: @Composable () -> Unit) {
    val c = circuitColors
    Row(Modifier.fillMaxWidth().heightIn(min = 72.dp).padding(horizontal = 16.dp, vertical = 12.dp), verticalAlignment = Alignment.CenterVertically) {
        Icon(icon, null, tint = c.inkSoft, modifier = Modifier.size(22.dp))
        Spacer(Modifier.width(16.dp))
        Column(Modifier.weight(1f)) {
            field()
            Text(label, style = MaterialTheme.typography.bodyMedium, color = c.inkSoft)
        }
    }
}

/** A borderless field that looks like the text it edits (typed Hebrew starts at the right). */
@Composable
private fun PlainField(value: String, onChange: (String) -> Unit, placeholder: String, style: TextStyle, modifier: Modifier = Modifier, singleLine: Boolean = false) {
    val c = circuitColors
    val s = style.copy(color = c.ink, textDirection = TextDirection.Content)
    BasicTextField(
        value = value, onValueChange = onChange, textStyle = s, singleLine = singleLine,
        cursorBrush = SolidColor(MaterialTheme.colorScheme.primary),
        keyboardOptions = KeyboardOptions(capitalization = KeyboardCapitalization.Sentences),
        modifier = modifier.fillMaxWidth(),
        decorationBox = { inner ->
            Box {
                if (value.isEmpty()) Text(placeholder, style = s.copy(color = c.mute))
                Box(Modifier.fillMaxWidth(), propagateMinConstraints = true) { inner() }
            }
        }
    )
}

/** "2026-12-08T07:45:00" / "2026-12-08 07:45" → "2026-12-08 07:45". */
internal fun stamp(iso: String): String = iso.trim().replace('T', ' ').take(16)

private fun parseStamp(s: String): LocalDateTime? = runCatching { LocalDateTime.parse(s.trim().replace(' ', 'T').take(16)) }.getOrNull()

/** The moments that are not a time, in words ("On waking · Arriving home"), or null. */
private fun momentWords(t: Triggers): String? = buildList {
    if (t.wake == true) add("On waking")
    t.location?.location?.let { add("${if (t.location.event == "leave") "Leaving" else "Arriving"} ${isolate(it)}") }
    t.car?.let { add(if (it == "leave") "Leaving the car" else "Getting in the car") }
    t.train?.let { add(if (it == "leave") "Off the train" else "On the train") }
}.joinToString(" · ").ifEmpty { null }
