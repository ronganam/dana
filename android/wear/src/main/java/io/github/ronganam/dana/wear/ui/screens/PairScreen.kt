package io.github.ronganam.dana.wear.ui.screens

import androidx.compose.foundation.border
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.BasicTextField
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.focus.FocusRequester
import androidx.compose.ui.graphics.SolidColor
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.text.input.ImeAction
import androidx.compose.ui.text.input.KeyboardCapitalization
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.unit.dp
import androidx.wear.compose.foundation.lazy.ScalingLazyColumn
import androidx.wear.compose.foundation.lazy.rememberScalingLazyListState
import androidx.wear.compose.material.CircularProgressIndicator
import androidx.wear.compose.material.PositionIndicator
import androidx.wear.compose.material.Scaffold
import androidx.wear.compose.material.Text
import androidx.wear.compose.material.TimeText
import io.github.ronganam.dana.wear.R
import io.github.ronganam.dana.wear.data.NeedsCodeReason
import io.github.ronganam.dana.wear.data.WatchPairState
import io.github.ronganam.dana.wear.data.WatchPairing
import io.github.ronganam.dana.wear.data.WearPrefs
import io.github.ronganam.dana.wear.ui.components.FilledButton
import io.github.ronganam.dana.wear.ui.components.ScreenHeader
import io.github.ronganam.dana.wear.ui.components.TonalButton
import io.github.ronganam.dana.wear.ui.components.rotaryScroll
import io.github.ronganam.dana.wear.ui.theme.DanaInsets
import io.github.ronganam.dana.wear.ui.theme.DanaType
import io.github.ronganam.dana.wear.ui.theme.DanaWear

/**
 * The watch's own pairing: where it stands, "Ask the phone", and the code
 * entry (server address + the code from the web Devices page) for a watch
 * without its phone. docs/wear.md → Pairing.
 */
@Composable
fun PairScreen() {
    val context = LocalContext.current
    val state by WatchPairing.state.collectAsState()
    LaunchedEffect(Unit) { WatchPairing.load(context) }
    val listState = rememberScalingLazyListState(initialCenterItemIndex = 0)
    val focusRequester = remember { FocusRequester() }
    var server by rememberSaveable {
        mutableStateOf(WearPrefs(context).let { it.serverUrl.ifEmpty { it.phoneServerUrl } })
    }
    var code by rememberSaveable { mutableStateOf("") }

    Scaffold(timeText = { TimeText() }, positionIndicator = { PositionIndicator(scalingLazyListState = listState) }) {
        ScalingLazyColumn(
            state = listState,
            // Lists start at the top (under the time), not centred on their second item.
            autoCentering = null,
            modifier = Modifier.fillMaxSize().rotaryScroll(listState, focusRequester),
            horizontalAlignment = Alignment.CenterHorizontally,
            contentPadding = DanaInsets.screen(),
            verticalArrangement = Arrangement.spacedBy(8.dp)
        ) {
            item {
                ScreenHeader(stringResource(R.string.pairing_title))
            }
            item { StatusText(state) }
            if (state == WatchPairState.Working) {
                item { CircularProgressIndicator(modifier = Modifier.padding(8.dp), indicatorColor = DanaWear.Accent) }
            } else {
                item {
                    TonalButton(stringResource(R.string.pairing_ask_phone), onClick = { WatchPairing.pairThroughPhone(context) })
                }
                item { Field(stringResource(R.string.pairing_server), server, KeyboardType.Uri) { server = it } }
                item {
                    Field(stringResource(R.string.pairing_code), code, KeyboardType.Ascii, characters = true) {
                        code = it.uppercase().take(12)
                    }
                }
                item {
                    FilledButton(stringResource(R.string.pairing_pair), onClick = { WatchPairing.pairWithCode(context, server, code) })
                }
            }
        }
    }
}

@Composable
private fun StatusText(state: WatchPairState) {
    val text = when (state) {
        is WatchPairState.Paired -> stringResource(R.string.pairing_paired_as, state.deviceName.ifBlank { "Watch" })
        WatchPairState.Working -> stringResource(R.string.pairing_working)
        is WatchPairState.NeedsCode -> state.message ?: when (state.reason) {
            NeedsCodeReason.NO_PHONE -> stringResource(R.string.pairing_no_phone)
            NeedsCodeReason.PHONE_SILENT -> stringResource(R.string.pairing_phone_silent)
            NeedsCodeReason.UNREACHABLE -> stringResource(R.string.pairing_unreachable)
            NeedsCodeReason.BAD_CODE -> stringResource(R.string.pairing_bad_code)
            NeedsCodeReason.PHONE_REFUSED, NeedsCodeReason.SERVER_REFUSED, null -> stringResource(R.string.pairing_not_paired)
        }
    }
    Text(text, style = DanaType.Supporting, color = DanaWear.InkSoft, textAlign = TextAlign.Center)
}

@Composable
private fun Field(label: String, value: String, type: KeyboardType, characters: Boolean = false, onChange: (String) -> Unit) {
    Box(
        Modifier
            .fillMaxWidth()
            .heightIn(min = 48.dp)
            .border(1.dp, DanaWear.Outline, RoundedCornerShape(16.dp))
            .padding(horizontal = 14.dp, vertical = 12.dp)
    ) {
        if (value.isEmpty()) Text(label, style = DanaType.Body, color = DanaWear.Mute)
        BasicTextField(
            value = value,
            onValueChange = onChange,
            singleLine = true,
            textStyle = DanaType.Body.copy(color = DanaWear.Ink),
            cursorBrush = SolidColor(DanaWear.Accent),
            keyboardOptions = KeyboardOptions(
                keyboardType = type,
                capitalization = if (characters) KeyboardCapitalization.Characters else KeyboardCapitalization.None,
                autoCorrectEnabled = false,
                imeAction = ImeAction.Done
            ),
            modifier = Modifier.fillMaxWidth()
        )
    }
}
