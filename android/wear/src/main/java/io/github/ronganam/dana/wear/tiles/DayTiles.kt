package io.github.ronganam.dana.wear.tiles

import androidx.core.content.edit
import android.content.Context
import androidx.wear.protolayout.ActionBuilders
import androidx.wear.protolayout.ColorBuilders
import androidx.wear.protolayout.DimensionBuilders.dp
import androidx.wear.protolayout.DimensionBuilders.expand
import androidx.wear.protolayout.LayoutElementBuilders
import androidx.wear.protolayout.LayoutElementBuilders.LayoutElement
import androidx.wear.protolayout.ModifiersBuilders
import androidx.wear.protolayout.ResourceBuilders
import androidx.wear.protolayout.TimelineBuilders
import androidx.wear.tiles.RequestBuilders
import androidx.wear.tiles.TileBuilders.Tile
import androidx.wear.tiles.TileService
import com.google.common.util.concurrent.Futures
import com.google.common.util.concurrent.ListenableFuture
import io.github.ronganam.dana.wear.R
import io.github.ronganam.dana.wear.cards.SnapshotStore
import io.github.ronganam.dana.wear.face.FaceLine
import io.github.ronganam.dana.wear.face.FaceModel
import io.github.ronganam.dana.wear.face.LineKind
import io.github.ronganam.dana.wear.tasks.ReminderOutbox
import java.time.ZoneId

/**
 * The tiles of the day: the same agenda as the watch face ([SnapshotStore.agenda]), read by the same
 * [FaceModel]. Each is a timeline over the coming changes, so it is right when it is swiped to, with
 * the phone away too.
 */
abstract class AgendaTileService : TileService() {
    protected abstract fun build(model: FaceModel, now: Long): LayoutElement

    /** A tap on something of the tile that works in place. */
    protected open fun onClick(id: String) {}

    override fun onTileRequest(requestParams: RequestBuilders.TileRequest): ListenableFuture<Tile> {
        requestParams.currentState.lastClickableId.takeIf { it.isNotEmpty() }?.let(::onClick)
        SnapshotStore.freshen(this)
        val agenda = SnapshotStore.agenda(this).value
            ?: return Futures.immediateFuture(DanaTile.tile(DanaTile.screen(DanaTile.text(getString(R.string.open_dana_on_phone), COLOR_INK_SOFT, TILE_LINE_SP, lines = 2), DAY)))
        val model = FaceModel(agenda, ZoneId.systemDefault())
        val now = System.currentTimeMillis()
        val times = listOf(now) + model.changes(now).take(MAX_ENTRIES)
        val timeline = TimelineBuilders.Timeline.Builder()
        times.forEachIndexed { i, at ->
            val valid = TimelineBuilders.TimeInterval.Builder().setStartMillis(if (i == 0) 0 else at)
                .setEndMillis(times.getOrNull(i + 1) ?: Long.MAX_VALUE).build()
            timeline.addTimelineEntry(
                TimelineBuilders.TimelineEntry.Builder().setValidity(valid)
                    .setLayout(LayoutElementBuilders.Layout.Builder().setRoot(build(model, at)).build()).build()
            )
        }
        return Futures.immediateFuture(
            Tile.Builder().setResourcesVersion(DanaTile.RESOURCES_VERSION).setFreshnessIntervalMillis(FRESH_MS).setTileTimeline(timeline.build()).build()
        )
    }

    override fun onTileResourcesRequest(requestParams: RequestBuilders.ResourcesRequest): ListenableFuture<ResourceBuilders.Resources> = DanaTile.resources()

    /** A line in the face's own form: when, in a narrow column, and what. */
    protected fun line(l: FaceLine): LayoutElement = row(l.lead, l.title, colorOf(l.kind))

    protected fun row(lead: String, title: String, color: Int, bold: Boolean = false): LayoutElement =
        LayoutElementBuilders.Row.Builder().setWidth(expand()).setVerticalAlignment(LayoutElementBuilders.VERTICAL_ALIGN_CENTER)
            .addContent(box(LEAD_DP, LayoutElementBuilders.HORIZONTAL_ALIGN_END, DanaTile.text(lead, color, TILE_LINE_SP)))
            .addContent(space(8f))
            .addContent(
                LayoutElementBuilders.Box.Builder().setWidth(expand()).setHorizontalAlignment(LayoutElementBuilders.HORIZONTAL_ALIGN_START)
                    // Titles of any language start at the same edge, as on the face.
                    .addContent(DanaTile.text("\u200E\u2068$title\u2069", COLOR_INK, TILE_LINE_SP, bold = bold, start = true)).build()
            ).build()

