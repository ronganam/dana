package io.github.ronganam.dana.wear.live

import android.content.Context
import android.content.Intent
import android.os.Bundle
import android.view.HapticFeedbackConstants
import android.widget.Toast
import androidx.activity.ComponentActivity
import androidx.activity.compose.setContent
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableLongStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.focus.FocusRequester
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.LocalView
import androidx.compose.ui.res.pluralStringResource
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.text.style.TextDirection
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.wear.compose.foundation.ExperimentalWearFoundationApi
import androidx.wear.compose.foundation.lazy.ScalingLazyColumn
import androidx.wear.compose.foundation.lazy.ScalingLazyListScope
import androidx.wear.compose.foundation.lazy.items
import androidx.wear.compose.foundation.lazy.rememberScalingLazyListState
import androidx.wear.compose.material.CircularProgressIndicator
import androidx.wear.compose.material.PositionIndicator
import androidx.wear.compose.material.Scaffold
import androidx.wear.compose.material.Text
import androidx.wear.compose.material.TimeText
import io.github.ronganam.dana.protocol.WatchLive
import io.github.ronganam.dana.wear.R
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.Mic
import io.github.ronganam.dana.protocol.WatchTalk
import io.github.ronganam.dana.wear.MainActivity
import io.github.ronganam.dana.wear.data.PhoneHandoff
import io.github.ronganam.dana.wear.ui.components.ApprovalCard
import io.github.ronganam.dana.wear.ui.components.IdeaCard
import io.github.ronganam.dana.wear.ui.components.NeedCard
import io.github.ronganam.dana.wear.ui.components.FilledButton
import io.github.ronganam.dana.wear.ui.components.HueDot
import io.github.ronganam.dana.wear.ui.components.QuietLine
import io.github.ronganam.dana.wear.ui.components.RowShape
import io.github.ronganam.dana.wear.ui.components.ScreenHeader
import io.github.ronganam.dana.wear.ui.components.TextButton
import io.github.ronganam.dana.wear.ui.components.TonalButton
import io.github.ronganam.dana.wear.ui.components.WordsButton
import io.github.ronganam.dana.wear.ui.components.rotaryScroll
import io.github.ronganam.dana.wear.ui.theme.DanaInsets
import io.github.ronganam.dana.wear.ui.theme.DanaType
import io.github.ronganam.dana.wear.ui.theme.DanaWear
import io.github.ronganam.dana.wear.ui.theme.DanaWearTheme
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch

/**
 * Live (what is going on: trains, coding sessions, each with its countdown)
 * and Needs you (approvals and permission prompts, each with exactly
 * what will run, then its answers), and what Dana suggests. Opened from the Ongoing Activity, the
 * Waiting tile and complication, and the side menu. Opening one asks the
 * phone for a fresh snapshot ([WatchWaiting.requestFresh]).
 */
class LiveActivity : ComponentActivity() {

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        WatchWaiting.init(this)
        if (intent.getBooleanExtra(EXTRA_ASKED, false)) {
            // Opened by the question itself ([ApprovalAlert]), often with the screen off.
            setShowWhenLocked(true)
            setTurnScreenOn(true)
        }
        val screen = intent.getStringExtra(EXTRA_SCREEN) ?: WAITING
        setContent {
            DanaWearTheme {
                when (screen) {
                    LIVE -> LiveScreen()
                    IDEAS -> IdeasScreen()
                    else -> WaitingScreen()
                }
            }
        }
    }

    override fun onStart() {
        super.onStart()
        ApprovalAlert.onScreen(this, showsIt = { intent.getStringExtra(EXTRA_SCREEN).let { it != LIVE && it != IDEAS } })
        WatchWaiting.requestFresh(this)
    }

    override fun onStop() {
        super.onStop()
        ApprovalAlert.offScreen(this)
    }

    companion object {
        const val EXTRA_SCREEN = "screen"
        const val EXTRA_ASKED = "asked"
        const val LIVE = "live"
        const val WAITING = "waiting"
        const val IDEAS = "ideas"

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
internal fun ListScaffold(content: ScalingLazyListScope.() -> Unit) {
    val listState = rememberScalingLazyListState(initialCenterItemIndex = 0)
    val focusRequester = remember { FocusRequester() }
    Scaffold(timeText = { TimeText() }, positionIndicator = { PositionIndicator(scalingLazyListState = listState) }) {
        ScalingLazyColumn(
            state = listState,
            // Lists start at the top (under the time), not centred on their second item.
            autoCentering = null,
            modifier = Modifier.fillMaxSize().rotaryScroll(listState, focusRequester),
            horizontalAlignment = Alignment.CenterHorizontally,
            contentPadding = DanaInsets.screen(),
            verticalArrangement = Arrangement.spacedBy(6.dp),
            content = content
        )
    }
}

/** A countdown or a count-up in tabular figures: "Departs · 7:42" (warm when it waits on you, else the accent). */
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
        Text(text, style = DanaType.Label.copy(fontFeatureSettings = "tnum"), color = if (live.needsYou) DanaWear.Warm else DanaWear.Accent)
    }
}

