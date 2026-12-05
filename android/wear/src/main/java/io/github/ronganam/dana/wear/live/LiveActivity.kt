package io.github.ronganam.dana.wear.live

import android.content.Context
import android.content.Intent
import android.os.Bundle
import android.view.HapticFeedbackConstants
import android.widget.Toast
import androidx.activity.ComponentActivity
import androidx.activity.compose.setContent
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableLongStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.focus.FocusRequester
import androidx.compose.ui.graphics.compositeOver
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.LocalView
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.wear.compose.foundation.ExperimentalWearFoundationApi
import androidx.wear.compose.foundation.lazy.ScalingLazyColumn
import androidx.wear.compose.foundation.lazy.items
import androidx.wear.compose.foundation.lazy.rememberScalingLazyListState
import androidx.wear.compose.material.Card
import androidx.wear.compose.material.CardDefaults
import androidx.wear.compose.material.Chip
import androidx.wear.compose.material.ChipDefaults
import androidx.wear.compose.material.CircularProgressIndicator
import androidx.wear.compose.material.CompactChip
import androidx.wear.compose.material.MaterialTheme
import androidx.wear.compose.material.PositionIndicator
import androidx.wear.compose.material.Scaffold
import androidx.wear.compose.material.Text
import androidx.wear.compose.material.TimeText
import io.github.ronganam.dana.protocol.WatchLive
import io.github.ronganam.dana.wear.R
import io.github.ronganam.dana.wear.data.PhoneHandoff
import io.github.ronganam.dana.wear.ui.components.rotaryScroll
import io.github.ronganam.dana.wear.ui.theme.DanaWear
import io.github.ronganam.dana.wear.ui.theme.DanaWearTheme
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch

/**
 * Live (what is going on: trains, coding sessions, each with its countdown)
 * and Waiting on you (approvals and permission prompts, each with exactly
 * what will run, then its answers). Opened from the Ongoing Activity, the
 * Waiting tile and complication, and the side menu. Opening one asks the
 * phone for a fresh snapshot ([WatchWaiting.requestFresh]).
 */
class LiveActivity : ComponentActivity() {

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        WatchWaiting.init(this)
        val screen = intent.getStringExtra(EXTRA_SCREEN) ?: WAITING
        setContent {
            DanaWearTheme {
                if (screen == LIVE) LiveScreen() else WaitingScreen()
            }
        }
    }

    override fun onStart() {
        super.onStart()
        WatchWaiting.requestFresh(this)
    }

    companion object {
        const val EXTRA_SCREEN = "screen"
        const val LIVE = "live"
        const val WAITING = "waiting"

        fun intent(context: Context, screen: String): Intent =
            Intent(context, LiveActivity::class.java)
                .putExtra(EXTRA_SCREEN, screen)
                .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_CLEAR_TOP)
    }
}

/** The wall clock, ticking every second while composed (for countdowns). */
@Composable
private fun rememberNow(): Long {
    var now by remember { mutableLongStateOf(System.currentTimeMillis()) }
    LaunchedEffect(Unit) {
        while (true) {
            delay(1_000L - System.currentTimeMillis() % 1_000L)
            now = System.currentTimeMillis()
        }
    }
    return now
}

@OptIn(ExperimentalWearFoundationApi::class)
@Composable
private fun ListScaffold(content: androidx.wear.compose.foundation.lazy.ScalingLazyListScope.() -> Unit) {
    val listState = rememberScalingLazyListState()
    val focusRequester = remember { FocusRequester() }
    Scaffold(timeText = { TimeText() }, positionIndicator = { PositionIndicator(scalingLazyListState = listState) }) {
        ScalingLazyColumn(
            state = listState,
            modifier = Modifier.fillMaxSize().rotaryScroll(listState, focusRequester),
            horizontalAlignment = Alignment.CenterHorizontally,
            contentPadding = PaddingValues(top = 28.dp, bottom = 40.dp, start = 12.dp, end = 12.dp),
            verticalArrangement = Arrangement.spacedBy(6.dp),
            content = content
        )
    }
}

@Composable
private fun ScreenTitle(text: String) {
    Text(text, fontFamily = DanaWear.Serif, fontSize = 22.sp, color = DanaWear.Ink, modifier = Modifier.padding(bottom = 2.dp))
}

@Composable
private fun Quiet(text: String) {
    Text(text, style = MaterialTheme.typography.caption1, color = DanaWear.Mute, textAlign = TextAlign.Center, modifier = Modifier.padding(top = 8.dp))
}