    protected fun colorOf(kind: LineKind): Int = when (kind) {
        LineKind.LATE -> COLOR_WARM
        LineKind.REMINDER -> COLOR_AMBER
        LineKind.LATER, LineKind.NONE -> COLOR_INK_SOFT
        LineKind.NOW -> COLOR_ACCENT
        LineKind.EVENT -> COLOR_SKY
    }

    protected companion object {
        val DAY = DanaTile.launch("io.github.ronganam.dana.wear.day.DayActivity", "open_day")
        val REMINDERS = DanaTile.launch("io.github.ronganam.dana.wear.tasks.TasksActivity", "open_tasks")
        private const val MAX_ENTRIES = 10
        /** The ruler's mark of now moves with a new tile only. */
        private const val FRESH_MS = 15 * 60_000L
        private const val LEAD_DP = 44f

        fun space(w: Float) = LayoutElementBuilders.Spacer.Builder().setWidth(dp(w)).build()

        fun box(w: Float, align: Int, content: LayoutElement): LayoutElement =
            LayoutElementBuilders.Box.Builder().setWidth(dp(w)).setHorizontalAlignment(align).addContent(content).build()

        fun bar(w: Float, h: Float, color: Int, corner: Float = 3f): LayoutElement =
            LayoutElementBuilders.Box.Builder().setWidth(dp(w)).setHeight(dp(h)).setModifiers(
                ModifiersBuilders.Modifiers.Builder().setBackground(
                    ModifiersBuilders.Background.Builder().setColor(ColorBuilders.argb(color))
                        .setCorner(ModifiersBuilders.Corner.Builder().setRadius(dp(corner)).build()).build()
                ).build()
            ).build()
    }
}

/** Today: the ruler of the day, what is on or next, and the lines after it. A tap opens the Day. */
class TodayTileService : AgendaTileService() {
    override fun build(model: FaceModel, now: Long): LayoutElement {
        val col = DanaTile.column()
        col.addContent(ruler(model, now)).addContent(DanaTile.gap(8f))
        val next = model.next(now)
        if (next == null) col.addContent(DanaTile.text(getString(R.string.face_nothing), COLOR_INK_SOFT, TILE_LINE_SP))
        else {
            col.addContent(DanaTile.text(next.title, COLOR_INK, 17f, bold = true, lines = 2))
            if (next.detail.isNotBlank()) col.addContent(DanaTile.text(next.detail, colorOf(next.kind), TILE_LINE_SP))
        }
        val lines = model.lines(now, LINES).filter { it.kind != LineKind.NONE }
        if (lines.isNotEmpty()) col.addContent(DanaTile.gap(8f))
        lines.forEach { col.addContent(line(it)).addContent(DanaTile.gap(2f)) }
        return DanaTile.screen(col.build(), DAY)
    }