@Composable
internal fun Sending() {
    Row(verticalAlignment = Alignment.CenterVertically, modifier = Modifier.padding(top = 6.dp)) {
        CircularProgressIndicator(modifier = Modifier.size(14.dp), strokeWidth = 2.dp, indicatorColor = DanaWear.Accent)
        Text(stringResource(R.string.waiting_sending), style = DanaType.Supporting, color = DanaWear.InkSoft, modifier = Modifier.padding(start = 6.dp))
    }
}

/** Say something else about it, in a chat that knows what it is about. */
@Composable
private fun TalkButton(talk: WatchTalk) {
    val context = LocalContext.current
    TonalButton(stringResource(R.string.moment_talk), icon = Icons.Default.Mic, onClick = { context.startActivity(MainActivity.talkIntent(context, talk)) })
}

/** A failed answer, in the error colour, where the buttons are. */
@Composable
internal fun Failed(error: String) {
    if (error.isNotBlank()) Text(error, style = DanaType.Supporting, color = DanaWear.Error, textAlign = TextAlign.Center, modifier = Modifier.fillMaxWidth().padding(top = 4.dp))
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
        item { ScreenHeader(stringResource(R.string.live_title)) }
        if (running.isEmpty()) item { QuietLine(stringResource(if (snapshot == null) R.string.open_dana_on_phone else R.string.live_nothing)) }
        items(running, key = { it.id }) { live ->
            val stopState = answers[WaitingModel.stopKey(live.id)]
            Column(horizontalAlignment = Alignment.CenterHorizontally, modifier = Modifier.fillMaxWidth()) {
                // A row in the tonal pill; one that waits on you leads with a warm dot and opens Waiting.
                Column(
                    Modifier
                        .fillMaxWidth()
                        .clip(RowShape)
                        .background(DanaWear.Surface)
                        .clickable(enabled = live.needsYou, role = Role.Button) { context.startActivity(LiveActivity.intent(context, LiveActivity.WAITING)) }
                        .padding(horizontal = 16.dp, vertical = 10.dp)
                ) {
                    val kicker = listOf(live.source, live.context).filter { it.isNotBlank() }.joinToString(" · ")
                    if (kicker.isNotBlank()) Text(kicker, style = DanaType.Label, color = DanaWear.InkSoft, maxLines = 1, overflow = TextOverflow.Ellipsis)
                    Row(verticalAlignment = Alignment.CenterVertically) {
                        if (live.needsYou) {
                            HueDot(DanaWear.Warm)
                            Spacer(Modifier.width(6.dp))
                        }
                        Text(live.title, style = DanaType.Row, color = DanaWear.Ink, maxLines = 2, overflow = TextOverflow.Ellipsis)
                    }
                    if (live.subtitle.isNotBlank()) Text(
                        live.subtitle, style = DanaType.Supporting.copy(textDirection = TextDirection.Content), color = DanaWear.InkSoft,
                        maxLines = 3, overflow = TextOverflow.Ellipsis
                    )
                    TimeLine(live, now)
                    if (live.needsYou) Text(stringResource(R.string.live_answer), style = DanaType.Supporting, color = DanaWear.Warm)
                }
                live.actions.firstOrNull { it.kind == "stop" }?.let { stop ->
                    if (stopState == AnswerState.Sending) Sending()
                    else {
                        if (stopState is AnswerState.Failed) Failed(stopState.error)
                        TextButton(
                            stop.label.ifBlank { stringResource(R.string.stop) },
                            onClick = {
                                view.performHapticFeedback(HapticFeedbackConstants.CONFIRM)
                                WatchWaiting.stop(context, live.id)
                            },
                            color = DanaWear.Error
                        )
                    }
                }
            }
        }
    }
}