/** A countdown or a count-up line in mono: "Departs · 7:42". */
@Composable
private fun TimeLine(live: WatchLive, now: Long) {
    val left = WaitingModel.countdown(live.countdownTo, now)
    val elapsed = if (left == null) WaitingModel.elapsed(live.since, now) else null
    val text = when {
        left != null -> stringResource(R.string.live_countdown, live.countdownLabel.ifBlank { stringResource(R.string.live_left) }, left)
        elapsed != null -> stringResource(R.string.live_since, elapsed)
        else -> null
    }
    if (text != null) {
        Text(text, fontFamily = DanaWear.Mono, fontSize = 12.sp, color = if (live.needsYou) DanaWear.EmberText else DanaWear.Sky)
    }
}

@Composable
fun LiveScreen() {
    val snapshot by WatchWaiting.snapshot.collectAsState()
    val answers by WatchWaiting.answers.collectAsState()
    val now = rememberNow()
    val context = LocalContext.current
    val view = LocalView.current
    val running = WaitingModel.running(snapshot, now, answers)
    ListScaffold {
        item { ScreenTitle(stringResource(R.string.live_title)) }
        if (running.isEmpty()) item { Quiet(stringResource(if (snapshot == null) R.string.open_dana_on_phone else R.string.live_nothing)) }
        items(running, key = { it.id }) { live ->
            val stopState = answers[WaitingModel.stopKey(live.id)]
            Column(horizontalAlignment = Alignment.CenterHorizontally, modifier = Modifier.fillMaxWidth()) {
                Card(
                    onClick = { if (live.needsYou) context.startActivity(LiveActivity.intent(context, LiveActivity.WAITING)) },
                    modifier = Modifier.fillMaxWidth(),
                    backgroundPainter = CardDefaults.cardBackgroundPainter(
                        startBackgroundColor = if (live.needsYou) DanaWear.tint(DanaWear.Ember).compositeOver(DanaWear.Surface) else DanaWear.Surface,
                        endBackgroundColor = DanaWear.Surface
                    )
                ) {
                    Column {
                        val kicker = listOf(live.source, live.context).filter { it.isNotBlank() }.joinToString(" · ")
                        if (kicker.isNotBlank()) Text(kicker, fontFamily = DanaWear.Mono, fontSize = 10.sp, color = DanaWear.Mute, maxLines = 1, overflow = TextOverflow.Ellipsis)
                        Text(live.title, style = MaterialTheme.typography.button, color = DanaWear.Ink, maxLines = 2, overflow = TextOverflow.Ellipsis)
                        if (live.subtitle.isNotBlank()) Text(live.subtitle, style = MaterialTheme.typography.caption2, color = DanaWear.InkSoft, maxLines = 3, overflow = TextOverflow.Ellipsis)
                        TimeLine(live, now)
                        if (live.needsYou) Text(stringResource(R.string.live_answer), style = MaterialTheme.typography.caption2, color = DanaWear.EmberText, fontWeight = FontWeight.Bold)
                    }
                }
                live.actions.firstOrNull { it.kind == "stop" }?.let { stop ->
                    if (stopState == AnswerState.Sending) {
                        Row(verticalAlignment = Alignment.CenterVertically, modifier = Modifier.padding(top = 6.dp)) {
                            CircularProgressIndicator(modifier = Modifier.size(14.dp), strokeWidth = 2.dp)
                            Text(stringResource(R.string.waiting_sending), style = MaterialTheme.typography.caption2, color = DanaWear.Mute, modifier = Modifier.padding(start = 6.dp))
                        }
                    } else {
                        if (stopState is AnswerState.Failed && stopState.error.isNotBlank()) {
                            Text(stopState.error, style = MaterialTheme.typography.caption2, color = DanaWear.Rose, textAlign = TextAlign.Center, modifier = Modifier.padding(top = 4.dp))
                        }
                        CompactChip(
                            onClick = {
                                view.performHapticFeedback(HapticFeedbackConstants.CONFIRM)
                                WatchWaiting.stop(context, live.id)
                            },
                            label = { Text(stop.label.ifBlank { stringResource(R.string.stop) }, maxLines = 1) },
                            colors = ChipDefaults.secondaryChipColors(),
                            modifier = Modifier.padding(top = 4.dp)
                        )
                    }
                }
            }
        }
    }
}

