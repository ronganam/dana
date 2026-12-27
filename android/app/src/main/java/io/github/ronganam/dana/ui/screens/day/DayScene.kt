package io.github.ronganam.dana.ui.screens.day

import androidx.compose.foundation.Canvas
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clipToBounds
import androidx.compose.ui.geometry.CornerRadius
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.Size
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.Path
import androidx.compose.ui.graphics.StrokeCap
import androidx.compose.ui.graphics.drawscope.DrawScope
import androidx.compose.ui.graphics.drawscope.scale
import io.github.ronganam.dana.ui.components.drawDana
import io.github.ronganam.dana.ui.components.rememberBlink
import io.github.ronganam.dana.ui.theme.ToneColors

/**
 * The scene behind the day's one sentence: where the user is in the day (server docs/day.md, "Moment", `scene`), in the
 * tone's colours, with Dana in it. Everything stands at the end, so the words keep the start; nothing in it is
 * information a screen reader misses.
 */
@Composable
fun DayScene(scene: String, colors: ToneColors, modifier: Modifier = Modifier) {
    val blink by rememberBlink()
    Canvas(modifier.clipToBounds()) {
        // Drawn in dp from the top left; the picture was made for a band about 240 tall.
        scale(density, Offset.Zero) { Painter(this, colors, size.width / density, size.height / density, blink).draw(scene) }
    }
}

/** The same picture without Compose around it (the home-screen widgets), [w] × [h] dp in a scope drawn in dp. */
fun DrawScope.drawDayScene(scene: String, colors: ToneColors, w: Float, h: Float) = Painter(this, colors, w, h, 1f).draw(scene)

private class Painter(val d: DrawScope, val c: ToneColors, val w: Float, val h: Float, val blink: Float) {
    val wide = w > 700
    /** The sentence takes the whole top: the sun stands low. */
    val narrow = w < 480
    /** A strip (a widget): its words stand on the left, all the way down. */
    val strip = h < 200
    /** The top of the ground. */
    val g = h - 34f
    /** What the figure's eyes and the ink on white things are. */
    val eye = c.accent
    val dark = !c.lightSky

    fun rect(x: Float, y: Float, w: Float, h: Float, r: Float, color: Color) = d.drawRoundRect(color, Offset(x, y), Size(w, h), CornerRadius(r))
    fun circle(x: Float, y: Float, r: Float, color: Color) = d.drawCircle(color, r, Offset(x, y))
    fun path(color: Color, build: Path.() -> Unit) = d.drawPath(Path().apply(build), color)
    fun dana(x: Float, y: Float, s: Float, asleep: Boolean = false, body: Color = Color.White, eyes: Color = eye) =
        d.drawDana(Offset(x, y), s, body, eyes, blink, asleep)

    fun city(vararg houses: Triple<Float, Float, Float>) = houses.forEach { (x, width, height) -> rect(x, g - height, width, height + 60, 8f, c.back) }
    fun ground() = rect(0f, g + 2, w, 60f, 0f, c.front)

    fun draw(scene: String) {
        rect(0f, 0f, w, h, 0f, c.sky)
        when (scene) {
            // Room for the words only (a widget one row high).
            "sky" -> circle(w - 22, h + 4, h * 0.62f, c.back)
            "night" -> night()
            "park" -> park()
            "home" -> home()
            "event" -> event()
            "train" -> { street(); train(if (wide) w - 440 else w - 330) }
            "road" -> { street(); dana(w - 150, g - 84, 0.4f) }
            else -> office()
        }
    }

    fun street() {
        circle(w - 130, h - 118, if (wide) 86f else 74f, c.sun)
        if (wide) city(Triple(w - 460, 60f, 60f), Triple(w - 390, 46f, 96f), Triple(w - 130, 66f, 110f), Triple(w - 58, 80f, 72f))
        else city(Triple(w - 130, 66f, 104f), Triple(w - 58, 80f, 72f))
        ground()
    }

    fun train(x: Float) {
        val y = g - 50
        path(Color.White) {
            moveTo(x + 8, y); lineTo(x + 184, y)
            quadraticTo(x + 218, y, x + 218, y + 34)
            lineTo(x + 218, y + 52); lineTo(x + 8, y + 52); quadraticTo(x, y + 52, x, y + 44); lineTo(x, y + 8); quadraticTo(x, y, x + 8, y)
        }
        for (i in 0..3) rect(x + 18 + i * 42, y + 12, 32f, 24f, 7f, c.sky)
        dana(x + 65, y + 12, 0.115f, body = if (dark) Color.White else c.accent, eyes = if (dark) c.accent else Color.White)
        path(c.sky) { moveTo(x + 190, y + 14); lineTo(x + 198, y + 14); quadraticTo(x + 212, y + 20, x + 212, y + 36); lineTo(x + 190, y + 36); close() }
        rect(x, y + 42, 218f, 6f, 0f, c.sun)
    }

