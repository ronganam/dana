package io.github.ronganam.dana.widgets

import android.content.Context
import android.content.Intent
import android.graphics.Bitmap
import android.os.SystemClock
import android.widget.RemoteViews
import androidx.compose.runtime.Composable
import androidx.compose.runtime.staticCompositionLocalOf
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.Size
import androidx.compose.ui.graphics.Canvas
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.ImageBitmap
import androidx.compose.ui.graphics.asAndroidBitmap
import androidx.compose.ui.graphics.drawscope.CanvasDrawScope
import androidx.compose.ui.graphics.drawscope.DrawScope
import androidx.compose.ui.graphics.drawscope.scale
import androidx.compose.ui.graphics.toArgb
import androidx.compose.ui.unit.Density
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.LayoutDirection
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.glance.GlanceModifier
import androidx.glance.Image
import androidx.glance.ImageProvider
import androidx.glance.LocalContext
import androidx.glance.action.Action
import androidx.glance.action.clickable
import androidx.glance.appwidget.AndroidRemoteViews
import androidx.glance.appwidget.action.actionStartActivity
import androidx.glance.appwidget.cornerRadius
import androidx.glance.background
import androidx.glance.color.ColorProvider
import androidx.glance.layout.Alignment
import androidx.glance.layout.Box
import androidx.glance.layout.Row
import androidx.glance.layout.Spacer
import androidx.glance.layout.fillMaxSize
import androidx.glance.layout.fillMaxWidth
import androidx.glance.layout.height
import androidx.glance.layout.padding
import androidx.glance.layout.size
import androidx.glance.layout.width
import androidx.glance.semantics.contentDescription
import androidx.glance.semantics.semantics
import androidx.glance.text.FontWeight
import androidx.glance.text.Text
import androidx.glance.text.TextStyle
import androidx.glance.unit.ColorProvider as GlanceColor
import io.github.ronganam.dana.EXTRA_OPEN_SCREEN
import io.github.ronganam.dana.MainActivity
import io.github.ronganam.dana.R
import io.github.ronganam.dana.ui.theme.DanaHues
import io.github.ronganam.dana.ui.theme.Hue
import io.github.ronganam.dana.ui.theme.ThemeMode
import io.github.ronganam.dana.ui.theme.Tone
import io.github.ronganam.dana.ui.theme.ToneScheme
import java.time.LocalDateTime
import java.time.ZoneId

/** How the widgets look now: the day's [tone], [dark] as the app's theme setting says (null: as the system is). */
data class WidgetLook(val tone: Tone, val dark: Boolean?) {
    companion object {
        fun of(tone: Tone, mode: ThemeMode) = WidgetLook(tone, when (mode) {
            ThemeMode.DAY -> tone == Tone.NIGHT
            ThemeMode.LIGHT -> false
            ThemeMode.DARK -> true
            ThemeMode.SYSTEM -> null
        })
    }
}

internal val LocalLook = staticCompositionLocalOf { WidgetLook(Tone.DAY, null) }

/** The widgets' colours: the app's own roles (docs/design.md) in the tone of the moment. */
internal object W {
    @Composable
    private fun pick(of: (ToneScheme) -> Color): GlanceColor {
        val look = LocalLook.current
        val light = of(look.tone.light)
        val dark = of(look.tone.dark)
        return when (look.dark) { null -> ColorProvider(light, dark); true -> ColorProvider(dark, dark); false -> ColorProvider(light, light) }
    }

    @Composable
    private fun hue(day: Color, night: Color): GlanceColor = when (LocalLook.current.dark) {
        null -> ColorProvider(day, night); true -> ColorProvider(night, night); false -> ColorProvider(day, day)
    }

    val surface: GlanceColor @Composable get() = pick { it.material.surfaceContainerLow }
    val surfaceHigh: GlanceColor @Composable get() = pick { it.material.surfaceContainerHighest }
    val ink: GlanceColor @Composable get() = pick { it.circuit.ink }
    val inkSoft: GlanceColor @Composable get() = pick { it.circuit.inkSoft }
    val mute: GlanceColor @Composable get() = pick { it.circuit.mute }
    val accent: GlanceColor @Composable get() = pick { it.circuit.accent }
    val filled: GlanceColor @Composable get() = pick { it.circuit.accentFilled }
    val onFilled: GlanceColor @Composable get() = pick { it.circuit.onAccentFilled }
    val tonal: GlanceColor @Composable get() = pick { it.circuit.accentTonal }
    val onTonal: GlanceColor @Composable get() = pick { it.circuit.onAccentTonal }
    val danger: GlanceColor @Composable get() = hueText(Hue.ROSE)
    /** Needs you (EMBER): the only warm colour. */
    val warm: GlanceColor @Composable get() = hueText(Hue.EMBER)