    /** The face's ruler in the tile's own shapes: the bar with its blocks and now, and the hours under it. */
    private fun ruler(model: FaceModel, now: Long): LayoutElement {
        val row = LayoutElementBuilders.Row.Builder().setWidth(dp(RULER_DP)).setHeight(dp(BAR_DP))
        var x = 0f
        // What overlaps runs on as one block here.
        for (b in model.hours(now).sortedBy { it.start }) {
            val from = maxOf(b.start * RULER_DP, x)
            val to = b.end * RULER_DP - 0.7f
            if (to <= from) continue
            if (from > x) row.addContent(space(from - x))
            row.addContent(bar(to - from, BAR_DP, if (to < model.hourNow(now) * RULER_DP) COLOR_SKY_PAST else COLOR_SKY, 2f))
            x = to
        }
        val at = (model.hourNow(now) * RULER_DP).coerceIn(1.5f, RULER_DP - 1.5f)
        val hours = LayoutElementBuilders.Row.Builder().setWidth(dp(RULER_DP + HOUR_DP))
        for (h in FaceModel.FIRST_HOUR..21 step 3) hours.addContent(box(HOUR_DP, LayoutElementBuilders.HORIZONTAL_ALIGN_CENTER, DanaTile.text("$h", COLOR_MUTE, 11f)))
        val start = LayoutElementBuilders.HORIZONTAL_ALIGN_START
        return LayoutElementBuilders.Column.Builder()
            .addContent(
                LayoutElementBuilders.Box.Builder().setWidth(dp(RULER_DP)).setHeight(dp(BAR_DP + 6)).setHorizontalAlignment(start)
                    .setVerticalAlignment(LayoutElementBuilders.VERTICAL_ALIGN_CENTER)
                    .addContent(bar(RULER_DP, BAR_DP, COLOR_TRACK)).addContent(row.build())
                    .addContent(LayoutElementBuilders.Row.Builder().addContent(space(at - 1.5f)).addContent(bar(3f, BAR_DP + 6, COLOR_ACCENT, 1.5f)).build())
                    .build()
            )
            // Each hour's name is centred under its place: the row starts half a name before the bar.
            .addContent(
                LayoutElementBuilders.Box.Builder().setWidth(dp(RULER_DP + HOUR_DP)).setHorizontalAlignment(start).addContent(hours.build()).build()
            ).build()
    }

    private companion object {
        const val LINES = 3
        const val RULER_DP = 162f
        const val BAR_DP = 10f
        /** Three hours of the ruler. */
        const val HOUR_DP = RULER_DP / 6
        const val COLOR_TRACK = 0xFF241E30.toInt()
        const val COLOR_SKY_PAST = 0xFF46587F.toInt()
    }
}

/** Calendar: the coming events of the days after today, so a look at tomorrow is one swipe. */
class CalendarTileService : AgendaTileService() {
    override fun build(model: FaceModel, now: Long): LayoutElement {
        val col = DanaTile.column()
        var left = LINES
        for (day in model.laterDays(now)) {
            if (left <= 1) break
            if (left < LINES) col.addContent(DanaTile.gap(5f))
            col.addContent(DanaTile.text(day.name, COLOR_ACCENT, TILE_TITLE_SP, bold = true)).addContent(DanaTile.gap(2f))
            left--
            for (e in day.events.take(left)) {
                col.addContent(row(if (e.allDay) getString(R.string.tile_all_day) else model.clock(e.start), e.title, COLOR_SKY)).addContent(DanaTile.gap(2f))
                left--
            }
        }
        if (left == LINES) {
            col.addContent(DanaTile.text(getString(R.string.tile_coming_days), COLOR_ACCENT, TILE_TITLE_SP, bold = true)).addContent(DanaTile.gap(4f))
            col.addContent(DanaTile.text(getString(R.string.face_nothing), COLOR_INK_SOFT, TILE_LINE_SP))
        }
        return DanaTile.screen(col.build(), DAY)
    }

    private companion object {
        const val LINES = 7
    }
}

/**
 * Reminders: the most pressing ones, each with its ring. A tap on a ring ticks it off right here; it
 * stays, ticked, with "Undo" until the tile is drawn again or another is ticked. A tap elsewhere opens the list.
 */
class TasksTileService : AgendaTileService() {
    override fun onClick(id: String) {
        if (!id.startsWith(TICK) && !id.startsWith(UNDO)) return
        if (id.startsWith(UNDO)) {
            // Once: the same tap may come again with a later drawing.
            val done = Ticked.last(this)?.takeIf { UNDO + it.at == id } ?: return
            Ticked.keep(this, null)
            ReminderOutbox.reopen(this, done.id)
            return
        }
        val taskId = id.substring(TICK.length)
        val title = SnapshotStore.agenda(this).value?.reminders?.firstOrNull { it.id == taskId }?.title ?: return
        Ticked.keep(this, Ticked(taskId, title, System.currentTimeMillis()))
        ReminderOutbox.complete(this, taskId)
    }

