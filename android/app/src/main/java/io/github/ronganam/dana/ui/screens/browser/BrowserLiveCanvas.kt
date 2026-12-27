package io.github.ronganam.dana.ui.screens.browser

import android.content.Context
import android.graphics.Bitmap
import android.text.InputType
import android.view.KeyEvent
import android.view.View
import android.view.inputmethod.BaseInputConnection
import android.view.inputmethod.EditorInfo
import android.view.inputmethod.InputConnection
import android.view.inputmethod.InputMethodManager
import androidx.compose.foundation.Canvas
import androidx.compose.foundation.gestures.awaitEachGesture
import androidx.compose.foundation.gestures.awaitFirstDown
import androidx.compose.foundation.gestures.calculateCentroid
import androidx.compose.foundation.gestures.calculatePan
import androidx.compose.foundation.gestures.calculateZoom
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.size
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberUpdatedState
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.alpha
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.graphics.FilterQuality
import androidx.compose.ui.graphics.asImageBitmap
import androidx.compose.ui.hapticfeedback.HapticFeedbackType
import androidx.compose.ui.input.pointer.AwaitPointerEventScope
import androidx.compose.ui.input.pointer.PointerEvent
import androidx.compose.ui.input.pointer.pointerInput
import androidx.compose.ui.input.pointer.positionChange
import androidx.compose.ui.layout.onSizeChanged
import androidx.compose.ui.platform.LocalHapticFeedback
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.unit.IntOffset
import androidx.compose.ui.unit.IntSize
import androidx.compose.ui.unit.dp
import androidx.compose.ui.viewinterop.AndroidView
import io.github.ronganam.dana.data.browser.BrowserGeometry
import io.github.ronganam.dana.data.browser.BrowserInput
import kotlin.math.roundToInt

/** What the live view does with a gesture, in the page's CSS pixels. */
class BrowserGestures(
    val onTap: (x: Float, y: Float) -> Unit,
    val onLongPress: (x: Float, y: Float) -> Unit,
    val onWheel: (x: Float, y: Float, dx: Float, dy: Float) -> Unit,
    /** A drag with the mouse button held: "down" where the finger landed, "move"s, "up". */
    val onDrag: (action: String, x: Float, y: Float) -> Unit,
    /** A tap or long press while Dana drives (offer Take over). */
    val onAgentTap: () -> Unit
)

/**
 * The live view: the newest [frame] fit to the width (the page's CSS size
 * [page], else the frame's), pinch to zoom, two fingers to pan. While the
 * user drives ([userDrives]): tap = click, drag up or down = wheel, drag
 * sideways or after holding still = drag with the button held (sliders),
 * hold and lift = right click; while Dana drives a tap offers Take over and a drag pans a zoomed
 * view. [fit] changing goes back to fit width.
 */
