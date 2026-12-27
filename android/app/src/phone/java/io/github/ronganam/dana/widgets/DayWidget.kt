package io.github.ronganam.dana.widgets

import android.content.Context
import android.util.Log
import android.widget.Toast
import androidx.compose.runtime.Composable
import androidx.compose.ui.geometry.CornerRadius
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.Size
import androidx.compose.ui.graphics.drawscope.DrawScope
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.dp
import androidx.glance.GlanceId
import androidx.glance.GlanceModifier
import androidx.glance.LocalContext
import androidx.glance.LocalSize
import androidx.glance.action.ActionParameters
import androidx.glance.action.actionParametersOf
import androidx.glance.action.clickable
import androidx.glance.appwidget.action.ActionCallback
import androidx.glance.appwidget.action.actionRunCallback
import androidx.glance.appwidget.action.actionStartActivity
import androidx.glance.appwidget.cornerRadius
import androidx.glance.background
import androidx.glance.layout.Alignment
import androidx.glance.layout.Box
import androidx.glance.layout.Column
import androidx.glance.layout.Row
import androidx.glance.layout.Spacer
import androidx.glance.layout.fillMaxSize
import androidx.glance.layout.fillMaxWidth
import androidx.glance.layout.height
import androidx.glance.layout.padding
import androidx.glance.layout.width
import androidx.glance.text.Text
import androidx.glance.text.TextAlign
import io.github.ronganam.dana.data.models.DayTrackData
import io.github.ronganam.dana.data.models.FreeTime
import io.github.ronganam.dana.data.models.Triggers
import io.github.ronganam.dana.data.network.ServerConfig
import io.github.ronganam.dana.data.network.TaskChanges
import io.github.ronganam.dana.ui.components.isolate
import io.github.ronganam.dana.ui.components.quoted
import io.github.ronganam.dana.ui.screens.day.DayModel
import io.github.ronganam.dana.ui.screens.day.TrackLayout
import io.github.ronganam.dana.ui.screens.reminders.formatTrigger
import io.github.ronganam.dana.ui.screens.reminders.parseTriggerTime
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import java.time.Duration

/**
 * The day to scale (docs/design.md, "The track"): the top edge is now, an hour is as tall as the next, so what is left
 * of the day, how tight it is and how much of it is free are seen before a word is read. Free time offers what could
 * go in it, put there with one tap. One row high it lies on its side.
 */
class DayWidget : DayGlance() {
    @Composable
    override fun Draw(s: WidgetState) {
        val size = LocalSize.current
        val context = LocalContext.current
        val track = WidgetDay.track(s.payload?.line, s.now)
        Card(onClick = screen(context, "now"), padding = 0.dp) {
            when {
                track == null -> Box(GlanceModifier.fillMaxSize().padding(horizontal = 16.dp), contentAlignment = Alignment.CenterStart) { Muted("Open Dana to see your day here.") }
                size.height < 110.dp -> Strip(track, size.width - 32.dp, size.height - 24.dp)
                else -> Tall(s, track, size.width, size.height - 24.dp)
            }
        }
    }

    // --- Standing -----------------------------------------------------------------------------

