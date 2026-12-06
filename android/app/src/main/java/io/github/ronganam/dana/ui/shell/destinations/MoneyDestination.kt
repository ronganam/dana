package io.github.ronganam.dana.ui.shell.destinations

import androidx.compose.material.icons.automirrored.outlined.ReceiptLong
import androidx.compose.material.icons.automirrored.outlined.TrendingUp
import androidx.compose.material.icons.outlined.AccountBalance
import androidx.compose.material.icons.outlined.Dashboard
import androidx.compose.material.icons.outlined.DonutLarge
import androidx.compose.material.icons.outlined.Restaurant
import androidx.compose.material.icons.outlined.Savings
import androidx.compose.material.icons.outlined.SwapVert
import androidx.compose.ui.semantics.role
import androidx.compose.ui.semantics.selected
import androidx.compose.ui.semantics.semantics

import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.drawBehind
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import io.github.ronganam.dana.data.money.MoneyText
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.filled.KeyboardArrowLeft
import androidx.compose.material.icons.automirrored.filled.KeyboardArrowRight
import io.github.ronganam.dana.ui.components.circuit.HeaderAction
import io.github.ronganam.dana.ui.components.circuit.LocalPageBack
import io.github.ronganam.dana.ui.components.circuit.PageHeader
import androidx.compose.foundation.selection.selectable
import androidx.compose.foundation.selection.selectableGroup
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.PrimaryScrollableTabRow
import androidx.compose.material3.Tab
import androidx.compose.ui.draw.clip
import androidx.compose.ui.text.style.TextAlign
import io.github.ronganam.dana.ui.screens.money.*
import io.github.ronganam.dana.ui.shell.Destination
import io.github.ronganam.dana.ui.shell.LocalShellLayout
import io.github.ronganam.dana.ui.shell.ShellLayout
import io.github.ronganam.dana.ui.shell.edgeRule
import io.github.ronganam.dana.ui.viewmodels.MainViewModel
import io.github.ronganam.dana.ui.viewmodels.MoneyController
import io.github.ronganam.dana.ui.viewmodels.MoneyDetail
import io.github.ronganam.dana.ui.viewmodels.MoneyView
import io.github.ronganam.dana.ui.viewmodels.Place
import io.github.ronganam.dana.ui.viewmodels.ScreenRef

/**
 * Money (More → Money; server docs/money.md → Money tab). It takes over More
 * and is [Destination.wide]: unfolded, the side pane holds the header, the
 * month switcher, "Synced …", the banners and the views as rows; the stage
 * (≈ 800dp in landscape) holds the view, with a transaction or saving item
 * as a pane beside it when there is room, else over it. On the cover one
 * column: the header, the banners, the views as a sideways strip and the
 * view; an open item is full screen and Back closes it.
 */
@Composable
fun rememberMoneyDestination(viewModel: MainViewModel): Destination {
    val money = viewModel.moneyController
    val shell = viewModel.shellController
    val detail by money.detail.collectAsState()
    val stacked = LocalShellLayout.current == ShellLayout.STACKED

    SideEffect {
        money.ask = { shell.openThread(it) }
        money.openWatch = { watchId ->
            viewModel.watchingController.open(watchId)
            shell.openRoute("watches")
        }
        money.openEvidence = { type, id, title ->
            when (type) {
                "call" -> viewModel.openCall(id)
                "notification" -> viewModel.openNotification(id)
                "entry" -> viewModel.openEntry(id, title)
            }
        }
    }
    // Follow the server while Money is on screen.
    LaunchedEffect(money) { money.live() }
    // An open item is what Dana sees with the next message.
    LaunchedEffect(detail) {
        shell.setPlaceRef(
            when (val d = detail) {
                is MoneyDetail.Transaction -> ScreenRef("transaction", d.id, d.title)
                is MoneyDetail.Saving -> ScreenRef("saving", d.key, d.title)
                null -> null
            }
        )
    }
    DisposableEffect(money) { onDispose { shell.setPlaceRef(null) } }

    return Destination(
        place = Place.MORE,
        picked = stacked && detail != null,
        onBack = { money.closeDetail() },
        list = { if (stacked) MoneyCover(money) else MoneySide(money) },
        stage = if (stacked) {
            { detail?.let { MoneyDetailPane(money, it, onClose = { money.closeDetail() }) } }
        } else {
            { MoneyStage(money) }
        },
        title = "Money",
        wide = true
    )
}