    override fun build(model: FaceModel, now: Long): LayoutElement {
        val col = DanaTile.column()
        val done = Ticked.last(this)?.takeIf { now - it.at < UNDO_MS }
        val all = model.reminderLines(now)
        val title = if (all.isEmpty()) getString(R.string.label_tasks) else getString(R.string.tile_reminders_count, all.size)
        col.addContent(DanaTile.text(title, COLOR_ACCENT, TILE_TITLE_SP, bold = true)).addContent(DanaTile.gap(4f))
        if (done != null) col.addContent(reminder("\u2713", done.title, getString(R.string.undo), COLOR_MUTE, UNDO + done.at))
        for ((r, l) in all.take(if (done != null) LINES - 1 else LINES)) {
            val lead = l.lead.takeIf { it != "○" }.orEmpty()
            col.addContent(reminder("", r.title, lead, colorOf(l.kind), TICK + r.id))
        }
        if (all.isEmpty() && done == null) col.addContent(DanaTile.text(getString(R.string.tile_no_reminders), COLOR_INK_SOFT, TILE_LINE_SP))
        return DanaTile.screen(col.build(), REMINDERS)
    }

    private fun reminder(mark: String, title: String, lead: String, color: Int, click: String): LayoutElement {
        val ring = LayoutElementBuilders.Box.Builder().setWidth(dp(TOUCH_DP)).setHeight(dp(ROW_DP))
            .setHorizontalAlignment(LayoutElementBuilders.HORIZONTAL_ALIGN_CENTER).setVerticalAlignment(LayoutElementBuilders.VERTICAL_ALIGN_CENTER)
            .setModifiers(
                ModifiersBuilders.Modifiers.Builder().setClickable(
                    ModifiersBuilders.Clickable.Builder().setId(click).setOnClick(ActionBuilders.LoadAction.Builder().build()).build()
                ).setSemantics(
                    ModifiersBuilders.Semantics.Builder().setContentDescription(getString(if (mark.isEmpty()) R.string.tile_tick else R.string.tile_untick, title)).build()
                ).build()
            )
            .addContent(
                LayoutElementBuilders.Box.Builder().setWidth(dp(20f)).setHeight(dp(20f)).setModifiers(
                    ModifiersBuilders.Modifiers.Builder().setBorder(
                        ModifiersBuilders.Border.Builder().setWidth(dp(2f)).setColor(ColorBuilders.argb(color)).build()
                    ).setBackground(
                        ModifiersBuilders.Background.Builder().setColor(ColorBuilders.argb(0))
                            .setCorner(ModifiersBuilders.Corner.Builder().setRadius(dp(10f)).build()).build()
                    ).build()
                ).addContent(DanaTile.text(mark, COLOR_INK, TILE_SMALL_SP)).build()
            ).build()
        val words = LayoutElementBuilders.Column.Builder().setWidth(expand()).setHorizontalAlignment(LayoutElementBuilders.HORIZONTAL_ALIGN_START)
            .addContent(DanaTile.text("\u200E\u2068$title\u2069", if (mark.isEmpty()) COLOR_INK else COLOR_MUTE, TILE_LINE_SP, start = true))
        if (lead.isNotEmpty()) words.addContent(DanaTile.text(lead, if (mark.isEmpty()) color else COLOR_ACCENT, TILE_SMALL_SP, start = true))
        return LayoutElementBuilders.Row.Builder().setWidth(expand()).setVerticalAlignment(LayoutElementBuilders.VERTICAL_ALIGN_CENTER)
            .addContent(ring).addContent(space(2f)).addContent(words.build()).build()
    }

    /** The one ticked here last; kept, as the tile may outlive the process. */
    private data class Ticked(val id: String, val title: String, val at: Long) {
        companion object {
            private const val KEY = "tile_ticked"
            private fun prefs(context: Context) = context.getSharedPreferences("DanaWearPrefs", Context.MODE_PRIVATE)

            fun last(context: Context): Ticked? = prefs(context).getString(KEY, null)?.split('\n', limit = 3)
                ?.takeIf { it.size == 3 }?.let { (at, id, title) -> Ticked(id, title, at.toLongOrNull() ?: 0) }

            fun keep(context: Context, t: Ticked?) = prefs(context).edit { putString(KEY, t?.let { "${it.at}\n${it.id}\n${it.title}" }) }
        }
    }

    private companion object {
        const val TICK = "tick:"
        const val UNDO = "undo:"
        const val LINES = 3
        const val TOUCH_DP = 44f
        const val ROW_DP = 42f
        const val UNDO_MS = 60_000L
    }
}
