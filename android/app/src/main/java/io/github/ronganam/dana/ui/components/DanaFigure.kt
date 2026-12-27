package io.github.ronganam.dana.ui.components

import androidx.compose.animation.core.Animatable
import androidx.compose.animation.core.tween
import androidx.compose.foundation.Canvas
import androidx.compose.foundation.layout.size
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.State
import androidx.compose.runtime.remember
import androidx.compose.ui.Modifier
import androidx.compose.ui.geometry.CornerRadius
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.Size
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.Path
import androidx.compose.ui.graphics.StrokeCap
import androidx.compose.ui.graphics.drawscope.DrawScope
import androidx.compose.ui.graphics.drawscope.Stroke
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.dp
import io.github.ronganam.dana.ui.theme.motionOff
import kotlinx.coroutines.delay

/** How far Dana's eyes are open (1 to 0): she blinks now and then while on screen, never with motion off. */
@Composable
fun rememberBlink(): State<Float> {
    val open = remember { Animatable(1f) }
    val still = motionOff()
    LaunchedEffect(still) {
        while (!still) {
            delay(5200)
            open.animateTo(0.1f, tween(90))
            open.animateTo(1f, tween(130))
        }
    }
    return open.asState()
}

/**
 * Dana: the letter d with two eyes. [at] is the top left of her box, 184 × 214 at [scale] 1; [eyes] how far they are
 * open, [asleep] closed for the night.
 */
fun DrawScope.drawDana(at: Offset, scale: Float, body: Color, eye: Color, eyes: Float = 1f, asleep: Boolean = false) {
    fun p(x: Float, y: Float) = Offset(at.x + x * scale, at.y + y * scale)
    drawRoundRect(body, p(128f, 8f), Size(48f * scale, 206f * scale), CornerRadius(24f * scale))
    drawCircle(body, 76f * scale, p(92f, 138f))
    for (x in listOf(68f, 116f)) {
        if (asleep) {
            val lid = Path().apply {
                moveTo(p(x - 17f, 130f).x, p(x - 17f, 130f).y)
                quadraticTo(p(x, 146f).x, p(x, 146f).y, p(x + 17f, 130f).x, p(x + 17f, 130f).y)
            }
            drawPath(lid, eye, style = Stroke(9f * scale, cap = StrokeCap.Round))
        } else {
            val h = 38f * eyes
            drawOval(eye, p(x - 13f, 130f - h / 2), Size(26f * scale, h * scale))
        }
    }
}

/** Dana by herself, [size] tall (a header, an empty page, the talk button). */
@Composable
fun DanaFigure(body: Color, eye: Color, modifier: Modifier = Modifier, size: Dp = 40.dp, asleep: Boolean = false) {
    val blink = rememberBlink()
    Canvas(modifier.size(size)) {
        val scale = this.size.height / 222f
        drawDana(Offset((this.size.width - 192f * scale) / 2, 0f), scale, body, eye, blink.value, asleep)
    }
}
