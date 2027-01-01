package io.github.ronganam.dana.wear.moment

import android.content.Context
import android.content.Intent
import android.os.Bundle
import android.view.HapticFeedbackConstants
import android.view.WindowManager
import android.widget.Toast
import androidx.activity.ComponentActivity
import androidx.activity.compose.setContent
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.Mic
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.key
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalView
import androidx.compose.ui.res.pluralStringResource
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.semantics.heading
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.text.style.TextDirection
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.core.net.toUri
import androidx.lifecycle.lifecycleScope
import androidx.wear.compose.material.Text
import io.github.ronganam.dana.protocol.WatchAnswer
import io.github.ronganam.dana.protocol.WatchMoment
import io.github.ronganam.dana.protocol.WatchMomentOption
import io.github.ronganam.dana.wear.MainActivity
import io.github.ronganam.dana.wear.R
import io.github.ronganam.dana.wear.data.PhoneHandoff
import io.github.ronganam.dana.wear.live.AnswerState
import io.github.ronganam.dana.wear.live.Failed
import io.github.ronganam.dana.wear.live.ListScaffold
import io.github.ronganam.dana.wear.live.Sending
import io.github.ronganam.dana.wear.live.WaitingModel
import io.github.ronganam.dana.wear.live.WatchWaiting
import io.github.ronganam.dana.wear.ui.components.FilledButton
import io.github.ronganam.dana.wear.ui.components.QuietPill
import io.github.ronganam.dana.wear.ui.components.RoundButton
import io.github.ronganam.dana.wear.ui.components.TonalButton
import io.github.ronganam.dana.wear.ui.components.WordsButton
import io.github.ronganam.dana.wear.ui.theme.DanaType
import io.github.ronganam.dana.wear.ui.theme.DanaWear
import io.github.ronganam.dana.wear.ui.theme.DanaWearTheme
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.launch

/**
 * One card of [WatchMoments]: what happened, its answers as big buttons (of messages to choose from, the button is the whole
 * message), a mic to say something else about it, and a quiet no. Answered here, the next card that waits takes its place, else
 * it closes, as when it was answered on the phone. The card comes with the
 * intent, so a notification opens it in a new process too.
 */
class MomentActivity : ComponentActivity() {
    private val card = MutableStateFlow<WatchMoment?>(null)

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        WatchWaiting.init(this)
        if (!show(intent)) { finish(); return }
        lifecycleScope.launch {
            WatchMoments.cards.collect { cards ->
                val m = card.value ?: return@collect
                val now = cards[m.id]
                // Answered on the phone, or over. One answered here says so first ([MomentScreen]).
                if (now == null) { if (WatchWaiting.answers.value[WaitingModel.momentKey(m)] == null) finish() } else card.value = now
            }
        }
        setContent {
            DanaWearTheme {
                val m by card.collectAsState()
                val answers by WatchWaiting.answers.collectAsState()
                val cards by WatchMoments.cards.collectAsState()
                m?.let {
                    val more = MomentRule.waiting(cards, it.id, answers, System.currentTimeMillis()).size
                    // Each card starts from its top.
                    key(it.id, it.at) { MomentScreen(it, answers[WaitingModel.momentKey(it)], ::press, ::no, ::talk, ::next, more) }
                }
            }
        }
    }

    override fun onNewIntent(intent: Intent) {
        super.onNewIntent(intent)
        setIntent(intent)
        show(intent)
    }

    private fun show(intent: Intent): Boolean {
        show(intent.getStringExtra(EXTRA_CARD)?.let(WatchMoment::decode) ?: return false)
        return true
    }

    /** One was answered: the next that waits comes at once, so several are answered in one go. */
    private fun next() {
        val done = card.value ?: return finish()
        val next = MomentRule.waiting(WatchMoments.cards.value, done.id, WatchWaiting.answers.value, System.currentTimeMillis()).firstOrNull() ?: return finish()
        WatchMoments.closed(done.id, done = true)
        show(next)
    }

    private fun show(m: WatchMoment) {
        card.value?.let { if (it.id != m.id) WatchMoments.closed(it.id, done = false) }
        card.value = m
        WatchMoments.opened(this, m)
        if (m.full) {
            // It came by itself, often with the screen off.
            setShowWhenLocked(true)
            setTurnScreenOn(true)
            window.addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)
            lifecycleScope.launch {
                delay(SCREEN_ON_MS)
                window.clearFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)
            }
        }
    }

    private fun press(step: Int, option: WatchMomentOption) {
        val m = card.value ?: return
        if (option.phone.isBlank()) return WatchWaiting.answerMoment(this, m, WatchAnswer.OPTION, step)
        lifecycleScope.launch {
            val ok = PhoneHandoff.openLink(this@MomentActivity, option.phone)
            Toast.makeText(this@MomentActivity, if (ok) R.string.opened_on_phone else R.string.phone_not_reachable, Toast.LENGTH_SHORT).show()
            if (ok) finish()  // they go on on the phone
        }
    }

    private fun no() {
        val m = card.value ?: return
        if (m.no.isBlank()) finish() else WatchWaiting.answerMoment(this, m, WatchAnswer.NO, 0)
    }

    private fun talk() {
        val talk = card.value?.talk ?: return
        startActivity(MainActivity.talkIntent(this, talk))
        finish()
    }

    override fun onDestroy() {
        super.onDestroy()
        card.value?.let { WatchMoments.closed(it.id, done = isFinishing) }
    }

    companion object {
        private const val EXTRA_CARD = "card"
        private const val SCREEN_ON_MS = 60_000L

        /** Its data keeps the cards' intents apart (extras don't count). */
        fun intent(context: Context, m: WatchMoment): Intent = Intent(context, MomentActivity::class.java)
            .setData("dana-card://card/${android.net.Uri.encode(m.id)}".toUri()).putExtra(EXTRA_CARD, m.encode())
            .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_SINGLE_TOP)
    }
}

