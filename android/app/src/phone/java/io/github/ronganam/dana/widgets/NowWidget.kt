package io.github.ronganam.dana.widgets

import android.content.Context
import android.content.Intent
import android.net.Uri
import androidx.compose.runtime.Composable
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.unit.DpSize
import androidx.compose.ui.unit.dp
import androidx.glance.GlanceId
import androidx.glance.GlanceModifier
import androidx.glance.LocalContext
import androidx.glance.LocalSize
import androidx.glance.action.clickable
import androidx.glance.appwidget.GlanceAppWidget
import androidx.glance.appwidget.LinearProgressIndicator
import androidx.glance.appwidget.SizeMode
import androidx.glance.appwidget.action.actionStartActivity
import androidx.glance.appwidget.cornerRadius
import androidx.glance.appwidget.provideContent
import androidx.glance.background
import androidx.glance.color.ColorProvider
import androidx.glance.layout.Alignment
import androidx.glance.layout.Box
import androidx.glance.layout.Column
import androidx.glance.layout.Row
import androidx.glance.layout.Spacer
import androidx.glance.layout.fillMaxSize
import androidx.glance.layout.height
import androidx.glance.layout.padding
import androidx.glance.layout.width
import androidx.compose.ui.unit.Dp
import androidx.glance.text.Text
import io.github.ronganam.dana.ui.components.isolate
import io.github.ronganam.dana.ui.screens.day.drawDayScene
import java.time.Duration
import java.time.format.DateTimeFormatter

internal val HM: DateTimeFormatter = DateTimeFormatter.ofPattern("HH:mm")

/** A widget of the day: drawn from [WidgetStore], for the minute it is, in the tone of the moment. */
abstract class DayGlance : GlanceAppWidget() {
    override val sizeMode: SizeMode = SizeMode.Exact

    @Composable abstract fun Draw(s: WidgetState)

    override suspend fun provideGlance(context: Context, id: GlanceId) {
        WidgetStore.load(context)
        provideContent {
            // Read inside the composition: a session kept alive after a tap draws from the state, not from values read once.
            val s by WidgetStore.state.collectAsState()
            Themed(s)
        }
    }

    @Composable
    fun Themed(s: WidgetState) = CompositionLocalProvider(LocalLook provides s.look) { Draw(s) }

    /** How big it is in the widget picker, which gives a preview no size of its own. */
    protected open val sample: DpSize = DpSize(300.dp, 150.dp)

    /** What the widget picker shows: a made-up day. */
    override suspend fun providePreview(context: Context, widgetCategory: Int) = provideContent {
        val s = WidgetSample.state()
        CompositionLocalProvider(LocalSize provides sample, LocalShift provides WidgetSample.shift(s.now)) { Preview(s) }
    }

    @Composable protected open fun Preview(s: WidgetState) = Themed(s)
}

/**
 * Now: the Day's one sentence over its scene, as big as it is placed. What begins within the hour counts down, what is
 * on shows how much of it has passed, and it has the one button that belongs to it (Directions, Join).
 */
class NowWidget : DayGlance() {
    @Composable
    override fun Draw(s: WidgetState) {
        val context = LocalContext.current
        val size = LocalSize.current
        val m = s.moment
        val colors = m.tone.colors
        val ink = ColorProvider(colors.onSky, colors.onSky)
        val tall = size.height >= 130.dp
        val wide = size.width >= 280.dp
        // The scene's figures need a side of their own; four cells wide they would stand behind the words.
        val figures = tall && size.width >= 380.dp
        Box(GlanceModifier.fillMaxSize().cornerRadius(24.dp).clickable(actionStartActivity(screen(context, m.open)))) {
            Picture(scene(context, m, size, figures = figures))
            Column(GlanceModifier.fillMaxSize().padding(horizontal = 18.dp, vertical = if (tall) 14.dp else 8.dp), verticalAlignment = if (tall) Alignment.Top else Alignment.CenterVertically) {
                // A scene keeps its end of the widget free of words.
                val room: Dp = if (figures) size.width * 0.55f else if (wide && m.countTo != null) size.width - 36.dp - 116.dp else size.width - 36.dp
                val words = GlanceModifier.width(room)
                // A long title is two smaller lines rather than one cut short.
                val long = lineCount(context, m.title, room, if (tall) BIG else 18, bold = true) > 1
                val big = if (tall) (if (wide) (if (long) 18 else BIG) else 20) else if (long) LINE else 18
                Text(m.title, style = style(ink, big, bold = true), maxLines = if (tall) 2 else 1, modifier = words)
                if (m.text.isNotBlank()) Text(m.text, style = style(ink, if (tall) LINE else SMALL), maxLines = if (tall && !wide) 2 else 1, modifier = words)
                if (tall) Under(s, m, wide, colors.onSky)
            }
            if (!tall && wide && m.countTo != null) Box(GlanceModifier.fillMaxSize().padding(end = 16.dp), contentAlignment = Alignment.CenterEnd) { Chip(m, colors) }
        }
    }

