package io.github.ronganam.dana.ui.screens.projects

import androidx.compose.material3.SegmentedButton
import androidx.compose.material3.ExperimentalMaterial3Api
import android.app.DatePickerDialog
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.DropdownMenu
import androidx.compose.material3.DropdownMenuItem
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.*
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import io.github.ronganam.dana.data.projects.Column as Col
import io.github.ronganam.dana.data.projects.Entry
import io.github.ronganam.dana.data.projects.EntryFile
import io.github.ronganam.dana.data.projects.Lang
import io.github.ronganam.dana.data.projects.ProjectItems
import io.github.ronganam.dana.data.projects.ProjectsCore
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.Close
import androidx.compose.material.icons.filled.ArrowDropDown
import androidx.compose.material.icons.filled.Check
import androidx.compose.material.icons.filled.Star
import androidx.compose.material.icons.outlined.StarOutline
import androidx.compose.material.icons.outlined.Image
import androidx.compose.material.icons.outlined.Audiotrack
import androidx.compose.material.icons.outlined.Movie
import androidx.compose.material.icons.outlined.PictureAsPdf
import androidx.compose.material.icons.automirrored.outlined.InsertDriveFile
import androidx.compose.material.icons.outlined.Edit
import io.github.ronganam.dana.ui.components.AddedByApp
import io.github.ronganam.dana.ui.components.circuit.HeaderAction
import io.github.ronganam.dana.ui.components.circuit.PageHeader
import io.github.ronganam.dana.ui.components.isolate
import io.github.ronganam.dana.ui.screens.common.isolatedParts
import io.github.ronganam.dana.ui.components.serverImageRequest
import io.github.ronganam.dana.ui.viewmodels.ProjectsController
import coil.compose.AsyncImage
import java.time.LocalDate

/**
 * An entry: its decision, call / WhatsApp / link, its values edited in place
 * by type, details (Markdown), files, the section it sits in, delete. Beside
 * the table when the stage is wide, else full screen (× / Back closes it).
 */