@Composable
fun WaitingScreen() {
    val snapshot by WatchWaiting.snapshot.collectAsState()
    val answers by WatchWaiting.answers.collectAsState()
    val now = rememberNow()
    val context = LocalContext.current
    val view = LocalView.current
    val scope = rememberCoroutineScope()
    val entries = WaitingModel.waiting(snapshot, now, answers)
    val approve = stringResource(R.string.approve)
    val deny = stringResource(R.string.deny)
    ListScaffold {
        item { ScreenTitle(stringResource(R.string.label_waiting)) }
        if (entries.isEmpty()) item { Quiet(stringResource(if (snapshot == null) R.string.open_dana_on_phone else R.string.waiting_nothing)) }
        items(entries, key = { it.key }) { entry ->
            val state = answers[entry.key]
            Column(horizontalAlignment = Alignment.CenterHorizontally, modifier = Modifier.fillMaxWidth()) {
                Card(
                    onClick = {},
                    modifier = Modifier.fillMaxWidth(),
                    backgroundPainter = CardDefaults.cardBackgroundPainter(
                        startBackgroundColor = DanaWear.tint(DanaWear.Ember).compositeOver(DanaWear.Surface),
                        endBackgroundColor = DanaWear.Surface
                    )
                ) {
                    Column {
                        Text(entry.title, style = MaterialTheme.typography.button, color = DanaWear.Ink)
                        // Exactly what will run, in full, before any answer.
                        if (entry.detail.isNotBlank()) Text(
                            entry.detail, fontFamily = DanaWear.Mono, fontSize = 12.sp, color = DanaWear.InkSoft,
                            modifier = Modifier.padding(top = 4.dp)
                        )
                        when (entry) {
                            is WaitingEntry.Approval -> {
                                if (entry.approval.why.isNotBlank()) Text(entry.approval.why, style = MaterialTheme.typography.caption2, color = DanaWear.Mute, modifier = Modifier.padding(top = 4.dp))
                                if (entry.approval.cut) Text(stringResource(R.string.waiting_cut), style = MaterialTheme.typography.caption2, color = DanaWear.EmberText, modifier = Modifier.padding(top = 4.dp))
                            }
                            is WaitingEntry.Prompt -> {
                                if (entry.live.context.isNotBlank()) Text(entry.live.context, fontFamily = DanaWear.Mono, fontSize = 10.sp, color = DanaWear.Mute, maxLines = 2, overflow = TextOverflow.Ellipsis, modifier = Modifier.padding(top = 4.dp))
                                TimeLine(entry.live, now)
                            }
                        }
                    }
                }
                when (state) {
                    AnswerState.Sending -> Row(verticalAlignment = Alignment.CenterVertically, modifier = Modifier.padding(top = 6.dp)) {
                        CircularProgressIndicator(modifier = Modifier.size(14.dp), strokeWidth = 2.dp)
                        Text(stringResource(R.string.waiting_sending), style = MaterialTheme.typography.caption2, color = DanaWear.Mute, modifier = Modifier.padding(start = 6.dp))
                    }
                    else -> {
                        if (state is AnswerState.Failed && state.error.isNotBlank()) {
                            Text(state.error, style = MaterialTheme.typography.caption2, color = DanaWear.Rose, textAlign = TextAlign.Center, modifier = Modifier.padding(top = 4.dp))
                        }
                        WaitingModel.buttons(entry, approve, deny).forEach { button ->
                            Chip(
                                onClick = {
                                    view.performHapticFeedback(HapticFeedbackConstants.CONFIRM)
                                    WatchWaiting.answer(context, entry, button)
                                },
                                label = { Text(button.label, maxLines = 1, overflow = TextOverflow.Ellipsis, color = if (button.positive) DanaWear.OnAccent else DanaWear.Rose) },
                                colors = if (button.positive) ChipDefaults.primaryChipColors(backgroundColor = DanaWear.Sage)
                                else ChipDefaults.secondaryChipColors(backgroundColor = DanaWear.tint(DanaWear.Rose)),
                                modifier = Modifier.fillMaxWidth().padding(top = 4.dp)
                            )
                        }
                        if (entry is WaitingEntry.Approval && entry.approval.cut) {
                            CompactChip(
                                onClick = {
                                    scope.launch {
                                        val ok = PhoneHandoff.openThread(context, entry.approval.sessionId)
                                        Toast.makeText(context, if (ok) R.string.opened_on_phone else R.string.phone_not_reachable, Toast.LENGTH_SHORT).show()
                                    }
                                },
                                label = { Text(stringResource(R.string.open_on_phone), maxLines = 1) },
                                colors = ChipDefaults.secondaryChipColors(),
                                modifier = Modifier.padding(top = 4.dp)
                            )
                        }
                    }
                }
            }
        }
    }
}
