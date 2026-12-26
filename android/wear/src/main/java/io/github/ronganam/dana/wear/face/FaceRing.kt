package io.github.ronganam.dana.wear.face

import android.graphics.Bitmap
import android.graphics.Canvas
import android.graphics.Paint
import android.graphics.RectF
import androidx.compose.ui.graphics.toArgb
import androidx.core.graphics.createBitmap
import io.github.ronganam.dana.wear.ui.theme.DanaWear
import java.io.ByteArrayOutputStream
import java.time.Instant
import java.time.ZoneId
import kotlin.math.cos
import kotlin.math.sin

/**
 * The ring around the face: each event of the next twelve hours is an arc where a clock's hour hand
 * will pass, each reminder with a time a dot. The hours' marks and the moving hour itself are the
 * face's own (`watchface.xml`); the sizes are in its 450 units and match them.
 */
object FaceRing {
    private const val SIZE = 450f
    private const val RADIUS = 214f
    private const val WIDTH = 9f
    /** Between two events that touch, in degrees. */
    private const val GAP = 1.6f

    /** The hour hand's angle at [ms], in degrees from twelve o'clock. */
    fun angle(ms: Long, zone: ZoneId): Float = Instant.ofEpochMilli(ms).atZone(zone).let { (it.hour % 12) * 30f + it.minute * 0.5f }

    fun png(arcs: List<RingArc>, points: List<Long>, zone: ZoneId, px: Int): ByteArray {
        val bitmap = createBitmap(px, px)
        val canvas = Canvas(bitmap)
        canvas.scale(px / SIZE, px / SIZE)
        val paint = Paint(Paint.ANTI_ALIAS_FLAG).apply { style = Paint.Style.STROKE; strokeCap = Paint.Cap.ROUND; color = DanaWear.Sky.toArgb() }
        for (a in arcs) {
            val r = if (a.lane == 0) RADIUS else RADIUS - WIDTH - 2f
            paint.strokeWidth = if (a.lane == 0) WIDTH else WIDTH * 0.6f
            // Round ends stick out by half the width: take them off, so an hour is an hour.
            val cap = Math.toDegrees((paint.strokeWidth / 2 / r).toDouble()).toFloat()
            val sweep = (a.end - a.start) / 120_000f - 2 * cap - GAP
            canvas.drawArc(RectF(SIZE / 2 - r, SIZE / 2 - r, SIZE / 2 + r, SIZE / 2 + r), angle(a.start, zone) - 90f + cap + GAP / 2, maxOf(sweep, 0.1f), false, paint)
        }
        val dot = Paint(Paint.ANTI_ALIAS_FLAG)
        for (p in points) {
            val at = Math.toRadians(angle(p, zone) - 90.0)
            val x = SIZE / 2 + RADIUS * cos(at).toFloat()
            val y = SIZE / 2 + RADIUS * sin(at).toFloat()
            // A dark edge keeps it apart from an event under it.
            canvas.drawCircle(x, y, 9f, dot.apply { color = DanaWear.Canvas.toArgb() })
            canvas.drawCircle(x, y, 6f, dot.apply { color = DanaWear.Amber.toArgb() })
        }
        return ByteArrayOutputStream().also { bitmap.compress(Bitmap.CompressFormat.PNG, 100, it) }.toByteArray().also { bitmap.recycle() }
    }
}