/** How long "Done" stands before the card closes, or the next one comes. */
private const val DONE_MS = 900L
private const val NEXT_MS = 450L

@Composable
internal fun MomentScreen(
    m: WatchMoment, state: AnswerState?, onOption: (Int, WatchMomentOption) -> Unit, onNo: () -> Unit, onTalk: () -> Unit, onDone: () -> Unit,
    more: Int = 0,
) {
    val view = LocalView.current
    fun pressed(then: () -> Unit) {
        view.performHapticFeedback(HapticFeedbackConstants.CONFIRM)
        then()
    }
    if (state is AnswerState.Done) LaunchedEffect(state) { delay(if (more > 0) NEXT_MS else DONE_MS); onDone() }
    ListScaffold {
        item {
            Column(Modifier.fillMaxWidth().padding(bottom = 4.dp), verticalArrangement = Arrangement.spacedBy(2.dp)) {
                if (m.kicker.isNotBlank()) Text(
                    m.kicker, style = DanaType.Supporting.copy(textDirection = TextDirection.Content), color = DanaWear.Accent, textAlign = TextAlign.Center,
                    modifier = Modifier.fillMaxWidth()
                )
                Text(
                    m.title, style = DanaType.Title.copy(fontSize = 17.sp, lineHeight = 21.sp, textDirection = TextDirection.Content), color = DanaWear.Ink,
                    textAlign = TextAlign.Center, modifier = Modifier.fillMaxWidth().semantics { heading() }
                )
                if (m.text.isNotBlank()) Text(
                    m.text, style = DanaType.Supporting.copy(textDirection = TextDirection.Content), color = DanaWear.InkSoft, textAlign = TextAlign.Center,
                    modifier = Modifier.fillMaxWidth()
                )
            }
        }
        when (state) {
            AnswerState.Sending -> item { Sending() }
            is AnswerState.Done -> item { Text(stringResource(R.string.done), style = DanaType.Title, color = DanaWear.Done) }
            else -> {
                if (state is AnswerState.Failed) item { Failed(state.error) }
                // Messages to choose from speak for themselves: the button is the message.
                val messages = m.options.size > 1 && m.options.all { it.text.isNotBlank() }
                m.options.forEachIndexed { i, o ->
                    item {
                        // One way ahead is the filled one; two answers are equals.
                        val filled = !messages && i == 0
                        val onClick = { pressed { onOption(i, o) } }
                        when {
                            o.text.isNotBlank() -> WordsButton(o.label, o.text, onClick, filled = filled, named = !messages)
                            filled -> FilledButton(o.label, onClick)
                            else -> TonalButton(o.label, onClick)
                        }
                    }
                }
                item {
                    // In from the sides: the round screen narrows here.
                    Row(Modifier.fillMaxWidth().padding(horizontal = 18.dp), horizontalArrangement = Arrangement.spacedBy(6.dp), verticalAlignment = Alignment.CenterVertically) {
                        if (m.talk != null) RoundButton(Icons.Default.Mic, stringResource(R.string.moment_talk)) { pressed(onTalk) }
                        QuietPill(m.no.ifBlank { stringResource(R.string.moment_close) }, Modifier.weight(1f)) { pressed(onNo) }
                    }
                }
                if (more > 0) item {
                    Text(pluralStringResource(R.plurals.moment_more, more, more), style = DanaType.Supporting, color = DanaWear.InkSoft)
                }
            }
        }
    }
}