    @Composable
    private fun Tall(s: WidgetState, whole: DayTrackData, width: Dp, height: Dp) {
        val over = (if (whole.today) emptyList() else listOf("Tomorrow")) + if (whole.today) WidgetDay.allDay(s.payload?.line, s.now) else emptyList()
        val head = if (over.isEmpty()) 0f else HEAD
        val room = height.value - head
        // An hour is never too little to be read: what doesn't fit is said in words.
        val hours = ((room - TrackLayout.PAD * 2) / MIN_HOUR).toLong().coerceAtLeast(2)
        val to = minOf(whole.to, whole.from.plusHours(hours))
        val rest = whole.blocks.count { !it.start.isBefore(to) }
        val track = whole.copy(to = to, blocks = whole.blocks.filter { it.start.isBefore(to) }.map { b -> if (b.end?.isAfter(to) == true) b.copy(end = to) else b },
            free = whole.free.filter { it.from.isBefore(to) }.map { f -> if (f.to.isAfter(to)) f.copy(to = to) else f })
        val per = ((room - TrackLayout.PAD * 2) / (Duration.between(track.from, track.to).toMinutes() / 60f))
        val layout = TrackLayout(track, per, ROW)
        val scheme = W.scheme()
        val context = LocalContext.current
        val art = picture(context, width, room.dp) { w, _ -> track(layout, scheme, w) }
        Column(GlanceModifier.fillMaxSize()) {
            if (over.isNotEmpty()) Box(GlanceModifier.fillMaxWidth().height(HEAD.dp).padding(horizontal = 16.dp), contentAlignment = Alignment.CenterStart) {
                Text(over.joinToString(" · ") { isolate(it) }, style = style(W.inkSoft, SMALL, bold = true), maxLines = 1)
            }
            Box(GlanceModifier.fillMaxWidth().height(room.dp)) {
                Picture(art, words = spoken(track))
                // Glance takes ten children to a box: the hours, the lines and the free time are a box each.
                Box(GlanceModifier.fillMaxSize()) {
                    val every = when { per >= 22 -> 1; per >= 13 -> 2; else -> 3 }
                    layout.hours.filter { it.hour % every == 0 && it.y + 8 < room && it.y > 6 }.take(10).forEach { h ->
                        Box(GlanceModifier.fillMaxSize().padding(top = (h.y - 8).coerceAtLeast(0f).dp), contentAlignment = Alignment.TopStart) {
                            Text("%02d".format(h.hour), style = androidx.glance.text.TextStyle(color = W.mute, fontSize = style().fontSize?.let { 12.spx }, textAlign = TextAlign.End), modifier = GlanceModifier.width(30.dp))
                        }
                    }
                }
                Box(GlanceModifier.fillMaxSize()) {
                    layout.gaps.filter { it.bottom - it.top >= ROW }.take(6).forEach { g -> Free(s, g.free, g.top, g.bottom - g.top, width) }
                }
                Box(GlanceModifier.fillMaxSize()) {
                    val shown = layout.rows.filter { it.lineTop + ROW <= room + 4 }.take(10)
                    shown.forEachIndexed { i, r ->
                        val b = r.entry.first
                        // A long title goes on in a second line where nothing else stands.
                        val below = shown.getOrNull(i + 1)?.lineTop ?: room
                        val free = layout.gaps.firstOrNull { it.top >= r.lineTop }?.top ?: room
                        val two = minOf(below, free) - r.lineTop >= ROW * 2
                        Box(GlanceModifier.fillMaxSize().padding(start = TEXT.dp, top = r.lineTop.coerceAtLeast(0f).dp, end = 12.dp), contentAlignment = Alignment.TopStart) {
                            Row(if (two) GlanceModifier else GlanceModifier.height(ROW.dp), verticalAlignment = if (two) Alignment.Top else Alignment.CenterVertically) {
                                val more = if (i == shown.lastIndex) rest + (layout.rows.size - shown.size) else 0
                                val time = when { b.on -> b.end?.let { "to ${(whole.blocks.first { x -> x.key == b.key }.end ?: it).format(HM)}" }.orEmpty(); b.about -> "about ${b.start.format(HM)}"; else -> b.start.format(HM) }
                                Text(time, style = style(W.accent, SMALL, bold = true), maxLines = 1)
                                Gap(7.dp)
                                val words = r.entry.blocks.joinToString(", ") { isolate(it.title) }
                                Text(words, style = style(W.ink, LINE - 1, bold = b.kind == "event"), maxLines = if (two) 2 else 1, modifier = GlanceModifier.defaultWeight())
                                if (more > 0) Text("+$more", style = style(W.inkSoft, SMALL), maxLines = 1)
                            }
                        }
                    }
                }
            }
        }
    }