    fun office() {
        val top = h - if (wide) 150 else 104
        if (narrow) circle(w - 46, h - 98, 28f, c.sun) else circle(w - if (wide) 90 else 62, if (wide) 86f else 80f, if (wide) 44f else 34f, c.sun)
        if (wide) city(Triple(w - 330, 70f, 50f), Triple(w - 90, 110f, 76f)) else city(Triple(w - 90, 110f, 60f))
        rect(w - 232, top, 116f, h - top + 20, 10f, if (dark) c.front else c.front)
        for (i in 0..2) for (j in 0 until if (wide) 3 else 2) rect(w - 214 + i * 30, top + 18 + j * 34, 20f, 20f, 5f, if (i == 0 && j == 0) c.sun else c.back)
        ground()
        if (wide) dana(w - 196, top - 47, 0.22f) else dana(w - 104, g - 66, 0.32f)
    }

    fun park() {
        if (narrow) circle(w - 40, h - 118, 28f, c.sun) else circle(w - if (wide) 110 else 66, if (wide) 90f else 82f, if (wide) 48f else 38f, c.sun)
        path(c.back) {
            moveTo(0f, h - 60); quadraticTo(w * .3f, h - 150, w * .62f, h - 78); quadraticTo(w * .94f, h - 6, w, h - 120); lineTo(w, h + 40); lineTo(0f, h + 40); close()
        }
        path(c.front) {
            moveTo(0f, h - 14); quadraticTo(w * .45f, h - 60, w * .7f, h - 82); quadraticTo(w * .95f, h - 104, w, h - 66); lineTo(w, h + 40); lineTo(0f, h + 40); close()
        }
        val tree = if (narrow) 0.7f else 1f
        rect(w - 79 - 5 * tree, h - 50 - 66 * tree, 10f * tree, 66f * tree, 5f, c.onSky)
        circle(w - 79, h - 50 - 78 * tree, 34f * tree, c.front)
        if (narrow) dana(w - 168, h - 122, 0.27f) else if (wide) dana(w - 250, h - 150, 0.38f) else dana(w - 178, h - 128, 0.3f)
    }

    /** Dana's house, smaller where the sentence needs the room. */
    fun house(lit: Color, asleep: Boolean = false, body: Color = Color.White, eyes: Color = eye) {
        val k = if (wide) 1f else 0.76f
        fun x(v: Float) = w - v * k
        fun y(v: Float) = h - 34 - v * k
        path(c.front) { moveTo(x(250f), y(58f)); lineTo(x(166f), y(120f)); lineTo(x(82f), y(58f)); lineTo(x(82f), h + 18); lineTo(x(250f), h + 18); close() }
        rect(x(204f), y(62f), 76f * k, 58f * k, 10f * k, lit)
        dana(x(194f), y(57f), 0.235f * k, asleep, body, eyes)
    }

    fun hill() = path(c.back) { moveTo(0f, h - 46); quadraticTo(w * .4f, h - 100, w, h - 60); lineTo(w, h + 40); lineTo(0f, h + 40); close() }

    fun home() {
        if (narrow) circle(w - 36, h - 104, 24f, c.sun) else circle(w - 84, 84f, 40f, c.sun)
        hill()
        house(c.sun)
        ground()
    }

    fun night() {
        if (narrow) { circle(w - 36, h - 106, 24f, c.sun); circle(w - 46, h - 112, 22f, c.sky) }
        else { circle(w - 96, 88f, 42f, c.sun); circle(w - 114, 78f, 38f, c.sky) }
        for ((x, y, r) in listOf(Triple(210f, 60f, 2.5f), Triple(40f, 140f, 2f), Triple(270f, if (wide) 150f else 48f, 2.5f), Triple(150f, 44f, 2f), Triple(20f, 60f, 2f)))
            circle(w - x, y, r, Color.White.copy(alpha = 0.8f))
        hill()
        house(c.sun, asleep = true, body = c.accent, eyes = Color.White)
        ground()
    }

    fun event() {
        val small = narrow || strip
        val (cx, cy) = w - 104 to h - if (small) 96 else 148
        if (strip) circle(w - 30, 40f, 20f, c.sun) else circle(w - 280, h - 60, if (wide) 70f else 38f, c.sun)
        if (wide && !strip) city(Triple(w - 420, 80f, 56f), Triple(w - 336, 56f, 92f))
        rect(w - if (small) 144 else 172, h - if (small) 130 else 196, if (small) 80f else 136f, 220f, 12f, c.front)
        val k = if (small) 0.68f else 1f
        circle(cx, cy, 38f * k, Color.White)
        d.drawLine(c.front, Offset(cx, cy), Offset(cx - 11 * k, cy - 17 * k), 7f * k, StrokeCap.Round)
        d.drawLine(c.front, Offset(cx, cy), Offset(cx - 29 * k, cy - 17 * k), 5f * k, StrokeCap.Round)
        if (!small) for (i in 0..2) for (j in 0..1) rect(w - 154 + i * 36, h - 94 + j * 30, 26f, 20f, 5f, if ((i + j) % 2 == 1) c.sun else c.back)
        ground()
        dana(w - if (small) 216 else 262, h - 92, 0.3f)
    }
}