@Composable
internal fun EntryPane(c: ProjectsController, items: ProjectItems, e: Entry, serverUrl: String, apiToken: String, overPage: Boolean = true) {
    val lang = LocalProjectLang.current
    val s = items.sections.firstOrNull { it.id == e.sectionId }
    val edit = items.project.canEdit && e.access != "read"
    val editing by c.editing.collectAsState()
    val phone = ProjectsCore.firstPhone(e, s)
    val link = ProjectsCore.safeUrl(e.url)
    val extras = ProjectsCore.extraFields(e, s)

    Column(Modifier.fillMaxSize().verticalScroll(rememberScrollState()).padding(bottom = 32.dp)) {
        // One header: over the page a back arrow, beside it a labelled close; the section it sits in under the title.
        PageHeader(
            e.title.ifBlank { "Untitled" },
            onBack = if (overPage) ({ c.closeEntry() }) else null,
            supporting = isolatedParts(listOfNotNull(s?.title ?: "Other items", e.sharedBy?.let { "in ${isolate(it)}'s project" }).joinToString(" · ")),
            actions = {
                if (edit) HeaderAction(Icons.Outlined.Edit, "Rename", onClick = { c.edit("title") })
                if (!overPage) HeaderAction(Icons.Filled.Close, "Close", onClick = { c.closeEntry() })
            }
        )
        Column(Modifier.padding(horizontal = 20.dp)) {
        // A connected app wrote some of it: one quiet line (server docs/connector.md, "Whose words").
        AddedByApp(e.addedByApp, Modifier.padding(top = 2.dp))
        if (editing == "title") {
            var draft by rememberSaveable(e.id) { mutableStateOf(e.title) }
            InkField(draft, { draft = it.take(120) }, Modifier.fillMaxWidth().padding(top = 6.dp), onDone = { c.rename(e, draft) })
            Row(Modifier.padding(top = 6.dp), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                ActButton("Cancel", act = Act.TEXT) { c.edit(null) }
                ActButton("Save", act = Act.FILLED) { c.rename(e, draft) }
            }
        }
        // Decision
        if (s?.isOptions == true) {
            // The decision as one segmented control: every choice stays visible, the current one marked.
            androidx.compose.material3.SingleChoiceSegmentedButtonRow(Modifier.padding(top = 12.dp).fillMaxWidth()) {
                ProjectsCore.DECISIONS.forEachIndexed { i, d ->
                    SegmentedButton(
                        selected = e.decision == d,
                        onClick = { if (edit) c.decide(e, d) },
                        enabled = edit,
                        shape = androidx.compose.material3.SegmentedButtonDefaults.itemShape(i, ProjectsCore.DECISIONS.size),
                        icon = {}
                    ) { Text(ProjectsCore.decisionLabel(d, lang), maxLines = 1, overflow = TextOverflow.Ellipsis, style = MaterialTheme.typography.labelLarge) }
                }
            }
        }
        // Call / WhatsApp / link
        if (phone != null || link.isNotEmpty()) {
            @OptIn(androidx.compose.foundation.layout.ExperimentalLayoutApi::class)
            FlowRow(Modifier.padding(top = 12.dp).fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(8.dp),
                verticalArrangement = Arrangement.spacedBy(8.dp)) {
                phone?.let {
                    ActButton(t("Call ", "חיוג ") + it.value, act = Act.TONAL) { c.openLink("tel:${it.tel}") }
                    ActButton("WhatsApp") { c.openLink("https://wa.me/${it.wa}") }
                }
                if (link.isNotEmpty()) ActButton(t("Open ", "פתיחת ") + ProjectsCore.host(link), act = if (phone == null) Act.TONAL else Act.TEXT) { c.openLink(link) }
            }
        }
        // Values
        val cols = s?.columns.orEmpty()
        if (cols.isNotEmpty() || extras.isNotEmpty()) {
            Spacer(Modifier.height(16.dp))
            val rows = cols.map { it to "col:${it.key}" } + extras.mapIndexed { i, f -> Col(key = "", name = f.name, type = f.type) to "extra:$i" }
            Joined(rows) { (col, key) -> ValueRow(c, e, col, key, editing, edit) }
        }
        e.summary?.let {
            Block(t("From the link", "מהקישור")) { Boxed(Modifier.fillMaxWidth()) { Text(it, style = MaterialTheme.typography.bodyMedium.byContent()) } }
        }
        // Details
        Block(t("Details", "פרטים"), action = if (edit && editing != "body" && e.body.isNotBlank()) ({ c.edit("body") }) else null) {
            when {
                editing == "body" -> {
                    var draft by rememberSaveable(e.id) { mutableStateOf(e.body) }
                    InkField(draft, { draft = it }, Modifier.fillMaxWidth().heightIn(min = 160.dp),
                        placeholder = t("Details (Markdown)", "פרטים (Markdown)"), singleLine = false)
                    Row(Modifier.padding(top = 8.dp), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                        ActButton(t("Cancel", "ביטול"), act = Act.TEXT) { c.edit(null) }
                        ActButton(t("Save", "שמירה"), act = Act.FILLED) { c.saveBody(e, draft) }
                    }
                }
                e.body.isNotBlank() -> Boxed(Modifier.fillMaxWidth()) { MarkdownBody(e.body, Modifier.fillMaxWidth()) }
                edit -> ActButton(t("Add details", "הוספת פרטים"), act = Act.TEXT) { c.edit("body") }
                else -> Text("—", color = MaterialTheme.colorScheme.onSurfaceVariant)
            }
        }
        Files(c, e, edit, serverUrl, apiToken)
        if (edit) {
            Row(Modifier.padding(top = 20.dp).fillMaxWidth(), verticalAlignment = Alignment.CenterVertically) {
                MoveMenu(c, items, e, Modifier.weight(1f))
                ActButton(t("Delete", "מחיקה")) { c.askDeleteEntry(e, lang) }
            }
        }
        }
    }
}

