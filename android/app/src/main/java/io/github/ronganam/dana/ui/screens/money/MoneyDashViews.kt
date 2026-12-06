package io.github.ronganam.dana.ui.screens.money

import io.github.ronganam.dana.ui.components.flashOnChange
import io.github.ronganam.dana.ui.theme.hues
import androidx.compose.ui.draw.clip
import io.github.ronganam.dana.ui.components.skeleton
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextDecoration
import androidx.compose.ui.text.style.TextDirection
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import io.github.ronganam.dana.data.money.MoneyDashText
import androidx.compose.material3.SegmentedButton
import androidx.compose.material3.SegmentedButtonDefaults
import androidx.compose.material3.SingleChoiceSegmentedButtonRow
import androidx.compose.ui.layout.layout
import androidx.compose.ui.semantics.heading
import androidx.compose.ui.semantics.semantics
import io.github.ronganam.dana.ui.screens.common.isolatedParts
import io.github.ronganam.dana.ui.screens.money.charts.MoneyPalette
import io.github.ronganam.dana.ui.viewmodels.MoneyController
import io.github.ronganam.dana.ui.viewmodels.MoneyDashState
import io.github.ronganam.dana.ui.viewmodels.MoneyView
import kotlinx.serialization.json.JsonObject

// The dashboard views. Each fills the space it gets, scrolls itself, and lays
// out in columns from the width it is given (two from 600dp: the unfolded
// stage; one on the cover and the unfolded portrait stage).

@Composable
fun MoneyOverview(money: MoneyController, wide: Boolean, modifier: Modifier = Modifier) =
    DashView(money, MoneyView.OVERVIEW, wide, modifier) { OverviewView(it) }

@Composable
fun MoneySpending(money: MoneyController, wide: Boolean, modifier: Modifier = Modifier) =
    DashView(money, MoneyView.SPENDING, wide, modifier) { SpendingView(it) }

@Composable
fun MoneyCashflow(money: MoneyController, wide: Boolean, modifier: Modifier = Modifier) =
    DashView(money, MoneyView.CASHFLOW, wide, modifier) { CashflowView(it) }

@Composable
fun MoneyInvestments(money: MoneyController, wide: Boolean, modifier: Modifier = Modifier) =
    DashView(money, MoneyView.INVESTMENTS, wide, modifier) { InvestmentsView(it) }

@Composable
fun MoneyMeals(money: MoneyController, wide: Boolean, modifier: Modifier = Modifier) =
    DashView(money, MoneyView.MEALS, wide, modifier) { MealsView(it) }

/** What a view draws from: the controller, its payloads for the month and the width it has. */
class Dash(
    val money: MoneyController,
    val data: Map<String, MoneyDashState.Loaded>,
    val month: String,
    /** Two columns (≥ 600dp). */
    val twoCols: Boolean,
    /** Under 480dp: tighter chart paddings. */
    val narrow: Boolean
) {
    val dash: MoneyDashState get() = money.dash
    val today = MoneyDashText.today()
    val current: Boolean get() = month == io.github.ronganam.dana.data.money.MoneyText.thisMonth()

    fun got(name: String): JsonObject? = dash.got(data, name, month)

    /** A payload parsed, null while it loads (or if it can't be read). */
    fun <T> parsed(name: String, parse: (JsonObject) -> T): T? = got(name)?.let { runCatching { parse(it) }.getOrNull() }

    /** "Cal ••8763" for an account id, from the logins. */
    fun accountName(id: String?): String {
        id ?: return ""
        val sources = money.sources.value ?: return ""
        for (s in sources) for (a in s.accounts) if (a.id == id) return MoneyDashText.accountName(a.label, a.number, a.kind, s.companyName)
        return ""
    }
}

/** Loads the view's payloads (on view, month, revision and horizon) and gives it the width it has. */
@Composable
private fun DashView(money: MoneyController, view: MoneyView, wide: Boolean, modifier: Modifier, content: @Composable (Dash) -> Unit) {
    val data by money.dash.data.collectAsState()
    val month by money.month.collectAsState()
    val revision by money.revision.collectAsState()
    val horizon by money.dash.horizon.collectAsState()
    money.sources.collectAsState()
    LaunchedEffect(view, month, revision, horizon) { money.dash.load(view, month) }
    BoxWithConstraints(modifier.fillMaxSize()) {
        val d = Dash(money, data, month, twoCols = wide && maxWidth >= 600.dp, narrow = maxWidth < 480.dp)
        Column(
            Modifier
                .fillMaxSize()
                .verticalScroll(rememberScrollState())
                .padding(horizontal = 16.dp)
                .padding(top = 12.dp, bottom = 40.dp)
        ) { content(d) }
    }
}