/** The cover screen: the header (with the month at its end), banners, the views as tabs, the view. */
@Composable
private fun MoneyCover(money: MoneyController) {
    val view by money.view.collectAsState()
    val sources by money.sources.collectAsState()
    Column(Modifier.fillMaxSize()) {
        MoneyHeader(money, monthInHeader = true)
        MoneyBanners(money, Modifier.padding(horizontal = 16.dp))
        ViewTabs(money.availableViews(sources), view) { money.select(it) }
        Box(Modifier.weight(1f).fillMaxWidth()) { ViewContent(money, view, wide = false) }
    }
}

/**
 * Unfolded side pane: the header, the month (one fixed row for every view;
 * views that aren't by month say so there), the banners, then the views as
 * selectable rows (sentence case, the picked one on an accent tint with a 3dp
 * bar at its start).
 */
@Composable
private fun MoneySide(money: MoneyController) {
    val view by money.view.collectAsState()
    val sources by money.sources.collectAsState()
    val c = io.github.ronganam.dana.ui.theme.circuitColors
    Column(Modifier.fillMaxSize().verticalScroll(rememberScrollState()).padding(bottom = 12.dp)) {
        MoneyHeader(money, monthInHeader = false)
        MoneyBanners(money, Modifier.padding(horizontal = 16.dp, vertical = 6.dp))
        Column(Modifier.padding(start = 12.dp, end = 12.dp, top = 12.dp)) {
            io.github.ronganam.dana.ui.components.circuit.SectionHeader("Views")
            Spacer(Modifier.height(4.dp))
            io.github.ronganam.dana.ui.components.circuit.GroupedSection(Modifier.selectableGroup()) {
                money.availableViews(sources).forEach { v ->
                    item(key = v) {
                        io.github.ronganam.dana.ui.screens.now.NowRowLayout(
                            title = v.label,
                            leading = { io.github.ronganam.dana.ui.screens.now.IconCircle(v.icon(), c.accent) },
                            selected = v == view,
                            modifier = Modifier.semantics { selected = v == view; role = Role.Tab },
                            onClick = { money.select(v) }
                        )
                    }
                }
            }
        }
    }
}

/** A view's icon in the side pane's rows. */
private fun MoneyView.icon(): androidx.compose.ui.graphics.vector.ImageVector = when (this) {
    MoneyView.OVERVIEW -> Icons.Outlined.Dashboard
    MoneyView.SPENDING -> Icons.Outlined.DonutLarge
    MoneyView.CASHFLOW -> Icons.Outlined.SwapVert
    MoneyView.SAVE -> Icons.Outlined.Savings
    MoneyView.INVESTMENTS -> Icons.AutoMirrored.Outlined.TrendingUp
    MoneyView.MEALS -> Icons.Outlined.Restaurant
    MoneyView.TRANSACTIONS -> Icons.AutoMirrored.Outlined.ReceiptLong
    MoneyView.ACCOUNTS -> Icons.Outlined.AccountBalance
}

/**
 * The page header (back to More, "Money", "Synced 2 h ago" under it) and the
 * month switcher: on the cover at the header's end ([monthInHeader]), so it
 * sits in the same place on every view and nothing moves when it hides on a
 * view that isn't by month; unfolded, a fixed row under the header.
 */
@Composable
private fun MoneyHeader(money: MoneyController, monthInHeader: Boolean) {
    val view by money.view.collectAsState()
    val month by money.month.collectAsState()
    val sources by money.sources.collectAsState()
    val syncing = sources?.any { it.busy } == true
    val lastOk = sources?.mapNotNull { it.lastOkAt }?.maxOrNull()
    val synced = when {
        sources.isNullOrEmpty() -> null
        syncing -> "Syncing…"
        else -> "Synced " + MoneyText.ago(lastOk)
    }
    PageHeader(
        "Money", onBack = LocalPageBack.current, supporting = synced,
        actions = if (monthInHeader && view.monthly) ({ MonthSwitcher(month, onShift = { money.shiftMonth(it) }) }) else null
    )
    if (!monthInHeader) Box(Modifier.padding(start = 4.dp, end = 4.dp).heightIn(min = 48.dp), contentAlignment = Alignment.CenterStart) {
        if (view.monthly) MonthSwitcher(month, onShift = { money.shiftMonth(it) })
        else Text(
            "Not by month", style = MaterialTheme.typography.bodyMedium, color = MaterialTheme.colorScheme.onSurfaceVariant,
            modifier = Modifier.padding(horizontal = 12.dp)
        )
    }
}

