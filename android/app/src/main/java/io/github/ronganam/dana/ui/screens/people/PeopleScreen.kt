package io.github.ronganam.dana.ui.screens.people

import io.github.ronganam.dana.ui.components.ContentTitle
import io.github.ronganam.dana.ui.theme.circuitColors
import io.github.ronganam.dana.ui.theme.tabular
import androidx.compose.ui.semantics.selected
import androidx.compose.ui.semantics.semantics
import androidx.compose.foundation.lazy.itemsIndexed
import io.github.ronganam.dana.ui.components.arrive
import io.github.ronganam.dana.ui.theme.hues
import android.content.Intent
import androidx.activity.compose.BackHandler
import androidx.compose.foundation.ExperimentalFoundationApi
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.combinedClickable
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.LazyRow
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.BasicTextField
import androidx.compose.foundation.text.KeyboardActions
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.filled.ArrowBack
import androidx.compose.material.icons.filled.Call
import androidx.compose.material.icons.filled.Close
import androidx.compose.material.icons.filled.PushPin
import androidx.compose.material.icons.filled.Search
import androidx.compose.material.icons.filled.VisibilityOff
import androidx.compose.material.icons.outlined.PushPin
import androidx.compose.material3.*
import androidx.compose.material3.pulltorefresh.PullToRefreshBox
import androidx.compose.material3.pulltorefresh.PullToRefreshDefaults
import androidx.compose.material3.pulltorefresh.rememberPullToRefreshState
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.SolidColor
import androidx.compose.ui.input.nestedscroll.nestedScroll
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.LocalFocusManager
import androidx.compose.ui.text.input.ImeAction
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import io.github.ronganam.dana.data.models.Person
import io.github.ronganam.dana.ui.adaptive.Pane
import io.github.ronganam.dana.ui.adaptive.PaneRow
import io.github.ronganam.dana.ui.adaptive.WindowTier
import io.github.ronganam.dana.ui.adaptive.sidePaneWidth
import io.github.ronganam.dana.ui.adaptive.windowTier
import io.github.ronganam.dana.ui.components.circuit.PageHeader
import io.github.ronganam.dana.ui.screens.common.QuietEmptyState
import io.github.ronganam.dana.ui.theme.Space
import io.github.ronganam.dana.ui.theme.Warning
import io.github.ronganam.dana.ui.viewmodels.MainViewModel
import androidx.core.net.toUri

private val SORTS = listOf("recent" to "Recent", "drifting" to "Been a while", "name" to "A–Z")

/**
 * People Dana knows from calls and messages.
 * Cover screen: the list, a person opens full screen. Inner screen: list | person.
 */
@Composable
fun PeopleScreen(viewModel: MainViewModel, onBack: (() -> Unit)? = null) {
    val c = viewModel.peopleController
    val people by c.people.collectAsState()
    val loading by c.loading.collectAsState()
    val sort by c.sort.collectAsState()
    val query by c.query.collectAsState()
    val selectedId by c.selectedId.collectAsState()
    val detail by c.detail.collectAsState()
    val detailLoading by c.detailLoading.collectAsState()
    val briefRefreshing by c.briefRefreshing.collectAsState()
    val compact = windowTier() == WindowTier.COMPACT
    val context = LocalContext.current

    LaunchedEffect(Unit) { c.fetch() }
    // Opening the screen fresh on the inner display: show the first person instead of an empty half.
    LaunchedEffect(compact, people.isNotEmpty()) {
        if (!compact && selectedId == null) people.firstOrNull()?.let { c.select(it.id) }
    }

    val call: (String) -> Unit = { phone ->
        context.startActivity(Intent(Intent.ACTION_DIAL, "tel:+$phone".toUri()).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK))
    }
    val needCount = people.count { it.needsYou() }
    val kicker = buildList {
        if (people.isNotEmpty() && query.isBlank()) add("${people.size} people")
        if (needCount > 0 && query.isBlank()) add("$needCount need you")
    }.joinToString(" · ").ifBlank { null }

    val list: @Composable () -> Unit = {
        PeopleList(
            people = people, loading = loading, sort = sort, query = query,
            selectedId = if (compact) null else selectedId,
            onQuery = c::setQuery, onSort = c::setSort, onRefresh = c::fetch,
            onOpen = { c.select(it.id) },
            onPin = { c.setPinned(it, !it.pinned) },
            onCall = call,
            onHide = { c.hide(it.id) },
        )
    }
    val page: @Composable (Boolean) -> Unit = { withBack ->
        PersonPage(
            detail = detail, loading = detailLoading, briefRefreshing = briefRefreshing,
            onBack = if (withBack) ({ c.select(null) }) else null,
            onPin = { p -> c.setPinned(p, !p.pinned) },
            onRefreshBrief = c::refreshBrief,
            onAsk = { id -> viewModel.openContextChat("person", id) },
            onOpenCall = viewModel::openCall,
            onCall = call,
            onCompleteTask = { id -> viewModel.tasksController.updateTaskStatus(id, "completed"); selectedId?.let { c.reload(it) } },
            onSave = c::save,
            onHide = c::hide,
            onAcceptProposal = c::acceptProposal,
            onDismissProposal = c::dismissProposal,
            onRestoreProposal = c::restoreProposal,
        )
    }

    if (compact) {
        if (selectedId != null) {
            BackHandler { c.select(null) }
            page(true)
        } else Column(Modifier.fillMaxSize()) {
            PageHeader("People", onBack = onBack, supporting = kicker)
            list()
        }
    } else Column(Modifier.fillMaxSize()) {
        PageHeader("People", onBack = onBack, supporting = kicker)
        PaneRow(Modifier.weight(1f)) {
            Pane(width = sidePaneWidth(), tinted = true) { list() }
            Pane(divider = false) {
                if (selectedId == null) QuietEmptyState(title = "Pick someone.", message = "What's going on with them, what's open between you, and your history.")
                else page(false)
            }
        }
    }
}