    /** Free time says how long it is and, with the room, what could go there: a tap puts it at its start. */
    @Composable
    private fun Free(s: WidgetState, f: FreeTime, top: Float, height: Float, width: Dp) {
        val fit = f.fits.firstOrNull { it.ref?.type == "task" }
        val at = DayModel.placeAt(f, s.now)
        val offer = fit != null && at != null && height >= OFFER
        Box(GlanceModifier.fillMaxSize().padding(start = TEXT.dp, top = top.dp, end = 12.dp), contentAlignment = Alignment.TopStart) {
            Column(GlanceModifier.height(height.dp).fillMaxWidth(), verticalAlignment = Alignment.CenterVertically) {
                Text(f.words, style = style(W.inkSoft, SMALL, bold = true), maxLines = 1)
                val put: @Composable () -> Unit = {
                    Box(GlanceModifier.height(34.dp).cornerRadius(17.dp).background(W.surface).padding(horizontal = 12.dp).clickable(
                        actionRunCallback<PlaceAction>(actionParametersOf(KeyId to fit!!.ref!!.id, KeyTitle to fit.title, KeyAt to formatTrigger(at!!)))
                    ).says("Put ${fit.title} at ${at.format(HM)}"), contentAlignment = Alignment.Center) {
                        Text("At ${at.format(HM)}", style = style(W.accent, SMALL, bold = true), maxLines = 1)
                    }
                }
                if (offer && width < 260.dp && height >= OFFER + 34) {
                    Text(isolate(fit!!.title), style = style(W.ink, SMALL), maxLines = 1)
                    Spacer(GlanceModifier.height(4.dp))
                    put()
                } else if (offer) Row(verticalAlignment = Alignment.CenterVertically) {
                    Text(isolate(fit!!.title), style = style(W.ink, SMALL), maxLines = if (height >= OFFER + 16) 2 else 1, modifier = GlanceModifier.width(width - (TEXT + 12 + 12 + 84).dp))
                    Gap()
                    put()
                }
            }
        }
    }

    private fun DrawScope.track(layout: TrackLayout, c: io.github.ronganam.dana.ui.theme.ToneScheme, w: Float) {
        val rail = c.circuit.accentTonal
        drawRoundRect(rail, Offset(RAIL + 4, 0f), Size(4f, layout.height), CornerRadius(2f))
        layout.gaps.forEach { g -> drawRoundRect(c.material.surfaceContainerHighest.copy(alpha = 0.55f), Offset(TEXT - 8, g.top), Size(w - TEXT - 2, g.bottom - g.top), CornerRadius(12f)) }
        layout.rows.forEach { r ->
            val b = r.entry.first
            if (b.end == null) drawCircle(c.circuit.accent, 5f, Offset(RAIL + 6, r.top + TrackLayout.POINT / 2))
            else {
                val lane = 12f / b.lanes
                drawRoundRect(if (b.about) c.circuit.accent.copy(alpha = 0.45f) else c.circuit.accent, Offset(RAIL + lane * b.lane, r.top), Size(lane - if (b.lanes > 1) 1f else 0f, (r.bottom - r.top).coerceAtLeast(5f)), CornerRadius(minOf(5f, lane / 2)))
            }
            // A line pushed away from its time keeps a wire to it.
            val mid = r.lineTop + ROW / 2
            val anchor = if (b.end == null) r.top + TrackLayout.POINT / 2 else mid.coerceIn(r.top + 2, maxOf(r.top + 2, r.bottom - 2))
            if (kotlin.math.abs(mid - anchor) > 6) drawLine(c.circuit.wireRaised, Offset(RAIL + 13, anchor), Offset(TEXT - 3, mid), 1.2f)
        }
    }