@Composable
fun BrowserLiveCanvas(
    frame: Bitmap?,
    page: Pair<Int, Int>?,
    userDrives: Boolean,
    fit: Int,
    gestures: BrowserGestures,
    modifier: Modifier = Modifier,
    onViewSize: (IntSize) -> Unit = {}
) {
    val image = remember(frame) { frame?.asImageBitmap() }
    val pageW = (page?.first ?: frame?.width ?: 0).toFloat()
    val pageH = (page?.second ?: frame?.height ?: 0).toFloat()
    var view by remember { mutableStateOf(IntSize.Zero) }
    var geo by remember { mutableStateOf(BrowserGeometry(0f, 0f, 0f, 0f)) }
    // A new view or page size keeps the place as far as it fits; Fit to screen goes back to fit width.
    LaunchedEffect(view, pageW, pageH) { geo = geo.resized(view.width.toFloat(), view.height.toFloat(), pageW, pageH) }
    LaunchedEffect(fit) { geo = geo.fit() }
    val g by rememberUpdatedState(gestures)
    val drives by rememberUpdatedState(userDrives)
    val haptics = LocalHapticFeedback.current

    Canvas(
        modifier
            .fillMaxSize()
            .onSizeChanged { view = it; onViewSize(it) }
            .semantics { contentDescription = if (userDrives) "The page. Tap to click, drag up or down to scroll, sideways or after holding to drag" else "The page Dana is using" }
            .pointerInput(Unit) {
                awaitEachGesture {
                    val down = awaitFirstDown(requireUnconsumed = false)
                    val start = down.position
                    var multi = false
                    var lifted = false
                    var moved = Offset.Zero
                    // Until the long-press time: a tap, a drag or a second finger.
                    val decided = withTimeoutOrNull(viewConfiguration.longPressTimeoutMillis) {
                        while (true) {
                            val ev = awaitPointerEvent()
                            if (ev.changes.count { it.pressed } > 1) { multi = true; break }
                            val ch = ev.changes.firstOrNull { it.id == down.id } ?: ev.changes.first()
                            if (!ch.pressed) { lifted = true; break }
                            moved = ch.position - start
                            if (moved.getDistance() > viewConfiguration.touchSlop) break
                        }
                        true
                    }
                    when {
                        decided == null -> {
                            // Held still: moving on drags, lifting is a right click (or the Take over offer).
                            haptics.performHapticFeedback(HapticFeedbackType.LongPress)
                            if (!drives) pagePoint(geo, start)?.let { g.onAgentTap() }
                            var dragged = false
                            while (true) {
                                val ev = awaitPointerEvent()
                                ev.changes.forEach { it.consume() }
                                if (ev.changes.none { it.pressed }) break
                                val at = (ev.changes.firstOrNull { it.id == down.id } ?: continue).position
                                if (drives && (at - start).getDistance() > viewConfiguration.touchSlop) {
                                    dragged = true
                                    dragFrom(start, at, { pagePoint(geo, it) }) { a, x, y -> g.onDrag(a, x, y) }
                                    break
                                }
                            }
                            if (!dragged && drives) pagePoint(geo, start)?.let { (x, y) -> g.onLongPress(x, y) }
                        }
                        lifted -> pagePoint(geo, start)?.let { (x, y) -> if (drives) g.onTap(x, y) else g.onAgentTap() }
                        !multi && drives && BrowserInput.isDrag(moved.x, moved.y) ->
                            dragFrom(start, start + moved, { pagePoint(geo, it) }) { a, x, y -> g.onDrag(a, x, y) }
                        else -> {
                            while (true) {
                                val ev = awaitPointerEvent()
                                val pressed = ev.changes.count { it.pressed }
                                if (pressed == 0) break
                                if (pressed > 1) multi = true
                                if (multi) transform(ev) { geo = it(geo) }
                                else {
                                    val ch = ev.changes.firstOrNull { it.pressed } ?: break
                                    val d = ch.positionChange()
                                    if (drives) {
                                        val (dx, dy) = geo.scrollBy(d.x, d.y)
                                        pagePoint(geo, ch.position)?.let { (x, y) -> g.onWheel(x, y, dx, dy) }
                                    } else geo = geo.panBy(d.x, d.y)
                                }
                                ev.changes.forEach { it.consume() }
                            }
                        }
                    }
                }
            }
    ) {
        if (image != null && geo.ready) drawImage(
            image,
            srcSize = IntSize(image.width, image.height),
            dstOffset = IntOffset(geo.x.roundToInt(), geo.y.roundToInt()),
            dstSize = IntSize(geo.shownW.roundToInt(), geo.shownH.roundToInt()),
            filterQuality = FilterQuality.Medium
        )
    }
}

/**
 * A drag with the mouse button held, from [start] through [now] until every finger lifts. The button always
 * comes up again, at the last point on the page, also when the gesture is cancelled.
 */
private suspend fun AwaitPointerEventScope.dragFrom(
    start: Offset, now: Offset, point: (Offset) -> Pair<Float, Float>?, send: (action: String, x: Float, y: Float) -> Unit
) {
    var last = point(start) ?: return
    send("down", last.first, last.second)
    try {
        point(now)?.let { last = it; send("move", it.first, it.second) }
        while (true) {
            val ev = awaitPointerEvent()
            ev.changes.forEach { it.consume() }
            val ch = ev.changes.firstOrNull { it.pressed } ?: break
            point(ch.position)?.takeIf { it != last }?.let { last = it; send("move", it.first, it.second) }
        }
    } finally {
        send("up", last.first, last.second)
    }
}

private fun pagePoint(geo: BrowserGeometry, p: Offset): Pair<Float, Float>? = geo.toPage(p.x, p.y)

/** Pinch and two-finger pan of one event, applied through [apply]. */
private inline fun transform(ev: PointerEvent, apply: ((BrowserGeometry) -> BrowserGeometry) -> Unit) {
    val zoom = ev.calculateZoom()
    val pan = ev.calculatePan()
    val c = ev.calculateCentroid(useCurrent = true)
    apply { it.zoomBy(zoom, c.x, c.y).panBy(pan.x, pan.y) }
}

