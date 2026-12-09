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
 * The menu beside the main screen: what waits on you first when something does (warm), Conversations (every
 * conversation from any device, warm when one needs you), the thread, Live, Shopping, Settings. Rows in tonal pills with the accent icon; colour only where something needs you.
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

            item {
                MenuRow(
                    title = stringResource(R.string.label_waiting),
                    icon = Icons.Default.Notifications,
                    onClick = { context.startActivity(LiveActivity.intent(context, LiveActivity.WAITING)) },
                    supporting = if (waitingCount > 0) pluralStringResource(R.plurals.waiting_count, waitingCount, waitingCount) else null,
                    supportingColor = DanaWear.Warm,
                    iconTint = if (waitingCount > 0) DanaWear.Warm else DanaWear.Accent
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
                    title = stringResource(R.string.live_title),
                    icon = Icons.Default.PlayArrow,
                    onClick = { context.startActivity(LiveActivity.intent(context, LiveActivity.LIVE)) },
                    supporting = soonestLive?.title
                )
            }

            item {
                MenuRow(
                    title = stringResource(R.string.label_shopping),
                    icon = Icons.Default.ShoppingCart,
                    onClick = { context.startActivity(Intent(context, ShoppingActivity::class.java)) }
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