    private fun spoken(t: DayTrackData) = t.blocks.joinToString(". ") { "${DayModel.blockWhen(it)} ${it.title}" }.ifEmpty { "Nothing more today" }

    // --- Lying ------------------------------------------------------------------------------------

    /** One row: the hours along it, a block as wide as it lasts, and in words only what is next. */
    @Composable
    private fun Strip(track: DayTrackData, width: Dp, height: Dp) {
        val next = track.blocks.firstOrNull { it.on } ?: track.blocks.firstOrNull()
        val scheme = W.scheme()
        val context = LocalContext.current
        val total = Duration.between(track.from, track.to).toMinutes().toFloat()
        val bar = picture(context, width, 14.dp) { w, h ->
            drawRoundRect(scheme.circuit.accentTonal, Offset(0f, h / 2 - 3), Size(w, 6f), CornerRadius(3f))
            track.blocks.forEach { b ->
                val x = Duration.between(track.from, b.start).toMinutes() / total * w
                val end = b.end
                if (end == null) drawCircle(scheme.circuit.accent, 4.5f, Offset(x.coerceIn(5f, w - 5), h / 2))
                else drawRoundRect(scheme.circuit.accent.copy(alpha = if (b.about) 0.45f else 1f), Offset(x, 0f), Size(maxOf(5f, Duration.between(b.start, end).toMinutes() / total * w - 1), h), CornerRadius(5f))
            }
        }
        Column(GlanceModifier.fillMaxSize().padding(horizontal = 16.dp), verticalAlignment = Alignment.CenterVertically) {
            Text(
                when {
                    next == null -> if (track.today) "Nothing more today" else "Nothing on tomorrow"
                    next.on -> "${isolate(next.title)} until ${next.end!!.format(HM)}"
                    else -> (if (track.today) "" else "Tomorrow ") + "${next.start.format(HM)} ${isolate(next.title)}"
                }, style = style(W.ink, LINE, bold = true), maxLines = 1
            )
            Box(GlanceModifier.padding(top = 6.dp)) { Picture(bar, spoken(track), GlanceModifier.width(width).height(14.dp)) }
            if (height >= 56.dp) Row(GlanceModifier.width(width)) {
                Text(track.from.format(HM), style = style(W.mute, 12), modifier = GlanceModifier.defaultWeight())
                Text(track.to.format(HM), style = style(W.mute, 12))
            }
        }
    }

    private companion object {
        const val ROW = 20f
        const val HEAD = 22f
        /** The least an hour may be. */
        const val MIN_HOUR = 19f
        const val RAIL = 38f
        const val TEXT = 62f
        /** Free time this tall has room for what could go there. */
        const val OFFER = 56f
    }
}

private val Int.spx get() = androidx.compose.ui.unit.TextUnit(this.toFloat(), androidx.compose.ui.unit.TextUnitType.Sp)
internal val KeyTitle = ActionParameters.Key<String>("title")
internal val KeyAt = ActionParameters.Key<String>("at")

/** Puts a reminder without a time into the free time it was offered for. */
class PlaceAction : ActionCallback {
    override suspend fun onAction(context: Context, glanceId: GlanceId, parameters: ActionParameters) {
        val id = parameters[KeyId] ?: return
        val at = parameters[KeyAt] ?: return
        val title = parameters[KeyTitle].orEmpty()
        val ok = try {
            ServerConfig.load(context).api().tasks.update(id, TaskChanges(triggers = Triggers(time = at)))
        } catch (e: CancellationException) {
            throw e
        } catch (e: Exception) {
            Log.w("DayWidget", "Not placed", e); false
        }
        val time = parseTriggerTime(at)?.format(HM).orEmpty()
        withContext(Dispatchers.Main) { Toast.makeText(context, if (ok) "${quoted(title)} at $time" else "Couldn't reach Dana. Nothing changed.", Toast.LENGTH_SHORT).show() }
        WidgetStore.refresh(context, after = 300)
    }
}