@Composable
private fun Block(title: String, action: (() -> Unit)? = null, content: @Composable ColumnScope.() -> Unit) {
    Column(Modifier.padding(top = 20.dp)) {
        Row(verticalAlignment = Alignment.CenterVertically, modifier = Modifier.padding(bottom = 6.dp).heightIn(min = 48.dp)) {
            Text(title, style = MaterialTheme.typography.titleMedium.copy(fontWeight = androidx.compose.ui.text.font.FontWeight.SemiBold), modifier = Modifier.weight(1f))
            action?.let { ActButton(t("Edit", "עריכה"), act = Act.TEXT, onClick = it) }
        }
        content()
    }
}

/** One column value: name, value; a tap edits it the way its type asks. */
@Composable
private fun ValueRow(c: ProjectsController, e: Entry, col: Col, key: String, editing: String?, edit: Boolean) {
    val lang = LocalProjectLang.current
    val v = ProjectsCore.field(e, col.name)?.value
    val context = LocalContext.current
    val open = editing == key
    Column(Modifier.fillMaxWidth()) {
        Row(
            Modifier.fillMaxWidth().heightIn(min = 48.dp)
                .then(if (edit && !open) Modifier.clickable(role = Role.Button) {
                    when (col.type) {
                        "checkbox" -> c.setValue(e, col, v != true)
                        "date" -> {
                            val d = runCatching { LocalDate.parse(v?.toString()?.take(10)) }.getOrDefault(LocalDate.now())
                            DatePickerDialog(context, { _, y, m, day -> c.setValue(e, col, "%04d-%02d-%02d".format(y, m + 1, day)) },
                                d.year, d.monthValue - 1, d.dayOfMonth).show()
                        }
                        else -> c.edit(key)
                    }
                } else Modifier)
                .padding(horizontal = 16.dp, vertical = 10.dp),
            verticalAlignment = Alignment.CenterVertically
        ) {
            Kicker(col.name, Modifier.weight(0.4f).padding(end = 10.dp))
            Box(Modifier.weight(0.6f)) {
                if (col.type == "rating" && edit) Stars(v) { n -> c.setValue(e, col, if (n == ProjectsCore.asNumber(v)?.toInt()) "" else n) }
                else ValueText(ProjectsCore.shown(col, v, lang), maxLines = 3, style = MaterialTheme.typography.bodyLarge,
                    onLink = if (col.type == "url" || col.type == "phone") ({ l -> c.openLink(l) }) else null)
            }
        }
        if (open) Box(Modifier.padding(horizontal = 16.dp)) { ValueEditor(c, e, col, v) }
    }
}

@Composable
private fun Stars(v: Any?, onPick: (Int) -> Unit) {
    val n = ProjectsCore.asNumber(v)?.toInt() ?: 0
    Row {
        (1..5).forEach { i ->
            Box(Modifier.size(40.dp).clickable(role = Role.Button) { onPick(i) }, contentAlignment = Alignment.Center) {
                androidx.compose.material3.Icon(
                    if (i <= n) Icons.Filled.Star else Icons.Outlined.StarOutline, contentDescription = "$i of 5",
                    tint = if (i <= n) MaterialTheme.colorScheme.primary else MaterialTheme.colorScheme.outline, modifier = Modifier.size(24.dp)
                )
            }
        }
    }
}