/**
 * Needs you: each approval as the approval card (the title naming the target, the exact words, why it asks),
 * then its filled yes and text no in the card's words; a coding agent's prompt the same way with its own answers.
 */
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
        item {
            ScreenHeader(
                stringResource(R.string.label_waiting),
                supporting = if (entries.size > 1) pluralStringResource(R.plurals.waiting_count, entries.size, entries.size) else null,
                supportingColor = DanaWear.Warm
            )
        }
        if (entries.isEmpty()) item { QuietLine(stringResource(if (snapshot == null) R.string.open_dana_on_phone else R.string.waiting_nothing)) }
        items(entries, key = { it.key }) { entry ->
            val state = answers[entry.key]
            Column(horizontalAlignment = Alignment.CenterHorizontally, verticalArrangement = Arrangement.spacedBy(6.dp), modifier = Modifier.fillMaxWidth()) {
                when (entry) {
                    is WaitingEntry.Approval -> ApprovalCard(
                        title = entry.title,
                        why = entry.approval.why,
                        body = entry.detail,
                        note = when {
                            entry.approval.asker.isNotBlank() -> stringResource(R.string.waiting_app, entry.approval.asker)
                            entry.approval.cut -> stringResource(R.string.waiting_cut)
                            else -> ""
                        }
                    )
                    is WaitingEntry.Idea -> Unit
                    is WaitingEntry.Need -> NeedCard(entry.title, entry.detail)
                    is WaitingEntry.Prompt -> Column(Modifier.fillMaxWidth()) {
                        ApprovalCard(title = entry.title, why = entry.live.context, body = entry.detail)
                        Row(Modifier.padding(start = 14.dp, top = 4.dp)) { TimeLine(entry.live, now) }
                    }
                }
                when (state) {
                    AnswerState.Sending -> Sending()
                    else -> {
                        if (state is AnswerState.Failed) Failed(state.error)
                        val buttons = WaitingModel.buttons(entry, approve, deny)
                        // One filled button: the first that goes ahead; other ways ahead are tonal, the no is text.
                        val primary = buttons.indexOfFirst { it.positive }
                        buttons.forEachIndexed { i, button ->
                            val onClick = {
                                view.performHapticFeedback(HapticFeedbackConstants.CONFIRM)
                                WatchWaiting.answer(context, entry, button)
                            }
                            when {
                                button.words.isNotBlank() -> WordsButton(button.label, button.words, onClick)
                                i == primary -> FilledButton(button.label, onClick = onClick)
                                button.positive || entry is WaitingEntry.Need -> TonalButton(button.label, onClick = onClick)
                                else -> TextButton(button.label, onClick = onClick)
                            }
                        }
                        (entry as? WaitingEntry.Need)?.need?.talk?.let { TalkButton(it) }
                        if (entry is WaitingEntry.Approval && WaitingModel.phoneOnly(entry.approval)) {
                            TonalButton(stringResource(R.string.open_on_phone), onClick = {
                                scope.launch {
                                    val ok = PhoneHandoff.openThread(context, entry.approval.sessionId)
                                    Toast.makeText(context, if (ok) R.string.opened_on_phone else R.string.phone_not_reachable, Toast.LENGTH_SHORT).show()
                                }
                            })
                        }
                    }
                }
            }
        }
    }
}

/**
 * What Dana suggests: the first one open, a tap opens another. Open: why, everything its step does, then the step's own
 * button and when to come back to it, or no. A step that does not fit the watch is done on the phone.
 */
@Composable
fun IdeasScreen() {
    val snapshot by WatchWaiting.snapshot.collectAsState()
    val answers by WatchWaiting.answers.collectAsState()
    val ideas = WaitingModel.ideas(snapshot, rememberNow(), answers)
    var picked by remember { mutableStateOf<String?>(null) }
    val open = ideas.firstOrNull { it.key == picked } ?: ideas.firstOrNull()
    ListScaffold {
        item { ScreenHeader(stringResource(R.string.label_ideas)) }
        if (ideas.isEmpty()) item { QuietLine(stringResource(if (snapshot == null) R.string.open_dana_on_phone else R.string.ideas_nothing)) }
        items(ideas, key = { it.key }) { entry ->
            if (entry.key == open?.key) OpenIdea(entry, answers[entry.key])
            else Text(
                entry.title, style = DanaType.Row.copy(textDirection = TextDirection.Content), color = DanaWear.Ink, maxLines = 2, overflow = TextOverflow.Ellipsis,
                modifier = Modifier.fillMaxWidth().clip(RowShape).background(DanaWear.Surface).clickable(role = Role.Button) { picked = entry.key }
                    .padding(horizontal = 14.dp, vertical = 12.dp)
            )
        }
    }
}

@Composable
private fun OpenIdea(entry: WaitingEntry.Idea, state: AnswerState?) {
    val context = LocalContext.current
    val view = LocalView.current
    val scope = rememberCoroutineScope()
    val idea = entry.idea
    Column(horizontalAlignment = Alignment.CenterHorizontally, verticalArrangement = Arrangement.spacedBy(6.dp), modifier = Modifier.fillMaxWidth()) {
        IdeaCard(idea.title, idea.why, idea.words, if (idea.cut) stringResource(R.string.idea_cut) else "")
        if (state == AnswerState.Sending) Sending()
        else {
            if (state is AnswerState.Failed) Failed(state.error)
            WaitingModel.ideaButtons(idea, stringResource(R.string.idea_later), stringResource(R.string.idea_no)).forEach { button ->
                val onClick = {
                    view.performHapticFeedback(HapticFeedbackConstants.CONFIRM)
                    WatchWaiting.answer(context, entry, button)
                }
                when (button.answer.action) {
                    "do" -> FilledButton(button.label, onClick = onClick)
                    "later" -> TonalButton(button.label, onClick = onClick)
                    else -> TextButton(button.label, onClick = onClick)
                }
            }
            TalkButton(WatchTalk("idea", idea.id, idea.title))
            if (idea.cut || idea.button.isBlank()) TonalButton(stringResource(R.string.open_on_phone), onClick = {
                scope.launch {
                    val ok = PhoneHandoff.openIdea(context, idea.id)
                    Toast.makeText(context, if (ok) R.string.opened_on_phone else R.string.phone_not_reachable, Toast.LENGTH_SHORT).show()
                }
            })
        }
    }
}
