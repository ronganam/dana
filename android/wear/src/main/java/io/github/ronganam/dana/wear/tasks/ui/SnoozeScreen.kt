package io.github.ronganam.dana.wear.tasks.ui

import androidx.compose.foundation.layout.*
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.outlined.Snooze
import androidx.compose.runtime.Composable
import androidx.compose.runtime.remember
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.focus.FocusRequester
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.text.style.TextDirection
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.wear.compose.foundation.ExperimentalWearFoundationApi
import androidx.wear.compose.foundation.lazy.ScalingLazyColumn
import androidx.wear.compose.foundation.lazy.rememberScalingLazyListState
import androidx.wear.compose.material.*
import io.github.ronganam.dana.wear.R
import io.github.ronganam.dana.wear.ui.components.MenuRow
import io.github.ronganam.dana.wear.ui.components.TextButton
import io.github.ronganam.dana.wear.ui.components.rotaryScroll
import io.github.ronganam.dana.wear.ui.theme.DanaInsets
import io.github.ronganam.dana.wear.ui.theme.DanaType
import io.github.ronganam.dana.wear.ui.theme.DanaWear

/** Snooze a reminder from the list: its title, then the times as rows, Cancel as words. */
@OptIn(ExperimentalWearFoundationApi::class)
@Composable
fun SnoozeScreen(
    taskTitle: String,
    onSnoozeSelected: (Int) -> Unit,
    onDismiss: () -> Unit
) {
    val listState = rememberScalingLazyListState(initialCenterItemIndex = 0)
    val focusRequester = remember { FocusRequester() }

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
                .rotaryScroll(listState, focusRequester),
            horizontalAlignment = Alignment.CenterHorizontally,
            verticalArrangement = Arrangement.spacedBy(4.dp),
            contentPadding = DanaInsets.screen()
        ) {
            item {
                Column(horizontalAlignment = Alignment.CenterHorizontally, modifier = Modifier.fillMaxWidth().padding(bottom = 4.dp)) {
                    Text(stringResource(R.string.snooze), style = DanaType.Supporting, color = DanaWear.InkSoft)
                    Text(
                        text = taskTitle,
                        style = DanaType.Title.copy(textDirection = TextDirection.Content),
                        color = DanaWear.Ink,
                        textAlign = TextAlign.Center,
                        maxLines = 2,
                        overflow = TextOverflow.Ellipsis
                    )
                }
            }

            val options = listOf(
                Pair(R.string.snooze_15_minutes, 15),
                Pair(R.string.snooze_1_hour, 60),
                Pair(R.string.snooze_3_hours, 180),
                Pair(R.string.snooze_1_day, 1440)
            )

            items(options.size) { index ->
                val (label, minutes) = options[index]
                MenuRow(title = stringResource(label), icon = Icons.Outlined.Snooze, onClick = { onSnoozeSelected(minutes) })
            }

            item {
                TextButton(stringResource(R.string.cancel), onClick = onDismiss, modifier = Modifier.padding(top = 4.dp))
            }
        }
    }
}