/** Where typed input goes: committed text, and keys that type no text. */
class BrowserKeySink(val text: (String) -> Unit, val key: (BrowserInput.Key, Int) -> Unit)

/**
 * The keyboard for the page: an invisible view that takes the soft keyboard
 * and a hardware one while [show] says so (it changing to a new number opens
 * the keyboard). Committed text goes as `text` (Hebrew, IME, paste),
 * Backspace / Enter / Tab / arrows as keys.
 */
@Composable
fun BrowserKeyboard(show: Int, sink: BrowserKeySink) {
    val current by rememberUpdatedState(sink)
    var holder by remember { mutableStateOf<KeyInputView?>(null) }
    AndroidView(
        factory = { ctx -> KeyInputView(ctx).also { it.sink = { current }; holder = it } },
        modifier = Modifier.size(1.dp).alpha(0f)
    )
    LaunchedEffect(show) {
        val v = holder ?: return@LaunchedEffect
        if (show > 0) {
            v.requestFocus()
            (v.context.getSystemService(Context.INPUT_METHOD_SERVICE) as InputMethodManager).showSoftInput(v, 0)
        }
    }
}

/** The view behind [BrowserKeyboard]. */
private class KeyInputView(context: Context) : View(context) {
    /** Where the typed input goes (set by [BrowserKeyboard]). */
    var sink: () -> BrowserKeySink = { BrowserKeySink(text = {}, key = { _, _ -> }) }

    init {
        isFocusable = true
        isFocusableInTouchMode = true
    }

    override fun onCheckIsTextEditor(): Boolean = true

    override fun onCreateInputConnection(outAttrs: EditorInfo): InputConnection {
        // No suggestions: the keyboard commits each character as it is typed.
        outAttrs.inputType = InputType.TYPE_CLASS_TEXT or InputType.TYPE_TEXT_VARIATION_VISIBLE_PASSWORD or InputType.TYPE_TEXT_FLAG_NO_SUGGESTIONS
        outAttrs.imeOptions = EditorInfo.IME_ACTION_GO or EditorInfo.IME_FLAG_NO_EXTRACT_UI or EditorInfo.IME_FLAG_NO_FULLSCREEN
        return Connection()
    }

    override fun onKeyDown(keyCode: Int, event: KeyEvent): Boolean = keyDown(event) || super.onKeyDown(keyCode, event)

    /** A key typed on a hardware keyboard or sent by the IME. */
    fun keyDown(event: KeyEvent): Boolean {
        val s = sink()
        val mods = BrowserInput.modifiers(event.metaState)
        BrowserInput.keyFor(event.keyCode)?.let { s.key(it, mods); return true }
        val ch = event.unicodeChar
        if (ch == 0) return false
        val c = ch.toChar()
        if (mods and (BrowserInput.CTRL or BrowserInput.META) != 0 && c.isLetter()) {
            s.key(BrowserInput.Key(c.lowercase(), "Key" + c.uppercase()), mods)
        } else s.text(String(Character.toChars(ch)))
        return true
    }

    private inner class Connection : BaseInputConnection(this, false) {
        private var composing = ""

        override fun commitText(text: CharSequence?, newCursorPosition: Int): Boolean {
            composing = ""
            val t = text?.toString().orEmpty()
            when {
                t == "\n" -> sink().key(BrowserInput.ENTER, 0)
                t.isNotEmpty() -> sink().text(t)
            }
            return true
        }

        override fun setComposingText(text: CharSequence?, newCursorPosition: Int): Boolean {
            composing = text?.toString().orEmpty()
            return true
        }

        override fun finishComposingText(): Boolean {
            if (composing.isNotEmpty()) sink().text(composing)
            composing = ""
            return true
        }

        override fun deleteSurroundingText(beforeLength: Int, afterLength: Int): Boolean {
            repeat(beforeLength.coerceAtMost(64)) { sink().key(BrowserInput.BACKSPACE, 0) }
            repeat(afterLength.coerceAtMost(64)) { sink().key(BrowserInput.DELETE, 0) }
            return true
        }

        override fun sendKeyEvent(event: KeyEvent): Boolean {
            if (event.action == KeyEvent.ACTION_DOWN) keyDown(event)
            return true
        }

        override fun performEditorAction(actionCode: Int): Boolean {
            sink().key(BrowserInput.ENTER, 0)
            return true
        }
    }
}
