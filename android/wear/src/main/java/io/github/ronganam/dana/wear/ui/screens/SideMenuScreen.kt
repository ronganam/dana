package io.github.ronganam.dana.wear.ui.screens

import android.content.Intent
import androidx.compose.foundation.layout.*
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.filled.Chat
import androidx.compose.material.icons.automirrored.filled.List
import androidx.compose.material.icons.filled.Add
import androidx.compose.material.icons.filled.Notifications
import androidx.compose.material.icons.filled.PlayArrow
import androidx.compose.material.icons.filled.Settings
import androidx.compose.material.icons.filled.ShoppingCart
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.res.pluralStringResource
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.unit.dp
import androidx.wear.compose.foundation.ExperimentalWearFoundationApi
import androidx.wear.compose.foundation.lazy.ScalingLazyColumn
import androidx.wear.compose.foundation.lazy.rememberScalingLazyListState
import androidx.wear.compose.material.*
import io.github.ronganam.dana.wear.R
import androidx.compose.material.icons.filled.CheckCircle
import androidx.compose.material.icons.filled.DateRange
import io.github.ronganam.dana.wear.cards.SnapshotStore
import io.github.ronganam.dana.wear.day.DayActivity
import io.github.ronganam.dana.wear.face.FaceModel
import io.github.ronganam.dana.wear.tasks.TasksActivity
import java.time.ZoneId
import io.github.ronganam.dana.wear.live.LiveActivity
import io.github.ronganam.dana.wear.live.WaitingModel
import io.github.ronganam.dana.wear.live.WatchWaiting
import io.github.ronganam.dana.wear.shopping.ShoppingActivity
import io.github.ronganam.dana.wear.ui.WearViewModel
import io.github.ronganam.dana.wear.ui.components.MenuRow
import io.github.ronganam.dana.wear.ui.components.ScreenHeader
import io.github.ronganam.dana.wear.ui.components.rotaryScroll
import io.github.ronganam.dana.wear.ui.theme.DanaInsets
import io.github.ronganam.dana.wear.ui.theme.DanaWear

/**
 * The menu beside the main screen: what waits on you (warm) and what is live while there is any, then the places by
 * how often a wrist needs them: Today, Reminders, Shopping, the conversations and the thread, Settings. Rows in tonal pills with the accent icon; colour only where something needs you.
 */
@OptIn(ExperimentalWearFoundationApi::class)
@Composable
fun SideMenuScreen(
    viewModel: WearViewModel,
    onSessionSelected: () -> Unit,
    onNavigateToSettings: () -> Unit,
    onNavigateToConversations: () -> Unit = {},
    active: Boolean = true
) {
    val listState = rememberScalingLazyListState(initialCenterItemIndex = 0)
    val focusRequester = remember { androidx.compose.ui.focus.FocusRequester() }
    val context = LocalContext.current
    LaunchedEffect(Unit) { WatchWaiting.init(context) }
    val snapshot by WatchWaiting.snapshot.collectAsState()
    val answers by WatchWaiting.answers.collectAsState()
    val now = System.currentTimeMillis()
    val waitingCount = WaitingModel.count(snapshot, now, answers)
    val soonestLive = WaitingModel.soonest(snapshot, now, answers)
    val agenda by remember { SnapshotStore.agenda(context) }.collectAsState()
    val next = remember(agenda, active) {
        agenda?.let { FaceModel(it, ZoneId.systemDefault()).next(System.currentTimeMillis()) }?.let { listOf(it.detail, it.title).filter(String::isNotBlank).joinToString(" · ") }
    }

    Scaffold(
        timeText = { TimeText() },
        positionIndicator = { PositionIndicator(scalingLazyListState = listState) }
    ) {
        ScalingLazyColumn(
            state = listState,
            // Lists start at the top (under the time), not centred on their second item.
            autoCentering = null,
            modifier = Modifier
                .fillMaxSize()
                .rotaryScroll(listState, focusRequester, active = active),
            horizontalAlignment = Alignment.CenterHorizontally,
            verticalArrangement = Arrangement.spacedBy(4.dp),
            contentPadding = DanaInsets.screen()
        ) {
            item { ScreenHeader(stringResource(R.string.app_name)) }

            // What waits on you comes first while something does; else it isn't in the way.
            if (waitingCount > 0) item {
                MenuRow(
                    title = stringResource(R.string.label_waiting),
                    icon = Icons.Default.Notifications,
                    onClick = { context.startActivity(LiveActivity.intent(context, LiveActivity.WAITING)) },
                    supporting = pluralStringResource(R.plurals.waiting_count, waitingCount, waitingCount),
                    supportingColor = DanaWear.Warm,
                    iconTint = DanaWear.Warm
                )
            }

            // On right now (a train, a session): only while something is.
            soonestLive?.let { live ->
                item {
                    MenuRow(
                        title = live.title,
                        icon = Icons.Default.PlayArrow,
                        onClick = { context.startActivity(LiveActivity.intent(context, LiveActivity.LIVE)) },
                        supporting = stringResource(R.string.live_title)
                    )
                }
            }

            item {
                MenuRow(
                    title = stringResource(R.string.label_today),
                    icon = Icons.Default.DateRange,
                    onClick = { context.startActivity(DayActivity.intent(context)) },
                    supporting = next
                )
            }

            item {
                MenuRow(
                    title = stringResource(R.string.label_tasks),
                    icon = Icons.Default.CheckCircle,
                    onClick = { context.startActivity(Intent(context, TasksActivity::class.java)) }
                )
            }

            item {
                MenuRow(
                    title = stringResource(R.string.label_shopping),
                    icon = Icons.Default.ShoppingCart,
                    onClick = { context.startActivity(Intent(context, ShoppingActivity::class.java)) },
                    supporting = snapshot?.shoppingCount?.takeIf { it > 0 }?.let { stringResource(R.string.menu_to_buy, it) }
                )
            }

            // Every conversation from any device (the web's, Telegram's, a call's…): pick one to read and answer.
            item {
                val conversations by viewModel.conversations.collectAsState()
                MenuRow(
                    title = stringResource(R.string.conversations),
                    icon = Icons.AutoMirrored.Filled.List,
                    onClick = onNavigateToConversations,
                    supporting = conversations.needYou.takeIf { it > 0 }?.let { pluralStringResource(R.plurals.need_you_count, it, it) },
                    supportingColor = DanaWear.Warm,
                    iconTint = if (conversations.needYou > 0) DanaWear.Warm else DanaWear.Accent
                )
            }

            // The conversation shared with the phone and the Mac: show its latest turns, or start clean.
            item {
                MenuRow(
                    title = stringResource(R.string.latest_in_thread),
                    icon = Icons.AutoMirrored.Filled.Chat,
                    onClick = {
                        viewModel.showThread()
                        onSessionSelected()
                    }
                )
            }

            item {
                MenuRow(
                    title = stringResource(R.string.clear_the_screen),
                    icon = Icons.Default.Add,
                    onClick = {
                        viewModel.startNewChat()
                        onSessionSelected()
                    }
                )
            }

            item {
                MenuRow(
                    title = stringResource(R.string.settings),
                    icon = Icons.Default.Settings,
                    onClick = onNavigateToSettings,
                    modifier = Modifier.padding(top = 4.dp)
                )
            }
        }
    }
}