    /** A hue as text: the day value darkened to keep 4.5:1 (as `DanaHues.text`), the night value as it is. */
    @Composable fun hueText(hue: Hue): GlanceColor = hue(DanaHues(dark = false).text(hue), hue.dark)
    /** A hue's tint (12% day, 14% night) for a tile behind letters. */
    @Composable fun hueTint(hue: Hue): GlanceColor = hue(hue.light.copy(alpha = 0.12f), hue.dark.copy(alpha = 0.14f))

    /** The scheme to draw a picture with ([dark] when the system decides). */
    @Composable
    fun scheme(): ToneScheme {
        val look = LocalLook.current
        val night = look.dark ?: (LocalContext.current.resources.configuration.uiMode and android.content.res.Configuration.UI_MODE_NIGHT_MASK == android.content.res.Configuration.UI_MODE_NIGHT_YES)
        return if (night) look.tone.dark else look.tone.light
    }
}

/** Three sizes on a widget: what it is about ([BIG]), a line ([LINE]), what goes with it ([SMALL]). */
internal const val BIG = 24
internal const val LINE = 15
internal const val SMALL = 13

@Composable
internal fun style(color: GlanceColor = W.ink, size: Int = LINE, bold: Boolean = false) =
    TextStyle(color = color, fontSize = size.sp, fontWeight = if (bold) FontWeight.Medium else FontWeight.Normal)

internal fun openApp(context: Context, extras: Intent.() -> Unit = {}) =
    Intent(context, MainActivity::class.java)
        .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_CLEAR_TOP)
        .apply(extras)

/** A place of the app; the route is in the data too, so two buttons of one widget never share an intent. */
internal fun screen(context: Context, route: String) =
    openApp(context) { putExtra(EXTRA_OPEN_SCREEN, route); action = "io.github.ronganam.dana.WIDGET.$route" }

@Composable
internal fun Card(onClick: Intent? = null, padding: Dp = 16.dp, content: @Composable () -> Unit) {
    var m = GlanceModifier.fillMaxSize().background(W.surface).cornerRadius(24.dp).padding(horizontal = padding, vertical = 12.dp)
    if (onClick != null) m = m.clickable(actionStartActivity(onClick))
    Box(modifier = m) { content() }
}

@Composable
internal fun Header(title: String, trailing: String = "", trailingColor: GlanceColor = W.mute, onClick: Intent? = null) {
    var m = GlanceModifier.fillMaxWidth()
    if (onClick != null) m = m.clickable(actionStartActivity(onClick))
    Row(modifier = m.height(40.dp), verticalAlignment = Alignment.CenterVertically) {
        Text(title, style = style(W.ink, LINE, bold = true), modifier = GlanceModifier.defaultWeight())
        if (trailing.isNotEmpty()) Text(trailing, style = style(trailingColor, SMALL, bold = true))
    }
}

@Composable
internal fun Muted(text: String) = Text(text, style = style(W.inkSoft, LINE), maxLines = 3)

/** A round 48dp tap target with a glyph ("☎" to call). */
@Composable
internal fun Tap(label: String, action: Action, color: GlanceColor = W.inkSoft) {
    Box(
        modifier = GlanceModifier.size(48.dp).cornerRadius(24.dp).clickable(action),
        contentAlignment = Alignment.Center,
    ) { Text(label, style = style(color, 18, bold = true)) }
}

/** A button: a 38dp pill that is tapped a little beyond it. */
@Composable
internal fun Pill(label: String, action: Action, back: GlanceColor = W.tonal, ink: GlanceColor = W.onTonal) {
    Box(GlanceModifier.height(44.dp).clickable(action), contentAlignment = Alignment.Center) {
        Box(GlanceModifier.height(38.dp).cornerRadius(19.dp).background(back).padding(horizontal = 18.dp), contentAlignment = Alignment.Center) {
            Text(label, style = style(ink, LINE, bold = true), maxLines = 1)
        }
    }
}

