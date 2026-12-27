package io.github.ronganam.dana.wear.face

import android.graphics.Bitmap
import android.graphics.Canvas
import android.graphics.Paint
import androidx.compose.ui.graphics.toArgb
import androidx.core.graphics.createBitmap
import io.github.ronganam.dana.wear.ui.theme.DanaWear
import java.io.ByteArrayOutputStream

/**
 * The day as a ruler, left to right from [FaceModel.FIRST_HOUR] to midnight: each event a block as long
 * as it lasts (so what is free is a gap), each reminder with a time a dot. The bar, its hours and the
 * moving mark of now are the face's own (`watchface.xml`); the sizes are in its 450 units and match them.
 */
object FaceHours {
    const val WIDTH = 360f
    const val HEIGHT = 20f

    fun png(blocks: List<HourBlock>, points: List<Float>, screenPx: Int): ByteArray {
        val scale = screenPx / 450f
        val bitmap = createBitmap((WIDTH * scale).toInt(), (HEIGHT * scale).toInt())
        val canvas = Canvas(bitmap)
        canvas.scale(scale, scale)
        val paint = Paint(Paint.ANTI_ALIAS_FLAG).apply { color = DanaWear.Sky.toArgb() }
        val lanes = blocks.any { it.lane > 0 }
        for (b in blocks) {
            // Two that touch stay two: a hair of the bar between them. The shortest is still seen.
            val left = b.start * WIDTH + 0.75f
            val right = maxOf(b.end * WIDTH - 0.75f, left + 4f)
            val overlapped = lanes && blocks.any { it !== b && it.lane != b.lane && it.start < b.end && b.start < it.end }
            val top = if (overlapped && b.lane == 1) HEIGHT / 2 + 1 else 0f
            val bottom = if (overlapped && b.lane == 0) HEIGHT / 2 - 1 else HEIGHT
            canvas.drawRoundRect(left, top, right, bottom, 4f, 4f, paint)
        }
        val dot = Paint(Paint.ANTI_ALIAS_FLAG)
        for (p in points) {
            val x = (p * WIDTH).coerceIn(5f, WIDTH - 5f)
            // A dark edge keeps it apart from an event under it.
            canvas.drawCircle(x, HEIGHT / 2, 8f, dot.apply { color = DanaWear.Surface.toArgb() })
            canvas.drawCircle(x, HEIGHT / 2, 5f, dot.apply { color = DanaWear.Amber.toArgb() })
        }
        return ByteArrayOutputStream().also { bitmap.compress(Bitmap.CompressFormat.PNG, 100, it) }.toByteArray().also { bitmap.recycle() }
    }
}