/** "‹ Nov ›": two labelled 48dp arrows around the month; the next month only up to the current one. */
@Composable
private fun MonthSwitcher(month: String, onShift: (Int) -> Unit, modifier: Modifier = Modifier) {
    val current = MoneyText.thisMonth()
    val thisYear = month.take(4) == current.take(4)
    Row(modifier, verticalAlignment = Alignment.CenterVertically) {
        HeaderAction(Icons.AutoMirrored.Filled.KeyboardArrowLeft, "Previous month", onClick = { onShift(-1) })
        Text(
            MoneyText.monthLabel(month, short = true).let { if (thisYear) it.substringBefore(' ') else it },
            style = MaterialTheme.typography.titleMedium.copy(fontFeatureSettings = "tnum"),
            textAlign = TextAlign.Center,
            modifier = Modifier.widthIn(min = 44.dp)
        )
        HeaderAction(Icons.AutoMirrored.Filled.KeyboardArrowRight, "Next month", onClick = { onShift(1) }, enabled = month < current)
    }
}

/** The views as a connected button group (the cover), like the Inbox's views. */
@Composable
private fun ViewTabs(views: List<MoneyView>, current: MoneyView, onPick: (MoneyView) -> Unit) {
    io.github.ronganam.dana.ui.components.circuit.SegmentedTabs(
        segments = views.map { io.github.ronganam.dana.ui.components.circuit.Segment(it.label) },
        selected = views.indexOf(current).coerceAtLeast(0),
        onPick = { onPick(views[it]) },
        modifier = Modifier.fillMaxWidth().padding(horizontal = 16.dp, vertical = 8.dp)
    )
}

/** Unfolded stage: the view, and the open item beside it (≥ 760dp) or over it. */
@Composable
private fun MoneyStage(money: MoneyController) {
    val view by money.view.collectAsState()
    val detail by money.detail.collectAsState()
    BoxWithConstraints(Modifier.fillMaxSize()) {
        val width = maxWidth
        val side = width >= 760.dp
        val d = detail
        when {
            d == null -> ViewContent(money, view, wide = true)
            side -> Row(Modifier.fillMaxSize()) {
                Box(Modifier.weight(1f).fillMaxHeight()) { ViewContent(money, view, wide = width - 380.dp >= 560.dp) }
                Box(
                    Modifier.width(380.dp).fillMaxHeight()
                        .background(MaterialTheme.colorScheme.surfaceContainerLow).edgeRule(start = true)
                ) { MoneyDetailPane(money, d, onClose = { money.closeDetail() }) }
            }
            else -> MoneyDetailPane(money, d, onClose = { money.closeDetail() })
        }
    }
}

@Composable
private fun ViewContent(money: MoneyController, view: MoneyView, wide: Boolean) {
    val error by money.loadError.collectAsState()
    val e = error
    if (e != null && view != MoneyView.ACCOUNTS) {
        io.github.ronganam.dana.ui.screens.common.EmptyNote(
            "Money couldn't load.", supporting = e, error = true, actionLabel = "Try again", onAction = { money.refresh() }
        )
    } else when (view) {
        MoneyView.OVERVIEW -> MoneyOverview(money, wide)
        MoneyView.SPENDING -> MoneySpending(money, wide)
        MoneyView.CASHFLOW -> MoneyCashflow(money, wide)
        MoneyView.SAVE -> MoneySave(money, wide)
        MoneyView.INVESTMENTS -> MoneyInvestments(money, wide)
        MoneyView.MEALS -> MoneyMeals(money, wide)
        MoneyView.TRANSACTIONS -> MoneyTransactions(money, wide)
        MoneyView.ACCOUNTS -> MoneyAccounts(money, wide)
    }
}