@Composable internal fun Gap(width: Dp = 8.dp) = Spacer(GlanceModifier.width(width))

/** The first letter of who it is from, on their hue (the same one as in the app). */
@Composable
internal fun Initial(name: String, letters: String = name.trim().firstOrNull { it.isLetterOrDigit() }?.uppercase().orEmpty(), size: Dp = 36.dp) {
    val hue = io.github.ronganam.dana.ui.theme.hueForName(name)
    Box(GlanceModifier.size(size).cornerRadius(size / 2).background(W.hueTint(hue)), contentAlignment = Alignment.Center) {
        Text(letters, style = style(W.hueText(hue), LINE, bold = true))
    }
}

/** A picture drawn in dp by the app's own drawing code, for what RemoteViews cannot draw. */
internal fun picture(context: Context, width: Dp, height: Dp, draw: DrawScope.(w: Float, h: Float) -> Unit): Bitmap {
    val density = context.resources.displayMetrics.density
    val image = ImageBitmap((width.value * density).toInt().coerceAtLeast(1), (height.value * density).toInt().coerceAtLeast(1))
    CanvasDrawScope().draw(Density(density), LayoutDirection.Ltr, Canvas(image), Size(image.width.toFloat(), image.height.toFloat())) {
        scale(density, Offset.Zero) { draw(width.value, height.value) }
    }
    return image.asAndroidBitmap()
}

@Composable
internal fun Picture(bitmap: Bitmap, words: String? = null, modifier: GlanceModifier = GlanceModifier.fillMaxSize()) =
    Image(ImageProvider(bitmap), contentDescription = words, modifier = modifier, contentScale = androidx.glance.layout.ContentScale.FillBounds)

/** How many lines [text] takes [width] wide, as the home screen will break it (the system's font, at the user's text size). */
internal fun lineCount(context: Context, text: String, width: Dp, size: Int, bold: Boolean = false): Int {
    val metrics = context.resources.displayMetrics
    val paint = android.text.TextPaint().apply {
        textSize = android.util.TypedValue.applyDimension(android.util.TypedValue.COMPLEX_UNIT_SP, size.toFloat(), metrics)
        if (bold) typeface = android.graphics.Typeface.create("sans-serif-medium", android.graphics.Typeface.NORMAL)
    }
    // A little narrower than it is: a launcher's font may be a little wider than the app's.
    val room = (width.value * metrics.density * 0.96f).toInt().coerceAtLeast(1)
    return android.text.StaticLayout.Builder.obtain(text, 0, text.length, paint, room).build().lineCount
}

/** How far the drawn minute is from the real one: only a preview draws another time than now. */
internal val LocalShift = staticCompositionLocalOf { 0L }

/** The time left until [to]. Within the hour it counts by itself: the home screen runs it, nothing has to redraw. Before that, seconds say nothing. */
@Composable
internal fun Countdown(to: LocalDateTime, color: Color, size: Int = LINE, format: String = "in %s", modifier: GlanceModifier = GlanceModifier) {
    val context = LocalContext.current
    val left = to.atZone(ZoneId.systemDefault()).toInstant().toEpochMilli() - System.currentTimeMillis() - LocalShift.current
    if (left > 60 * 60_000L) {
        Text(format.format(WidgetDay.hours(left / 60_000)), style = style(ColorProvider(color, color), size, bold = true), maxLines = 1, modifier = modifier)
        return
    }
    val views = RemoteViews(context.packageName, R.layout.widget_countdown).apply {
        setChronometer(R.id.countdown, SystemClock.elapsedRealtime() + left, format, true)
        setChronometerCountDown(R.id.countdown, true)
        setTextColor(R.id.countdown, color.toArgb())
        setTextViewTextSize(R.id.countdown, android.util.TypedValue.COMPLEX_UNIT_SP, size.toFloat())
    }
    // Its own height: a nested view otherwise takes all there is.
    AndroidRemoteViews(views, modifier.height((size * 1.4f * context.resources.configuration.fontScale).dp))
}

internal fun GlanceModifier.says(words: String) = semantics { contentDescription = words }