    /** Under the sentence: how long until or how much is left, the button, or what else is good to have at hand. */
    @Composable
    private fun Under(s: WidgetState, m: WidgetDay.Moment, wide: Boolean, onSky: Color) {
        val context = LocalContext.current
        Spacer(GlanceModifier.height(8.dp))
        val from = m.from
        val to = m.to
        if (from != null && to != null) {
            val total = Duration.between(from, to).toMinutes().coerceAtLeast(1)
            val done = Duration.between(from, s.now).toMinutes().toFloat() / total
            val left = total - Duration.between(from, s.now).toMinutes()
            Row(verticalAlignment = Alignment.CenterVertically) {
                LinearProgressIndicator(
                    done.coerceIn(0.02f, 1f), GlanceModifier.width(if (wide) 150.dp else 80.dp).height(6.dp).cornerRadius(3.dp),
                    color = ColorProvider(onSky, onSky), backgroundColor = ColorProvider(onSky.copy(alpha = 0.22f), onSky.copy(alpha = 0.22f))
                )
                Gap()
                Text(if (left >= 90) "${left / 60} h ${left % 60} min left" else "$left min left", style = style(ColorProvider(onSky, onSky), SMALL, bold = true), maxLines = 1)
            }
        }
        Row(verticalAlignment = Alignment.CenterVertically) {
            if (m.countTo != null) { Chip(m, m.tone.colors); Gap(6.dp) }
            val white = ColorProvider(Color.White, Color.White)
            val accent = ColorProvider(m.tone.colors.accent, m.tone.colors.accent)
            when (m.act) {
                WidgetDay.Act.NAVIGATE -> Pill("Directions", actionStartActivity(directions(m.target)), white, accent)
                WidgetDay.Act.JOIN -> Pill("Join", actionStartActivity(link(m.target)), white, accent)
                WidgetDay.Act.OPEN -> Pill("Open", actionStartActivity(screen(context, m.target)), white, accent)
                null -> if (m.countTo == null && from == null) AtHand(s, wide, onSky)
            }
        }
    }

    /** The next departure an add-on keeps at hand: "14:27 home · platform 2". */
    @Composable
    private fun AtHand(s: WidgetState, wide: Boolean, onSky: Color) {
        val next = WidgetDay.next(s.payload, s.now, 1).firstOrNull()?.takeIf { it.source.isNotEmpty() } ?: return
        val words = listOf("${next.at.format(HM)} ${isolate(next.title)}", if (wide) next.note.substringBefore(" · ") else "").filter { it.isNotBlank() }.joinToString(" · ")
        Box(GlanceModifier.height(32.dp).cornerRadius(16.dp).background(ColorProvider(onSky.copy(alpha = 0.12f), onSky.copy(alpha = 0.12f))).padding(horizontal = 12.dp), contentAlignment = Alignment.Center) {
            Text(words, style = style(ColorProvider(onSky, onSky), SMALL, bold = true), maxLines = 1)
        }
    }

    @Composable
    private fun Chip(m: WidgetDay.Moment, colors: io.github.ronganam.dana.ui.theme.ToneColors) {
        Box(GlanceModifier.height(38.dp).cornerRadius(19.dp).background(ColorProvider(colors.accent, colors.accent)).padding(horizontal = 14.dp), contentAlignment = Alignment.Center) {
            Countdown(m.countTo!!, Color.White, LINE)
        }
    }

    private fun scene(context: Context, m: WidgetDay.Moment, size: DpSize, figures: Boolean) = picture(context, size.width, size.height) { w, h ->
        drawDayScene(if (figures) m.scene else "sky", m.tone.colors, w, h)
    }
}

internal fun directions(place: String) = Intent(Intent.ACTION_VIEW, Uri.parse("geo:0,0?q=${Uri.encode(place.replace(" ; ", ", "))}")).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
internal fun link(url: String) = Intent(Intent.ACTION_VIEW, Uri.parse(url)).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