// ------------------------------------------------------------------ layout

/**
 * Sections in one column (their order as given) or two ([twoCols]: each
 * section in its column, in order), like the web's `mny-cols` with `o1…o5`.
 */
@Composable
fun DashSections(twoCols: Boolean, sections: List<Pair<Int, @Composable () -> Unit>>) {
    if (twoCols) {
        Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(24.dp)) {
            for (col in 0..1) {
                Column(Modifier.weight(1f), verticalArrangement = Arrangement.spacedBy(28.dp)) {
                    sections.filter { it.first == col }.forEach { it.second() }
                }
            }
        }
    } else {
        Column(Modifier.fillMaxWidth(), verticalArrangement = Arrangement.spacedBy(28.dp)) { sections.forEach { it.second() } }
    }
}

/** The inner padding of a section's group: rows and blocks inside it sit this far from its sides. */
internal val GroupPad = 16.dp

/**
 * A section (docs/design.md §3): its title (18sp) with what sits at its end
 * (a total, a hint, a switch), then one tonal group holding the content.
 * Rows inside are joined: [Rule] between them is a 2dp gap of the canvas
 * across the group's whole width.
 */
@Composable
fun DashSection(
    title: String,
    modifier: Modifier = Modifier,
    trailing: (@Composable RowScope.() -> Unit)? = null,
    content: @Composable ColumnScope.() -> Unit
) {
    Column(modifier.fillMaxWidth()) {
        SectionTitle(title, trailing)
        DashGroup(content = content)
    }
}

/** A section's title row (18sp, a heading) with what sits at its end. */
@Composable
fun SectionTitle(title: String, trailing: (@Composable RowScope.() -> Unit)? = null) {
    Row(Modifier.fillMaxWidth().heightIn(min = 40.dp).padding(bottom = 8.dp), verticalAlignment = Alignment.CenterVertically) {
        Text(
            title,
            style = MaterialTheme.typography.titleMedium.copy(fontSize = 18.sp, lineHeight = 24.sp, fontWeight = FontWeight.SemiBold),
            color = MaterialTheme.colorScheme.onSurface,
            maxLines = 1,
            overflow = TextOverflow.Ellipsis,
            modifier = Modifier.weight(1f, fill = false).padding(start = 4.dp, end = 12.dp).semantics { heading() }
        )
        Spacer(Modifier.weight(1f))
        trailing?.invoke(this)
    }
}

/** A tonal group without a title (24dp corners, the surface colour, [GroupPad] inside). */
@Composable
fun DashGroup(modifier: Modifier = Modifier, color: Color = Color.Unspecified, content: @Composable ColumnScope.() -> Unit) {
    Column(
        modifier
            .fillMaxWidth()
            .clip(RoundedCornerShape(io.github.ronganam.dana.ui.theme.Group.outer))
            .background(if (color == Color.Unspecified) MaterialTheme.colorScheme.surfaceContainerLow else color)
            .padding(horizontal = GroupPad),
        content = content
    )
}

/**
 * Between two joined rows of a group: a 2dp gap of the canvas, reaching the
 * group's edges through its [GroupPad] (so the rows read as joined tiles).
 */
@Composable
internal fun Rule(modifier: Modifier = Modifier) {
    val canvas = MaterialTheme.colorScheme.background
    Box(
        modifier
            .layout { m, c ->
                val pad = GroupPad.roundToPx()
                val w = c.maxWidth + pad * 2
                val p = m.measure(c.copy(minWidth = w, maxWidth = w))
                layout(c.maxWidth, p.height) { p.place(-pad, 0) }
            }
            .height(io.github.ronganam.dana.ui.theme.Group.gap)
            .background(canvas)
    )
}

/** A muted hint at a section's end ("Next 45 days"). */
@Composable
fun Hint(text: String) = Text(
    text.replaceFirstChar { it.uppercaseChar() },
    style = MaterialTheme.typography.bodyMedium,
    color = MaterialTheme.colorScheme.onSurfaceVariant,
    maxLines = 1,
    overflow = TextOverflow.Ellipsis
)

/** A total at a section's end ("₪4,786 / month"). */
@Composable
fun HeadNum(text: String, per: String? = null) {
    Row(verticalAlignment = Alignment.Bottom) {
        Amount(text, MaterialTheme.typography.titleMedium.copy(fontWeight = FontWeight.SemiBold))
        per?.let { Text(" $it", style = MaterialTheme.typography.bodyMedium, color = MaterialTheme.colorScheme.onSurfaceVariant) }
    }
}

