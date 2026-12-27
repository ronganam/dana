package io.github.ronganam.dana.data.browser

import android.view.KeyEvent
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.put

/**
 * The live view's input messages (server docs/browser.md → Live view
 * WebSocket, the fixture's `input_messages`): what the phone sends while the
 * user has control. Coordinates are the page's CSS pixels ([BrowserGeometry]).
 */
object BrowserInput {
    /** CDP modifier bits. */
    const val ALT = 1
    const val CTRL = 2
    const val META = 4
    const val SHIFT = 8

    fun mouse(action: String, x: Int, y: Int, button: String = "left", clicks: Int = 0, dx: Int = 0, dy: Int = 0, modifiers: Int = 0): JsonObject =
        buildJsonObject {
            put("type", "mouse"); put("action", action); put("x", x); put("y", y); put("button", button)
            put("clicks", clicks); put("dx", dx); put("dy", dy); put("modifiers", modifiers)
        }

    /** A click: down then up at one point ([button] "left" or "right"). */
    fun click(x: Int, y: Int, button: String = "left"): List<JsonObject> =
        listOf(mouse("down", x, y, button, clicks = 1), mouse("up", x, y, button, clicks = 1))

    /** Whether a finger's drag that starts by [dx] / [dy] holds the mouse button (sideways: a slider, a captcha) instead of scrolling. */
    fun isDrag(dx: Float, dy: Float): Boolean = kotlin.math.abs(dx) > 1.5f * kotlin.math.abs(dy)

    /** A scroll by [dx] / [dy] CSS pixels at a point (positive [dy] scrolls down). */
    fun wheel(x: Int, y: Int, dx: Int, dy: Int): JsonObject = mouse("wheel", x, y, "left", clicks = 0, dx = dx, dy = dy)

    fun key(action: String, key: Key, modifiers: Int = 0): JsonObject = buildJsonObject {
        put("type", "key"); put("action", action); put("key", key.key); put("code", key.code)
        put("text", if (action == "down") key.text else ""); put("modifiers", modifiers)
    }

    /** A key pressed: down then up. */
    fun press(key: Key, modifiers: Int = 0): List<JsonObject> = listOf(key("down", key, modifiers), key("up", key, modifiers))

    /** Text inserted as typed (IME, Hebrew, paste). */
    fun text(text: String): JsonObject = buildJsonObject { put("type", "text"); put("text", text) }

    fun navigate(url: String): JsonObject = buildJsonObject { put("type", "navigate"); put("url", url) }
    fun back(): JsonObject = buildJsonObject { put("type", "back") }
    fun forward(): JsonObject = buildJsonObject { put("type", "forward") }
    fun reload(): JsonObject = buildJsonObject { put("type", "reload") }
    fun tab(id: String): JsonObject = buildJsonObject { put("type", "tab"); put("id", id) }

    /** The viewer's size in CSS pixels, within what the server takes (320–1920 × 320–1600). */
    fun resize(width: Int, height: Int): JsonObject = buildJsonObject {
        put("type", "resize"); put("width", width.coerceIn(320, 1920)); put("height", height.coerceIn(320, 1600))
    }

    /** A key as the browser names it: `key` ("Backspace"), `code` ("Backspace") and the text it types ("\r" for Enter). */
    data class Key(val key: String, val code: String, val text: String = "")

    val BACKSPACE = Key("Backspace", "Backspace")
    val DELETE = Key("Delete", "Delete")
    val ENTER = Key("Enter", "Enter", "\r")
    val TAB = Key("Tab", "Tab")
    val ESCAPE = Key("Escape", "Escape")
    val LEFT = Key("ArrowLeft", "ArrowLeft")
    val RIGHT = Key("ArrowRight", "ArrowRight")
    val UP = Key("ArrowUp", "ArrowUp")
    val DOWN = Key("ArrowDown", "ArrowDown")
    val HOME = Key("Home", "Home")
    val END = Key("End", "End")
    val PAGE_UP = Key("PageUp", "PageUp")
    val PAGE_DOWN = Key("PageDown", "PageDown")

    /** The browser's key for an Android key code that types no text (Backspace, Enter, Tab, arrows…); null for the others. */
    fun keyFor(keyCode: Int): Key? = when (keyCode) {
        KeyEvent.KEYCODE_DEL -> BACKSPACE
        KeyEvent.KEYCODE_FORWARD_DEL -> DELETE
        KeyEvent.KEYCODE_ENTER, KeyEvent.KEYCODE_NUMPAD_ENTER -> ENTER
        KeyEvent.KEYCODE_TAB -> TAB
        KeyEvent.KEYCODE_ESCAPE -> ESCAPE
        KeyEvent.KEYCODE_DPAD_LEFT -> LEFT
        KeyEvent.KEYCODE_DPAD_RIGHT -> RIGHT
        KeyEvent.KEYCODE_DPAD_UP -> UP
        KeyEvent.KEYCODE_DPAD_DOWN -> DOWN
        KeyEvent.KEYCODE_MOVE_HOME -> HOME
        KeyEvent.KEYCODE_MOVE_END -> END
        KeyEvent.KEYCODE_PAGE_UP -> PAGE_UP
        KeyEvent.KEYCODE_PAGE_DOWN -> PAGE_DOWN
        else -> null
    }

    /** CDP modifiers from an Android meta state. */
    fun modifiers(metaState: Int): Int =
        (if (metaState and KeyEvent.META_ALT_ON != 0) ALT else 0) or
            (if (metaState and KeyEvent.META_CTRL_ON != 0) CTRL else 0) or
            (if (metaState and KeyEvent.META_META_ON != 0) META else 0) or
            (if (metaState and KeyEvent.META_SHIFT_ON != 0) SHIFT else 0)

    /** A typed address as the browser opens it: kept with a scheme, "https://" added to a host, else a web search. */
    fun address(typed: String): String {
        val t = typed.trim()
        return when {
            t.isEmpty() -> t
            t.startsWith("http://") || t.startsWith("https://") || t.startsWith("about:") -> t
            ' ' !in t && '.' in t -> "https://$t"
            else -> "https://duckduckgo.com/?q=" + java.net.URLEncoder.encode(t, "UTF-8")
        }
    }
}