@Composable
private fun ValueEditor(c: ProjectsController, e: Entry, col: Col, v: Any?) {
    Column(Modifier.padding(bottom = 12.dp)) {
        if (col.type == "select" && col.options.isNotEmpty()) {
            @OptIn(androidx.compose.foundation.layout.ExperimentalLayoutApi::class)
            FlowRow(horizontalArrangement = Arrangement.spacedBy(6.dp), verticalArrangement = Arrangement.spacedBy(6.dp)) {
                col.options.forEach { o -> Choice(o, selected = v?.toString() == o) { c.setValue(e, col, o) } }
                Choice("—", selected = ProjectsCore.isEmpty(v)) { c.setValue(e, col, "") }
            }
            ActButton(t("Cancel", "ביטול"), act = Act.TEXT) { c.edit(null) }
        } else {
            var draft by rememberSaveable(e.id, col.name) {
                mutableStateOf(if (ProjectsCore.isEmpty(v)) "" else v.let { if (it is Number) ProjectsCore.number(it.toDouble()).replace(",", "") else it.toString() })
            }
            val kb = when (col.type) {
                "money", "number", "rating" -> KeyboardOptions(keyboardType = KeyboardType.Decimal)
                "phone" -> KeyboardOptions(keyboardType = KeyboardType.Phone)
                "url" -> KeyboardOptions(keyboardType = KeyboardType.Uri)
                else -> KeyboardOptions.Default
            }
            InkField(draft, { draft = it }, Modifier.fillMaxWidth(), keyboard = kb, onDone = { c.setValue(e, col, draft) })
            Row(Modifier.padding(top = 6.dp), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                ActButton(t("Cancel", "ביטול"), act = Act.TEXT) { c.edit(null) }
                ActButton(t("Save", "שמירה"), act = Act.FILLED) { c.setValue(e, col, draft) }
            }
        }
    }
}

@Composable
private fun Files(c: ProjectsController, e: Entry, edit: Boolean, serverUrl: String, apiToken: String) {
    val lang = LocalProjectLang.current
    val uploading by c.uploading.collectAsState()
    val opening by c.opening.collectAsState()
    var note by rememberSaveable(e.id) { mutableStateOf("") }
    val picker = rememberLauncherForActivityResult(ActivityResultContracts.GetMultipleContents()) { uris ->
        if (uris.isNotEmpty()) { c.upload(e.id, uris, note); note = "" }
    }
    Block(t("Files", "קבצים") + if (e.files.isNotEmpty()) " · ${e.files.size}" else "") {
        if (e.files.isEmpty() && uploading == 0) Text(t("No files.", "אין קבצים."), style = MaterialTheme.typography.bodyMedium,
            color = MaterialTheme.colorScheme.onSurfaceVariant)
        Joined(e.files) { f -> FileRow(c, f, edit, opening == f.id, lang, serverUrl, apiToken) }
        if (uploading > 0) SubHead(t("Uploading…", "מעלה…"), Modifier.padding(vertical = 8.dp), color = MaterialTheme.colorScheme.primary)
        if (edit) Row(Modifier.padding(top = 10.dp), verticalAlignment = Alignment.CenterVertically) {
            InkField(note, { note = it.take(500) }, Modifier.weight(1f), placeholder = t("Note for the files (optional)", "הערה לקבצים (לא חובה)"))
            ActButton(t("Add files", "הוספת קבצים"), act = Act.TONAL, modifier = Modifier.padding(start = 8.dp)) { picker.launch("*/*") }
        }
    }
}