/** A choice of a few options (Everyday / Everything, 3 / 6 / 12 months): an M3 segmented button row. */
@Composable
fun <T> DashSwitch(options: List<Pair<T, String>>, selected: T, onPick: (T) -> Unit) {
    SingleChoiceSegmentedButtonRow {
        options.forEachIndexed { i, (v, label) ->
            SegmentedButton(
                selected = v == selected,
                onClick = { onPick(v) },
                shape = SegmentedButtonDefaults.itemShape(i, options.size),
                icon = {},
                colors = SegmentedButtonDefaults.colors(
                    activeContainerColor = MaterialTheme.colorScheme.secondaryContainer,
                    inactiveContainerColor = Color.Transparent
                )
            ) { Text(label, maxLines = 1, style = MaterialTheme.typography.labelLarge) }
        }
    }
}

/** A line of muted text under a chart or in a group. */
@Composable
fun Note(text: String, modifier: Modifier = Modifier) {
    Text(
        text, modifier.padding(top = 8.dp, bottom = 12.dp),
        style = MaterialTheme.typography.bodyMedium.copy(textDirection = TextDirection.Content),
        color = MaterialTheme.colorScheme.onSurfaceVariant
    )
}

/** "Nothing far from usual." — the empty line of a section. */
@Composable
fun Empty(text: String) {
    Text(
        text, Modifier.padding(vertical = 16.dp),
        style = MaterialTheme.typography.bodyMedium.copy(textDirection = TextDirection.Content),
        color = MaterialTheme.colorScheme.onSurfaceVariant
    )
}

/** Money text, always left to right with tabular figures. */
@Composable
fun Amount(text: String, style: TextStyle = MaterialTheme.typography.bodyMedium, color: Color = Color.Unspecified, modifier: Modifier = Modifier) {
    Text(
        text, modifier,
        style = style.copy(textDirection = TextDirection.Ltr, fontFeatureSettings = "tnum", textAlign = androidx.compose.ui.text.style.TextAlign.End),
        color = if (color == Color.Unspecified) MaterialTheme.colorScheme.onSurface else color,
        maxLines = 1
    )
}

/** A name that may be Hebrew (a merchant, a place): laid out in its own direction. */
@Composable
fun Name(
    text: String,
    modifier: Modifier = Modifier,
    style: TextStyle = MaterialTheme.typography.titleMedium,
    color: Color = Color.Unspecified,
    maxLines: Int = 1,
    strike: Boolean = false
) {
    Text(
        text, modifier,
        style = style.copy(textDirection = TextDirection.Content, textDecoration = if (strike) TextDecoration.LineThrough else null),
        color = if (color == Color.Unspecified) MaterialTheme.colorScheme.onSurface else color,
        maxLines = maxLines,
        overflow = TextOverflow.Ellipsis
    )
}

/** A row's supporting line of " · " parts, each kept in its order whatever its script. */
@Composable
fun Meta(text: String, modifier: Modifier = Modifier, color: Color = Color.Unspecified, maxLines: Int = 2) {
    Text(
        if (MoneyDashText.hasHebrew(text)) isolatedParts(text) else text, modifier,
        style = MaterialTheme.typography.bodyMedium,
        color = if (color == Color.Unspecified) MaterialTheme.colorScheme.onSurfaceVariant else color,
        maxLines = maxLines,
        overflow = TextOverflow.Ellipsis
    )
}

/** A server sentence that may hold Hebrew runs (an insight): isolated runs in an English line. */
@Composable
fun Sentence(text: String, style: TextStyle, color: Color = Color.Unspecified, modifier: Modifier = Modifier) {
    Text(
        MoneyDashText.isolateHebrew(text), modifier,
        style = style.copy(textDirection = TextDirection.Ltr),
        color = if (color == Color.Unspecified) MaterialTheme.colorScheme.onSurface else color
    )
}

/** A joined row of a section's group (tappable when [onClick] is given), the gap to the next under it. */
@Composable
fun DashRow(onClick: (() -> Unit)? = null, modifier: Modifier = Modifier, content: @Composable RowScope.() -> Unit) {
    Row(
        modifier
            .fillMaxWidth()
            .then(if (onClick != null) Modifier.clickable(role = Role.Button, onClick = onClick) else Modifier)
            .heightIn(min = 56.dp)
            .padding(vertical = 10.dp),
        verticalAlignment = Alignment.CenterVertically,
        content = content
    )
    Rule()
}

// ------------------------------------------------------------------ facts

/** One fact of a view's summary: its name, the number, a strong line, a muted line. */
data class TileData(
    val label: String,
    val value: String,
    val per: String? = null,
    val tone: Color? = null,
    val strong: String? = null,
    val strongTone: Color? = null,
    val sub: String? = null,
    val onClick: (() -> Unit)? = null
)