/**
 * Unfolded People as the shell's panes (More → People takes over the place):
 * the list pane, under its page header (back to More).
 */
@Composable
fun PeopleListPane(viewModel: MainViewModel, onBack: (() -> Unit)?, markSelected: Boolean) {
    val c = viewModel.peopleController
    val people by c.people.collectAsState()
    val loading by c.loading.collectAsState()
    val sort by c.sort.collectAsState()
    val query by c.query.collectAsState()
    val selectedId by c.selectedId.collectAsState()
    val context = LocalContext.current
    val needCount = people.count { it.needsYou() }
    val kicker = buildList {
        if (people.isNotEmpty() && query.isBlank()) add("${people.size} people")
        if (needCount > 0 && query.isBlank()) add("$needCount need you")
    }.joinToString(" · ").ifBlank { null }
    Column(Modifier.fillMaxSize()) {
        PageHeader("People", onBack = onBack, supporting = kicker)
        PeopleList(
            people = people, loading = loading, sort = sort, query = query,
            selectedId = if (markSelected) selectedId else null,
            onQuery = c::setQuery, onSort = c::setSort, onRefresh = c::fetch,
            onOpen = { c.select(it.id) },
            onPin = { c.setPinned(it, !it.pinned) },
            onCall = { phone -> dial(context, phone) },
            onHide = { c.hide(it.id) },
        )
    }
}

/** The open person as the shell's stage ([onBack]: the cover's back to the list). */
@Composable
fun PersonPane(viewModel: MainViewModel, onBack: (() -> Unit)?) {
    val c = viewModel.peopleController
    val selectedId by c.selectedId.collectAsState()
    val detail by c.detail.collectAsState()
    val detailLoading by c.detailLoading.collectAsState()
    val briefRefreshing by c.briefRefreshing.collectAsState()
    val context = LocalContext.current
    if (selectedId == null) {
        io.github.ronganam.dana.ui.screens.common.EmptyNote("Pick someone to see what's going on with them.")
        return
    }
    PersonPage(
        detail = detail, loading = detailLoading, briefRefreshing = briefRefreshing,
        onBack = onBack,
        onPin = { p -> c.setPinned(p, !p.pinned) },
        onRefreshBrief = c::refreshBrief,
        onAsk = { id -> viewModel.openContextChat("person", id) },
        onOpenCall = viewModel::openCall,
        onCall = { phone -> dial(context, phone) },
        onCompleteTask = { id -> viewModel.tasksController.updateTaskStatus(id, "completed"); selectedId?.let { c.reload(it) } },
        onSave = c::save,
        onHide = c::hide,
        onAcceptProposal = c::acceptProposal,
        onDismissProposal = c::dismissProposal,
        onRestoreProposal = c::restoreProposal,
    )
}

private fun dial(context: android.content.Context, phone: String) {
    context.startActivity(Intent(Intent.ACTION_DIAL, "tel:+$phone".toUri()).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK))
}

// ---------------------------------------------------------------- list

