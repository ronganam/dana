package io.github.ronganam.dana.wear.ui.screens

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.filled.Chat
import androidx.compose.material.icons.filled.Devices
import androidx.compose.material.icons.filled.Notifications
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.remember
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.res.pluralStringResource
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.unit.dp
import androidx.wear.compose.foundation.ExperimentalWearFoundationApi
import androidx.wear.compose.foundation.lazy.ScalingLazyColumn
import androidx.wear.compose.foundation.lazy.items
import androidx.wear.compose.foundation.lazy.rememberScalingLazyListState
import androidx.wear.compose.material.PositionIndicator
import androidx.wear.compose.material.Scaffold
import androidx.wear.compose.material.TimeText
import io.github.ronganam.dana.wear.R
import io.github.ronganam.dana.wear.ui.WatchConversationRules
import io.github.ronganam.dana.wear.ui.WearViewModel
import io.github.ronganam.dana.wear.ui.components.MenuRow
import io.github.ronganam.dana.wear.ui.components.QuietLine
import io.github.ronganam.dana.wear.ui.components.ScreenHeader
import io.github.ronganam.dana.wear.ui.components.TextButton
import io.github.ronganam.dana.wear.ui.components.rotaryScroll
import io.github.ronganam.dana.wear.ui.theme.DanaInsets
import io.github.ronganam.dana.wear.ui.theme.DanaWear

/**
 * Side menu → Conversations: the newest conversations from any device (the
 * phone asks `GET /api/conversations` and words them), the shared one first.
 * A row: the title and one line — what it waits for in warm (an approval, a
 * choice, the step limit), else where it came from and its latest words. A tap
 * opens it on the main screen ([onOpened]): its latest messages, its approval
 * with yes / no, and the mic and replies go to it.
 */
@OptIn(ExperimentalWearFoundationApi::class)
@Composable
fun ConversationsScreen(viewModel: WearViewModel, onOpened: () -> Unit) {
    val state by viewModel.conversations.collectAsState()
    val current by viewModel.currentSessionId.collectAsState()
    LaunchedEffect(Unit) { viewModel.loadConversations() }
    val listState = rememberScalingLazyListState(initialCenterItemIndex = 0)
    val focusRequester = remember { androidx.compose.ui.focus.FocusRequester() }

    Scaffold(
        timeText = { TimeText() },
        positionIndicator = { PositionIndicator(scalingLazyListState = listState) }
    ) {
        ScalingLazyColumn(
            state = listState,
            autoCentering = null,
            modifier = Modifier.fillMaxSize().rotaryScroll(listState, focusRequester),
            horizontalAlignment = Alignment.CenterHorizontally,
            verticalArrangement = Arrangement.spacedBy(4.dp),
            contentPadding = DanaInsets.screen()
        ) {
            item {
                ScreenHeader(
                    stringResource(R.string.conversations),
                    supporting = if (state.needYou > 0) pluralStringResource(R.plurals.need_you_count, state.needYou, state.needYou) else null,
                    supportingColor = DanaWear.Warm
                )
            }
            when {
                state.rows.isEmpty() && state.error != null -> {
                    item { QuietLine(state.error ?: "", color = DanaWear.Error) }
                    item { TextButton(stringResource(R.string.try_again), onClick = { viewModel.loadConversations() }) }
                }
                state.rows.isEmpty() -> item {
                    QuietLine(stringResource(if (state.loaded) R.string.conversations_empty else R.string.status_loading_chat))
                }
                else -> items(state.rows, key = { it.id }) { row ->
                    val open = row.id == current || (row.thread && WatchConversationRules.isThread(current))
                    MenuRow(
                        title = row.title,
                        icon = when {
                            row.needsYou -> Icons.Default.Notifications
                            row.thread -> Icons.Default.Devices
                            else -> Icons.AutoMirrored.Filled.Chat
                        },
                        onClick = {
                            viewModel.openConversation(row.id, row.title)
                            onOpened()
                        },
                        supporting = WatchConversationRules.supporting(row).ifBlank { null },
                        supportingColor = if (row.needsYou) DanaWear.Warm else DanaWear.InkSoft,
                        iconTint = if (row.needsYou) DanaWear.Warm else if (open) DanaWear.Ink else DanaWear.Accent
                    )
                }
            }
            if (state.rows.isNotEmpty() && state.error != null) item { QuietLine(state.error ?: "", color = DanaWear.Error) }
        }
    }
}