/**
 * A view's facts as joined rows of one group (never a wall of stat tiles):
 * the name and its line at the start, the number at the end. Two groups
 * side by side when [fourAcross] (a wide stage).
 */
@Composable
fun Tiles(tiles: List<TileData>, fourAcross: Boolean) {
    val groups = if (fourAcross) tiles.chunked((tiles.size + 1) / 2) else listOf(tiles)
    Row(Modifier.fillMaxWidth().padding(bottom = 28.dp), horizontalArrangement = Arrangement.spacedBy(24.dp)) {
        groups.forEach { g ->
            DashGroup(Modifier.weight(1f)) { g.forEach { FactRow(it) } }
        }
    }
}

@Composable
private fun FactRow(t: TileData) {
    Row(
        Modifier
            .fillMaxWidth()
            // A value that just changed (a sync landed) glows briefly, then settles.
            .flashOnChange(t.value, hues.tint(MaterialTheme.colorScheme.primary))
            .then(if (t.onClick != null) Modifier.clickable(role = Role.Button, onClick = t.onClick) else Modifier)
            .heightIn(min = 64.dp)
            .padding(vertical = 12.dp),
        verticalAlignment = Alignment.CenterVertically
    ) {
        Column(Modifier.weight(1f).padding(end = 12.dp)) {
            Text(t.label, style = MaterialTheme.typography.titleMedium, color = MaterialTheme.colorScheme.onSurface)
            val line = listOfNotNull(t.strong?.takeIf { it.isNotBlank() }, t.sub?.takeIf { it.isNotBlank() }).joinToString(" · ")
            if (line.isNotEmpty()) Text(line, style = MaterialTheme.typography.bodyMedium, color = t.strongTone ?: MaterialTheme.colorScheme.onSurfaceVariant, modifier = Modifier.padding(top = 2.dp))
        }
        Row(verticalAlignment = Alignment.Bottom) {
            Amount(t.value, MaterialTheme.typography.titleLarge.copy(fontWeight = FontWeight.SemiBold), t.tone ?: Color.Unspecified)
            t.per?.let {
                Text(" $it", style = MaterialTheme.typography.bodyMedium, color = MaterialTheme.colorScheme.onSurfaceVariant, maxLines = 1, softWrap = false, modifier = Modifier.padding(bottom = 2.dp))
            }
        }
    }
    Rule()
}

// ------------------------------------------------------------------ skeletons

/** A block standing in for what loads: one shimmer sweep across it, then still (no endless pulse). */
@Composable
fun Skel(height: Dp, modifier: Modifier = Modifier, width: Float = 1f) {
    Box(
        modifier
            .fillMaxWidth(width)
            .height(height)
            .clip(RoundedCornerShape(6.dp))
            .skeleton()
    )
}

@Composable
fun SkelRows(n: Int) {
    Column(Modifier.fillMaxWidth().padding(top = 10.dp), verticalArrangement = Arrangement.spacedBy(14.dp)) {
        repeat(n) { i -> Skel(16.dp, width = if (i % 2 == 0) 0.9f else 0.7f) }
    }
}

@Composable
fun SkelChart(height: Dp = 180.dp) = Skel(height, Modifier.padding(top = 12.dp))

@Composable
fun SkelTiles(fourAcross: Boolean) {
    Column(Modifier.padding(bottom = 28.dp), verticalArrangement = Arrangement.spacedBy(2.dp)) {
        repeat(if (fourAcross) 2 else 4) { Skel(64.dp) }
    }
}

// ------------------------------------------------------------------ colours

@Composable
fun goodColor(): Color = io.github.ronganam.dana.ui.theme.hues.text(io.github.ronganam.dana.ui.theme.Hue.SAGE)

@Composable
fun badColor(): Color = io.github.ronganam.dana.ui.theme.hues.text(io.github.ronganam.dana.ui.theme.Hue.ROSE)

/** A small open / closed chevron drawn in the muted ink. */
@Composable
fun Chevron(open: Boolean) {
    val c = MaterialTheme.colorScheme.onSurfaceVariant
    androidx.compose.foundation.Canvas(Modifier.size(12.dp, 8.dp)) {
        val w = size.width; val h = size.height; val sw = 1.6.dp.toPx()
        val (y0, y1) = if (open) h to 0f else 0f to h
        drawLine(c, androidx.compose.ui.geometry.Offset(0f, y0), androidx.compose.ui.geometry.Offset(w / 2, y1), sw, androidx.compose.ui.graphics.StrokeCap.Round)
        drawLine(c, androidx.compose.ui.geometry.Offset(w / 2, y1), androidx.compose.ui.geometry.Offset(w, y0), sw, androidx.compose.ui.graphics.StrokeCap.Round)
    }
}