@OptIn(ExperimentalMaterial3Api::class)
@Composable
private fun PeopleList(
    people: List<Person>, loading: Boolean, sort: String, query: String, selectedId: String?,
    onQuery: (String) -> Unit, onSort: (String) -> Unit, onRefresh: () -> Unit,
    onOpen: (Person) -> Unit, onPin: (Person) -> Unit, onCall: (String) -> Unit, onHide: (Person) -> Unit,
) {
    val searching = query.isNotBlank()
    val sections = remember(people, sort, searching) { sectionsFor(people, sort, searching) }
    val pinned = remember(people) { people.filter { it.pinned } }
    val showPinned = !searching && sort == "recent" && pinned.isNotEmpty()

    val pull = rememberPullToRefreshState()
    var pullRefreshing by remember { mutableStateOf(false) }
    LaunchedEffect(loading) { if (!loading) pullRefreshing = false }

    Column(Modifier.fillMaxSize()) {
        SearchField(query, onQuery, placeholder = if (people.isNotEmpty() && !searching) "Search ${people.size} people" else "Search people",
            modifier = Modifier.padding(horizontal = Space.screen).padding(top = Space.xs))
        io.github.ronganam.dana.ui.components.circuit.SegmentedTabs(
            segments = SORTS.map { io.github.ronganam.dana.ui.components.circuit.Segment(it.second) },
            selected = SORTS.indexOfFirst { it.first == sort },
            onPick = { onSort(SORTS[it].first) },
            modifier = Modifier.fillMaxWidth().padding(horizontal = Space.screen, vertical = Space.sm)
        )

        PullToRefreshBox(
        isRefreshing = pullRefreshing, onRefresh = { pullRefreshing = true; onRefresh() }, state = pull, modifier = Modifier.fillMaxSize(),
        indicator = {
            PullToRefreshDefaults.Indicator(
                state = pull, isRefreshing = pullRefreshing, modifier = Modifier.align(Alignment.TopCenter),
                containerColor = MaterialTheme.colorScheme.surfaceContainerHigh, color = MaterialTheme.colorScheme.primary
            )
        }
    ) {
            LazyColumn(Modifier.fillMaxSize(), contentPadding = PaddingValues(bottom = 24.dp)) {
                sections.forEach { s ->
                    item(key = "h-" + s.key) { SectionHeader(s.title, s.people.size, s.accent) }
                    itemsIndexed(s.people, key = { _, it -> s.key + it.id }) { i, p ->
                        val picked = p.id == selectedId
                        Box(
                            Modifier.arrive("people", i).padding(horizontal = Space.screen)
                                .padding(top = if (i == 0) 0.dp else io.github.ronganam.dana.ui.theme.Group.gap)
                                .clip(io.github.ronganam.dana.ui.components.circuit.groupItemShape(i, s.people.size))
                                .background(if (picked) hues.tint(MaterialTheme.colorScheme.primary) else MaterialTheme.colorScheme.surfaceContainerLow)
                        ) {
                            PersonRow(
                                p, selected = picked, showTags = s.accent || sort == "drifting",
                                onClick = { onOpen(p) }, onPin = { onPin(p) }, onCall = onCall, onHide = { onHide(p) },
                            )
                        }
                    }
                }
                if (people.isEmpty() && !loading) item {
                    QuietEmptyState(
                        title = if (searching) "No one by that name." else "No one yet.",
                        message = if (searching) "Try part of a name or a phone number." else "People show up here from your calls and WhatsApp messages."
                    )
                }
                if (people.isEmpty() && loading) item { io.github.ronganam.dana.ui.screens.common.LoadingLine() }
            }
        }
    }
}

@Composable
private fun SearchField(query: String, onQuery: (String) -> Unit, placeholder: String, modifier: Modifier = Modifier) {
    val focus = LocalFocusManager.current
    Row(
        modifier.fillMaxWidth().height(48.dp).clip(RoundedCornerShape(24.dp))
            .background(MaterialTheme.colorScheme.surfaceContainerHigh).padding(start = 12.dp, end = 4.dp),
        verticalAlignment = Alignment.CenterVertically
    ) {
        Icon(Icons.Filled.Search, null, Modifier.size(20.dp), tint = MaterialTheme.colorScheme.onSurfaceVariant)
        Spacer(Modifier.width(10.dp))
        Box(Modifier.weight(1f)) {
            if (query.isEmpty()) Text(placeholder, style = MaterialTheme.typography.bodyLarge, color = MaterialTheme.colorScheme.onSurfaceVariant, maxLines = 1)
            BasicTextField(
                value = query, onValueChange = onQuery, singleLine = true,
                textStyle = MaterialTheme.typography.bodyLarge.copy(color = MaterialTheme.colorScheme.onSurface, textDirection = androidx.compose.ui.text.style.TextDirection.Content),
                cursorBrush = SolidColor(MaterialTheme.colorScheme.primary),
                keyboardOptions = KeyboardOptions(imeAction = ImeAction.Search),
                keyboardActions = KeyboardActions(onSearch = { focus.clearFocus() }),
                modifier = Modifier.fillMaxWidth()
            )
        }
        if (query.isNotEmpty()) IconButton(onClick = { onQuery("") }) {
            Icon(Icons.Filled.Close, "Clear search", Modifier.size(18.dp), tint = MaterialTheme.colorScheme.onSurfaceVariant)
        }
    }
}

