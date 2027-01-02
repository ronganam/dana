package io.github.ronganam.dana.ui.screens.chat

import android.view.HapticFeedbackConstants
import androidx.compose.foundation.gestures.awaitEachGesture
import androidx.compose.foundation.gestures.awaitFirstDown
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.SideEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.input.pointer.pointerInput
import androidx.compose.ui.platform.LocalView
import kotlinx.coroutines.delay

/** How long a press on the mic must last to count as a hold (let go = stop listening). */
const val HOLD_TO_TALK_MS = 500L

/**
 * The talk button, the same wherever it is: the mic opens as the finger goes
 * down. A tap goes on listening until tapped again or Dana hears the end; a
 * hold listens until the finger is lifted, and only that ends it: not a pause
 * in the sentence, nor the finger sliding off the button.
 */
internal class TalkPress(private val now: () -> Long = { System.nanoTime() / 1_000_000 }) {
    /** What the button does, as last drawn. */
    class Now(val listening: Boolean, val resting: Boolean, val toggle: () -> Unit, val hold: (Boolean) -> Unit, val lifted: () -> Unit = {})

    private var on = Now(listening = false, resting = false, toggle = {}, hold = {})
    private val late = LateTap(now)
    private var downAt: Long? = null
    private var stops = false

    /** The finger is down and it counts. */
    var pressed by mutableStateOf(false)
        private set
    /** Down for [HOLD_TO_TALK_MS]: lifting it ends the sentence. */
    var holding by mutableStateOf(false)

    fun update(now: Now) {
        on = now
        late.listening(now.listening)
    }

    /** A press now belongs to the listening that just ended. */
    fun isLate() = late.isLate()

    fun down() {
        if (!on.listening && (on.resting || late.isLate())) return
        downAt = now()
        pressed = true
        stops = on.listening
        on.hold(true)
        if (!stops) on.toggle()
    }

    /** The finger was lifted, or ([cancelled]) the system took the touch: then the listening goes on as after a tap. */
    fun up(cancelled: Boolean = false) {
        val since = downAt ?: return
        downAt = null
        pressed = false
        holding = false
        if (!cancelled && on.listening && (stops || now() - since >= HOLD_TO_TALK_MS)) {
            late.ended()
            on.toggle()
        }
        on.hold(false)
        on.lifted()
    }
}

/** [TalkPress] with its touch of the hand: one tick when the mic really hears ([hearing]), one when a hold is let go. */
@Composable
internal fun rememberTalkPress(now: TalkPress.Now, hearing: Boolean): TalkPress {
    val press = remember { TalkPress() }
    SideEffect { press.update(now) }
    val view = LocalView.current
    LaunchedEffect(press.pressed) {
        if (press.pressed) { delay(HOLD_TO_TALK_MS); press.holding = true }
    }
    LaunchedEffect(hearing && press.pressed) {
        if (hearing && press.pressed) view.performHapticFeedback(HapticFeedbackConstants.VIRTUAL_KEY)
    }
    val held = remember { mutableStateOf(false) }
    LaunchedEffect(press.holding) {
        if (held.value && !press.holding) view.performHapticFeedback(HapticFeedbackConstants.VIRTUAL_KEY_RELEASE)
        held.value = press.holding
    }
    return press
}

/**
 * The finger on the talk button, followed until it is lifted wherever it goes, and kept from what scrolls or
 * drags around it. [instead] takes a press that is not for talking (Send): called as it lifts on the button.
 */
internal fun Modifier.talkPress(press: TalkPress, instead: () -> (() -> Unit)? = { null }): Modifier = pointerInput(press) {
    awaitEachGesture {
        val down = awaitFirstDown(requireUnconsumed = false)
        down.consume()
        val other = instead()
        if (other == null) press.down()
        var lifted = false
        try {
            var at = down.position
            while (!lifted) {
                val event = awaitPointerEvent()
                event.changes.forEach { it.consume() }
                val finger = event.changes.firstOrNull { it.id == down.id }
                finger?.let { at = it.position }
                lifted = finger == null || !finger.pressed
            }
            if (other != null && at.x >= 0 && at.y >= 0 && at.x <= size.width && at.y <= size.height) other()
        } finally {
            if (other == null) press.up(cancelled = !lifted)
        }
    }
}
