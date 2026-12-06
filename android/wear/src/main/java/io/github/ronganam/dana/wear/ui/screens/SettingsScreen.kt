package io.github.ronganam.dana.wear.ui.screens

import io.github.ronganam.dana.wear.ui.components.MenuRow
import io.github.ronganam.dana.wear.ui.components.QuietLine
import io.github.ronganam.dana.wear.ui.components.ScreenHeader
import io.github.ronganam.dana.wear.ui.components.rotaryScroll
import io.github.ronganam.dana.wear.ui.theme.DanaInsets
import io.github.ronganam.dana.wear.ui.theme.DanaWear

import androidx.compose.foundation.layout.*
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.Link
import androidx.compose.material.icons.filled.Sync
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.focus.FocusRequester
import androidx.wear.compose.foundation.ExperimentalWearFoundationApi
import androidx.wear.compose.foundation.lazy.ScalingLazyColumn
import androidx.wear.compose.foundation.lazy.rememberScalingLazyListState
import androidx.wear.compose.material.*
import io.github.ronganam.dana.wear.ui.WearViewModel
import io.github.ronganam.dana.wear.data.WatchPairState
import io.github.ronganam.dana.wear.data.WatchPairing
import io.github.ronganam.dana.wear.R
import androidx.compose.ui.res.stringResource

@OptIn(ExperimentalWearFoundationApi::class)
@Composable
fun SettingsScreen(
    viewModel: WearViewModel,
    onOpenPairing: () -> Unit,
) {
    val listState = rememberScalingLazyListState(initialCenterItemIndex = 0)
    val focusRequester = remember { FocusRequester() }

    val context = LocalContext.current
    val ownVersion = remember {
        try {
            context.packageManager.getPackageInfo(context.packageName, 0).versionName ?: "?"
        } catch (e: Exception) { "?" }
    }
    val phoneVersionCode = remember {
        io.github.ronganam.dana.wear.data.WearPrefs(context).phoneVersionCode
    }

    Scaffold(
        timeText = { TimeText() },
        positionIndicator = {
            PositionIndicator(scalingLazyListState = listState)
        }
    ) {
        ScalingLazyColumn(
            state = listState,
            // Lists start at the top (under the time), not centred on their second item.
            autoCentering = null,
            modifier = Modifier
                .fillMaxSize()
                .rotaryScroll(listState, focusRequester),
            horizontalAlignment = Alignment.CenterHorizontally,
            contentPadding = DanaInsets.screen(),
            verticalArrangement = Arrangement.spacedBy(4.dp)
        ) {
            item {
                ScreenHeader(stringResource(R.string.settings), supporting = stringResource(R.string.conversation_shared_thread))
            }

            item {
                val speakReplies by viewModel.speakReplies.collectAsState()
                ToggleChip(
                    checked = speakReplies,
                    onCheckedChange = { viewModel.setSpeakReplies(it) },
                    label = { Text(stringResource(R.string.speak_replies), maxLines = 2, overflow = TextOverflow.Ellipsis) },
                    secondaryLabel = { Text(stringResource(R.string.speak_replies_summary), maxLines = 1, overflow = TextOverflow.Ellipsis) },
                    toggleControl = { Switch(checked = speakReplies, colors = SwitchDefaults.colors(checkedThumbColor = DanaWear.Accent, checkedTrackColor = DanaWear.AccentContainer)) },
                    colors = ToggleChipDefaults.toggleChipColors(checkedStartBackgroundColor = DanaWear.Surface, checkedEndBackgroundColor = DanaWear.Surface, uncheckedStartBackgroundColor = DanaWear.Surface, uncheckedEndBackgroundColor = DanaWear.Surface),
                    modifier = Modifier.fillMaxWidth()
                )
            }

            item {
                val pairState by WatchPairing.state.collectAsState()
                LaunchedEffect(Unit) { WatchPairing.load(context) }
                MenuRow(
                    title = stringResource(R.string.pairing_title),
                    icon = Icons.Default.Link,
                    onClick = onOpenPairing,
                    supporting = when (val s = pairState) {
                        is WatchPairState.Paired -> stringResource(R.string.pairing_paired_as, s.deviceName.ifBlank { "Watch" })
                        WatchPairState.Working -> stringResource(R.string.pairing_working)
                        is WatchPairState.NeedsCode -> stringResource(R.string.pairing_not_paired)
                    }
                )
            }

            item {
                MenuRow(
                    title = stringResource(R.string.reload_config),
                    icon = Icons.Default.Sync,
                    onClick = { viewModel.reloadConfiguration() },
                    supporting = stringResource(R.string.auto_synced)
                )
            }

            item {
                QuietLine(stringResource(R.string.watch_app_version, ownVersion), modifier = Modifier.padding(top = 4.dp))
            }

            if (phoneVersionCode > 0) {
                item {
                    QuietLine(stringResource(R.string.phone_app_version, phoneVersionCode.toString()))
                }
            }
        }
    }
}