/** A section heading; "Needs you" ([warm]) is the only warm one. */
@Composable
private fun SectionHeader(title: String, count: Int, warm: Boolean) {
    io.github.ronganam.dana.ui.components.circuit.SectionHeader(
        title, Modifier.padding(start = Space.screen, end = Space.screen, top = Space.lg),
        meta = count.toString(),
        titleColor = if (warm) circuitColors.warm else Color.Unspecified,
        metaColor = if (warm) circuitColors.warm else Color.Unspecified
    )
}

@Composable
private fun PinnedFace(p: Person, selected: Boolean, onClick: () -> Unit) {
    Column(
        Modifier.width(64.dp).clip(RoundedCornerShape(12.dp)).clickable(onClick = onClick).padding(vertical = 6.dp),
        horizontalAlignment = Alignment.CenterHorizontally
    ) {
        PersonAvatar(p, size = 52.dp, ring = selected)
        Spacer(Modifier.height(6.dp))
        Text(firstName(p.name), style = MaterialTheme.typography.labelLarge, maxLines = 1, overflow = TextOverflow.Ellipsis,
            textAlign = TextAlign.Center, color = MaterialTheme.colorScheme.onSurface)
    }
}

/** One person on their section's tonal group: initials on the name's hue, the name, one supporting line, when you were last in touch. */
@OptIn(ExperimentalFoundationApi::class)
@Composable
private fun PersonRow(
    p: Person, selected: Boolean, showTags: Boolean,
    onClick: () -> Unit, onPin: () -> Unit, onCall: (String) -> Unit, onHide: () -> Unit,
    modifier: Modifier = Modifier,
) {
    var menu by remember { mutableStateOf(false) }
    val attention = showTags && p.attentionTags().isNotEmpty()
    Box(modifier) {
        Row(
            Modifier.fillMaxWidth()
                .heightIn(min = 72.dp)
                .combinedClickable(onClick = onClick, onLongClick = { menu = true }, onLongClickLabel = "More for ${p.name}")
                .semantics { this.selected = selected }
                .padding(horizontal = 16.dp, vertical = 12.dp),
            verticalAlignment = Alignment.CenterVertically
        ) {
            PersonAvatar(p, size = 40.dp)
            Spacer(Modifier.width(16.dp))
            ContentTitle(
                p.name, Modifier.weight(1f),
                supporting = p.rowLine(attention).ifBlank { null },
                // Warm only for why they need you.
                supportingColor = if (attention) circuitColors.warm else MaterialTheme.colorScheme.onSurfaceVariant
            )
            Text(shortWhen(p.stats.lastContactAt), style = MaterialTheme.typography.bodyMedium.tabular(),
                color = MaterialTheme.colorScheme.onSurfaceVariant, maxLines = 1, modifier = Modifier.padding(start = 8.dp))
        }
        DropdownMenu(expanded = menu, onDismissRequest = { menu = false }) {
            DropdownMenuItem(
                text = { Text(if (p.pinned) "Unpin" else "Pin to top") },
                leadingIcon = { Icon(if (p.pinned) Icons.Outlined.PushPin else Icons.Filled.PushPin, null) },
                onClick = { menu = false; onPin() })
            p.phones.firstOrNull()?.let { ph ->
                DropdownMenuItem(text = { Text("Call") }, leadingIcon = { Icon(Icons.Filled.Call, null) }, onClick = { menu = false; onCall(ph) })
            }
            DropdownMenuItem(text = { Text("Hide from People") }, leadingIcon = { Icon(Icons.Filled.VisibilityOff, null) }, onClick = { menu = false; onHide() })
        }
    }
}

@Composable
fun Tag(text: String, color: Color) {
    Text(
        text.replaceFirstChar { it.uppercaseChar() }, style = MaterialTheme.typography.labelMedium, color = hues.text(color), maxLines = 1,
        modifier = Modifier.clip(RoundedCornerShape(8.dp)).background(hues.tint(color)).padding(horizontal = 8.dp, vertical = 2.dp)
    )
}