@Composable
private fun FileRow(c: ProjectsController, f: EntryFile, edit: Boolean, opening: Boolean, lang: Lang, serverUrl: String, apiToken: String) {
    val kind = ProjectsCore.fileKind(f.mime)
    var transcriptOpen by rememberSaveable(f.id) { mutableStateOf(false) }
    val context = LocalContext.current
    Column(Modifier.fillMaxWidth().padding(bottom = 6.dp)) {
        Row(Modifier.fillMaxWidth().heightIn(min = 56.dp).clickable(role = Role.Button) { c.openFile(f) }.padding(start = 16.dp, end = 4.dp, top = 6.dp),
            verticalAlignment = Alignment.CenterVertically) {
            Box(Modifier.width(42.dp)) {
                androidx.compose.material3.Icon(
                    when (kind) {
                        "image" -> Icons.Outlined.Image; "audio" -> Icons.Outlined.Audiotrack; "video" -> Icons.Outlined.Movie
                        "pdf" -> Icons.Outlined.PictureAsPdf; else -> Icons.AutoMirrored.Outlined.InsertDriveFile
                    },
                    contentDescription = null, tint = MaterialTheme.colorScheme.onSurfaceVariant, modifier = Modifier.size(22.dp)
                )
            }
            Column(Modifier.weight(1f)) {
                Text(f.name, style = MaterialTheme.typography.bodyMedium.byContent(), maxLines = 2, overflow = TextOverflow.Ellipsis)
                Kicker(listOfNotNull(
                    ProjectsCore.fileSize(f.size),
                    if (f.source == "whatsapp") "WhatsApp" else null,
                    if (opening) lang.t("Opening…", "פותח…") else null
                ).joinToString(" · "))
            }
            if (edit) androidx.compose.material3.IconButton(onClick = { c.askDeleteFile(f, lang) }) {
                androidx.compose.material3.Icon(Icons.Filled.Close, contentDescription = lang.t("Delete file", "מחיקת קובץ"),
                    tint = MaterialTheme.colorScheme.onSurfaceVariant, modifier = Modifier.size(20.dp))
            }
        }
        if (f.note.isNotBlank()) Text(f.note, style = MaterialTheme.typography.bodyMedium.byContent(),
            color = MaterialTheme.colorScheme.onSurfaceVariant, modifier = Modifier.padding(start = 58.dp, end = 16.dp))
        if (kind == "image") AsyncImage(
            model = serverImageRequest(context, f.url, serverUrl, apiToken),
            contentDescription = f.name,
            contentScale = ContentScale.FillWidth,
            modifier = Modifier.padding(start = 16.dp, end = 16.dp, top = 6.dp).fillMaxWidth().heightIn(max = 320.dp).clip(RoundedCornerShape(12.dp))
                .clickable { c.openFile(f) }
        )
        f.transcript?.takeIf { it.isNotBlank() }?.let { tr ->
            ActButton(if (transcriptOpen) lang.t("Hide the transcript", "הסתרת התמלול") else lang.t("Show the transcript", "הצגת התמלול"), act = Act.TEXT,
                modifier = Modifier.padding(start = 46.dp)) { transcriptOpen = !transcriptOpen }
            if (transcriptOpen) Text(tr, style = MaterialTheme.typography.bodyMedium.byContent(), modifier = Modifier.padding(start = 58.dp, end = 16.dp, top = 2.dp))
        }
    }
}

@Composable
private fun MoveMenu(c: ProjectsController, items: ProjectItems, e: Entry, modifier: Modifier) {
    var open by remember { mutableStateOf(false) }
    val lang = LocalProjectLang.current
    val current = items.sections.firstOrNull { it.id == e.sectionId }?.title ?: lang.t("No section", "ללא חלק")
    Box(modifier) {
        androidx.compose.material3.TextButton(onClick = { open = true }) {
            Text(lang.t("Section: ", "חלק: ") + current, style = MaterialTheme.typography.labelLarge.byContent(), maxLines = 1, overflow = TextOverflow.Ellipsis,
                modifier = Modifier.weight(1f, fill = false))
            androidx.compose.material3.Icon(Icons.Filled.ArrowDropDown, contentDescription = null)
        }
        DropdownMenu(open, onDismissRequest = { open = false }) {
            (listOf(null) + items.sections).forEach { s ->
                DropdownMenuItem(
                    text = { Text(s?.title ?: lang.t("No section", "ללא חלק"), style = MaterialTheme.typography.bodyLarge.byContent()) },
                    trailingIcon = if (s?.id == e.sectionId) ({ androidx.compose.material3.Icon(Icons.Filled.Check, contentDescription = "Current") }) else null,
                    onClick = { open = false; c.move(e, s?.id) }
                )
            }
        }
    }
}
