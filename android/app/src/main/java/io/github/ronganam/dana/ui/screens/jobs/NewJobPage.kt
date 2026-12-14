package io.github.ronganam.dana.ui.screens.jobs

import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.imePadding
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.widthIn
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.BasicTextField
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.outlined.Close
import androidx.compose.material.icons.outlined.Event
import androidx.compose.material3.Button
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.focus.FocusRequester
import androidx.compose.ui.focus.focusRequester
import androidx.compose.ui.graphics.SolidColor
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.style.TextDirection
import androidx.compose.ui.unit.dp
import io.github.ronganam.dana.ui.components.circuit.PageHeader
import io.github.ronganam.dana.ui.theme.circuitColors

/** The New job box's placeholder (docs/jobs.md, "The Jobs page"). */
const val NEW_JOB_HINT = "Get the dishwasher fixed. Noam the technician needs the model number."

/**
 * New job: one box "What should Dana take care of?" in the user's own words
 * (people, numbers, the deadline: Dana takes them from here), an optional
 * "By when" date, and the one filled Start (`POST /api/jobs`; the job opens).
 */
@Composable
fun NewJobPage(creating: Boolean, onBack: (() -> Unit)?, onCreate: (request: String, due: String?, done: (Boolean) -> Unit) -> Unit, autoFocus: Boolean = true) {
    val c = circuitColors
    val context = LocalContext.current
    var text by rememberSaveable { mutableStateOf("") }
    var due by rememberSaveable { mutableStateOf<String?>(null) }
    val focuser = remember { FocusRequester() }
    LaunchedEffect(Unit) { if (autoFocus) runCatching { focuser.requestFocus() } }
    Column(Modifier.fillMaxSize().imePadding()) {
        PageHeader("New job", onBack = onBack)
        Column(
            Modifier.weight(1f).fillMaxWidth().verticalScroll(rememberScrollState()),
            horizontalAlignment = Alignment.CenterHorizontally
        ) {
            Column(Modifier.widthIn(max = 720.dp).fillMaxWidth().padding(horizontal = 16.dp)) {
                Text(
                    "What should Dana take care of?",
                    style = MaterialTheme.typography.titleMedium, color = c.ink,
                    modifier = Modifier.padding(top = 8.dp, bottom = 8.dp)
                )
                BasicTextField(
                    value = text,
                    onValueChange = { text = it.take(4000) },
                    enabled = !creating,
                    minLines = 4,
                    maxLines = 12,
                    textStyle = MaterialTheme.typography.bodyLarge.copy(color = c.ink, textDirection = TextDirection.Content),
                    cursorBrush = SolidColor(c.accent),
                    modifier = Modifier.fillMaxWidth().focusRequester(focuser),
                    decorationBox = { inner ->
                        Box(
                            Modifier.fillMaxWidth().clip(RoundedCornerShape(20.dp)).background(MaterialTheme.colorScheme.surfaceContainerHigh)
                                .padding(horizontal = 16.dp, vertical = 14.dp)
                        ) {
                            if (text.isEmpty()) Text(NEW_JOB_HINT, style = MaterialTheme.typography.bodyLarge, color = c.mute)
                            Box(Modifier.fillMaxWidth(), propagateMinConstraints = true) { inner() }
                        }
                    }
                )
                Text(
                    "Say who and what it involves, numbers and any deadline. Dana works on it in the background and asks you before anything is sent, paid or booked.",
                    style = MaterialTheme.typography.bodyMedium, color = c.inkSoft,
                    modifier = Modifier.padding(top = 8.dp)
                )
                Row(Modifier.fillMaxWidth().padding(top = 16.dp), verticalAlignment = Alignment.CenterVertically) {
                    Icon(Icons.Outlined.Event, contentDescription = null, tint = c.inkSoft, modifier = Modifier.size(20.dp))
                    Text("By when", style = MaterialTheme.typography.bodyLarge, color = c.ink, modifier = Modifier.weight(1f).padding(start = 12.dp))
                    TextButton(onClick = { pickDate(context, due) { due = it } }, enabled = !creating, modifier = Modifier.heightIn(min = 48.dp)) {
                        Text(due?.let { dayWords(it) } ?: "No date")
                    }
                    if (due != null) IconButton(onClick = { due = null }, modifier = Modifier.size(48.dp)) {
                        Icon(Icons.Outlined.Close, contentDescription = "No date", tint = c.inkSoft)
                    }
                }
                Row(Modifier.fillMaxWidth().padding(top = 16.dp, bottom = 32.dp), verticalAlignment = Alignment.CenterVertically) {
                    Button(
                        onClick = { onCreate(text, due) { ok -> if (ok) { text = ""; due = null } } },
                        enabled = text.isNotBlank() && !creating,
                        colors = ButtonDefaults.buttonColors(containerColor = c.accentFilled, contentColor = c.onAccentFilled),
                        modifier = Modifier.heightIn(min = 48.dp)
                    ) { Text("Start the job") }
                    if (creating) CircularProgressIndicator(Modifier.padding(start = 16.dp).size(20.dp), strokeWidth = 2.dp, color = c.accent)
                }
            }
        }
    }
}
