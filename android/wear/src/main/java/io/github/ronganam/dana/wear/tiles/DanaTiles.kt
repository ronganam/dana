package io.github.ronganam.dana.wear.tiles

import androidx.wear.protolayout.ActionBuilders
import androidx.wear.protolayout.ColorBuilders
import androidx.wear.protolayout.DimensionBuilders
import androidx.wear.protolayout.LayoutElementBuilders
import androidx.wear.protolayout.ModifiersBuilders
import androidx.wear.protolayout.ResourceBuilders
import androidx.wear.protolayout.TimelineBuilders
import androidx.wear.tiles.RequestBuilders
import androidx.wear.tiles.TileBuilders.Tile
import androidx.wear.tiles.TileService
import io.github.ronganam.dana.protocol.DanaSnapshot
import io.github.ronganam.dana.wear.cards.SnapshotStore
import io.github.ronganam.dana.wear.live.LiveActivity
import io.github.ronganam.dana.wear.live.WaitingModel
import io.github.ronganam.dana.wear.live.WatchWaiting
import com.google.common.util.concurrent.Futures
import com.google.common.util.concurrent.ListenableFuture
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale
import io.github.ronganam.dana.wear.R

/** Small protolayout helpers shared by the Today and Waiting tiles. */
internal object DanaTile {
    const val RESOURCES_VERSION = "1"

    /** A line of text; [bold] for a title (ProtoLayout offers normal and bold without opting in). */
    fun text(s: String, color: Int, size: Float, bold: Boolean = false, lines: Int = 1): LayoutElementBuilders.Text =
        LayoutElementBuilders.Text.Builder()
            .setText(s)
            .setMaxLines(lines)
            .setOverflow(LayoutElementBuilders.TEXT_OVERFLOW_ELLIPSIZE)
            .setMultilineAlignment(LayoutElementBuilders.TEXT_ALIGN_CENTER)
            .setFontStyle(
                LayoutElementBuilders.FontStyle.Builder()
                    .setSize(DimensionBuilders.sp(size))
                    .setColor(ColorBuilders.argb(color))
                    .setWeight(if (bold) LayoutElementBuilders.FONT_WEIGHT_BOLD else LayoutElementBuilders.FONT_WEIGHT_NORMAL)
                    .build()
            )
            .build()

    /**
     * One plain line with a small dot for its kind in front (events sky, reminders amber, late warm). The dot and
     * the text are separate elements of a row, so the dot stays at the start (chrome) whatever the text's direction
     * (in one paragraph a Hebrew title moved the dot to the right).
     */
    fun dotLine(dot: Int, s: String): LayoutElementBuilders.Row =
        LayoutElementBuilders.Row.Builder()
            .setVerticalAlignment(LayoutElementBuilders.VERTICAL_ALIGN_CENTER)
            .addContent(text("\u25CF", dot, TILE_SMALL_SP))
            .addContent(LayoutElementBuilders.Spacer.Builder().setWidth(DimensionBuilders.dp(6f)).build())
            .addContent(text(s, COLOR_INK, TILE_LINE_SP))
            .build()

    fun gap(dp: Float) = LayoutElementBuilders.Spacer.Builder().setHeight(DimensionBuilders.dp(dp)).build()

    fun launch(className: String, id: String, extras: Map<String, String> = emptyMap()): ModifiersBuilders.Clickable {
        val activity = ActionBuilders.AndroidActivity.Builder()
            .setPackageName("io.github.ronganam.dana")
            .setClassName(className)
        extras.forEach { (k, v) -> activity.addKeyToExtraMapping(k, ActionBuilders.AndroidStringExtra.Builder().setValue(v).build()) }
        return ModifiersBuilders.Clickable.Builder()
            .setId(id)
            .setOnClick(ActionBuilders.LaunchAction.Builder().setAndroidActivity(activity.build()).build())
            .build()
    }

    /** Full-screen box, content centred, inside the Wear insets (5.2% at the sides plus the round corners, 10% top / bottom). */
    fun screen(content: LayoutElementBuilders.LayoutElement, onClick: ModifiersBuilders.Clickable?): LayoutElementBuilders.Box {
        val mods = ModifiersBuilders.Modifiers.Builder()
            .setPadding(
                ModifiersBuilders.Padding.Builder()
                    .setStart(DimensionBuilders.dp(24f)).setEnd(DimensionBuilders.dp(24f))
                    .setTop(DimensionBuilders.dp(22f)).setBottom(DimensionBuilders.dp(22f))
                    .build()
            )
        onClick?.let { mods.setClickable(it) }
        return LayoutElementBuilders.Box.Builder()
            .setWidth(DimensionBuilders.expand())
            .setHeight(DimensionBuilders.expand())
            .setHorizontalAlignment(LayoutElementBuilders.HORIZONTAL_ALIGN_CENTER)
            .setVerticalAlignment(LayoutElementBuilders.VERTICAL_ALIGN_CENTER)
            .setModifiers(mods.build())
            .addContent(content)
            .build()
    }

    fun tile(layout: LayoutElementBuilders.LayoutElement, freshnessMs: Long = 30 * 60 * 1000L): Tile =
        Tile.Builder()
            .setResourcesVersion(RESOURCES_VERSION)
            .setFreshnessIntervalMillis(freshnessMs)
            .setTileTimeline(TimelineBuilders.Timeline.fromLayoutElement(layout))
            .build()

    fun resources(): ListenableFuture<ResourceBuilders.Resources> =
        Futures.immediateFuture(ResourceBuilders.Resources.Builder().setVersion(RESOURCES_VERSION).build())

    fun column() = LayoutElementBuilders.Column.Builder()
        .setWidth(DimensionBuilders.expand())
        .setHeight(DimensionBuilders.wrap())
        .setHorizontalAlignment(LayoutElementBuilders.HORIZONTAL_ALIGN_CENTER)
}

/**
 * Today: the morning briefing's headline (today's only), then the day's points:
 * what is on now, what asks, what is ahead. Fed by the phone's snapshot.
 */
class TodayTileService : TileService() {

    override fun onTileRequest(requestParams: RequestBuilders.TileRequest): ListenableFuture<Tile> =
        Futures.immediateFuture(DanaTile.tile(build(SnapshotStore.load(applicationContext))))

    override fun onTileResourcesRequest(requestParams: RequestBuilders.ResourcesRequest): ListenableFuture<ResourceBuilders.Resources> =
        DanaTile.resources()

    /** [snapshot]: null before the phone sent one. */
    private fun build(snapshot: DanaSnapshot?): LayoutElementBuilders.LayoutElement {
        val s = snapshot ?: DanaSnapshot()
        val today = SimpleDateFormat("yyyy-MM-dd", Locale.US).format(Date())
        val col = DanaTile.column()
        col.addContent(DanaTile.text(getString(R.string.tile_today), COLOR_ACCENT, TILE_TITLE_SP, bold = true))
        col.addContent(DanaTile.gap(2f))

        val headline = s.briefingHeadline?.takeIf { it.isNotBlank() && s.briefingDate == today }
        if (headline != null) {
            col.addContent(DanaTile.text(headline, COLOR_INK, TILE_LINE_SP, bold = true, lines = 2))
            col.addContent(DanaTile.gap(4f))
        }

        var shown = 0
        val points = s.day?.filter { it.shownAt(System.currentTimeMillis()) }
        for (p in points.orEmpty().take(if (headline != null) 3 else 4)) {
            val color = when { p.asks -> COLOR_WARM; p.kind == "event" -> COLOR_SKY; p.kind == "reminder" -> COLOR_AMBER; else -> COLOR_INK_SOFT }
            col.addContent(DanaTile.dotLine(color, listOf(p.at, p.title).filter { it.isNotBlank() }.joinToString("  ")))
            shown++
        }
        // An older phone sends no points of the day: its events and due tasks.
        if (points == null) for (e in s.events.take(2)) {
            col.addContent(DanaTile.dotLine(COLOR_SKY, listOf(e.time, e.title).filter { it.isNotBlank() }.joinToString("  ")))
            shown++
        }
        if (points == null) for (t in s.tasks.take(if (headline != null) 2 else 3)) {
            col.addContent(DanaTile.dotLine(if (t.due == "overdue") COLOR_WARM else COLOR_AMBER, t.title))
            shown++
        }
        if (headline == null && shown == 0) {
            col.addContent(DanaTile.text(getString(if (snapshot == null) R.string.open_dana_on_phone else R.string.tile_nothing_due), COLOR_INK_SOFT, TILE_LINE_SP, lines = 2))
        }
        return DanaTile.screen(col.build(), DanaTile.launch("io.github.ronganam.dana.wear.tasks.TasksActivity", "open_tasks"))
    }
}

/**
 * Needs you: how many things, and the first of them (tap to read it all and
 * answer in [LiveActivity]). From a phone that sends no list: the pending
 * suggestions with Accept / Dismiss ([io.github.ronganam.dana.wear.cards.SuggestionActionActivity]).
 */
class WaitingTileService : TileService() {

    override fun onTileRequest(requestParams: RequestBuilders.TileRequest): ListenableFuture<Tile> {
        WatchWaiting.init(applicationContext)
        return Futures.immediateFuture(DanaTile.tile(build(SnapshotStore.load(applicationContext))))
    }

    override fun onTileResourcesRequest(requestParams: RequestBuilders.ResourcesRequest): ListenableFuture<ResourceBuilders.Resources> =
        DanaTile.resources()

    /** A 48dp button: [filled] the one emphasised action (the accent fill), else tonal. */
    private fun button(label: String, filled: Boolean, clickable: ModifiersBuilders.Clickable): LayoutElementBuilders.Box =
        LayoutElementBuilders.Box.Builder()
            .setWidth(DimensionBuilders.dp(68f))
            .setHeight(DimensionBuilders.dp(48f))
            .setHorizontalAlignment(LayoutElementBuilders.HORIZONTAL_ALIGN_CENTER)
            .setVerticalAlignment(LayoutElementBuilders.VERTICAL_ALIGN_CENTER)
            .setModifiers(
                ModifiersBuilders.Modifiers.Builder()
                    .setClickable(clickable)
                    .setBackground(
                        ModifiersBuilders.Background.Builder()
                            .setColor(ColorBuilders.argb(if (filled) COLOR_FILLED else COLOR_ACCENT_CONTAINER))
                            .setCorner(ModifiersBuilders.Corner.Builder().setRadius(DimensionBuilders.dp(24f)).build())
                            .build()
                    )
                    .build()
            )
            .addContent(DanaTile.text(label, if (filled) COLOR_ON_FILLED else COLOR_INK, TILE_SMALL_SP, bold = true))
            .build()

    private fun build(s: DanaSnapshot?): LayoutElementBuilders.LayoutElement {
        val now = System.currentTimeMillis()
        val waiting = WaitingModel.waiting(s, now, WatchWaiting.answers.value)
        val suggestionCount = s?.suggestionCount?.takeIf { s.needs == null } ?: 0
        val total = waiting.size + suggestionCount
        val openWaiting = DanaTile.launch(
            "io.github.ronganam.dana.wear.live.LiveActivity",
            "open_waiting",
            mapOf(LiveActivity.EXTRA_SCREEN to LiveActivity.WAITING),
        )
        val col = DanaTile.column()
        col.addContent(DanaTile.text(if (total > 0) getString(R.string.tile_waiting_count, total) else getString(R.string.tile_waiting), if (total > 0) COLOR_WARM else COLOR_ACCENT, TILE_TITLE_SP, bold = true))
        col.addContent(DanaTile.gap(4f))

        val firstWaiting = waiting.firstOrNull()
        if (firstWaiting != null) {
            col.addContent(DanaTile.text(firstWaiting.title, COLOR_INK, TILE_LINE_SP, bold = true, lines = 2))
            if (firstWaiting.detail.isNotBlank()) {
                col.addContent(DanaTile.gap(2f))
                col.addContent(DanaTile.text(firstWaiting.detail, COLOR_INK_SOFT, TILE_SMALL_SP, lines = 2))
            }
            col.addContent(DanaTile.gap(6f))
            val foot = if (waiting.size > 1) getString(R.string.tile_more, waiting.size - 1) else getString(R.string.tile_tap_to_review)
            col.addContent(DanaTile.text(foot, COLOR_ACCENT, TILE_SMALL_SP, bold = true))
            return DanaTile.screen(col.build(), openWaiting)
        }

        val top = s?.suggestions?.firstOrNull()?.takeIf { s.needs == null }
        if (top == null) {
            col.addContent(DanaTile.text(getString(if (s == null) R.string.open_dana_on_phone else R.string.tile_nothing_waiting), COLOR_INK_SOFT, TILE_LINE_SP, lines = 2))
            return DanaTile.screen(col.build(), openWaiting)
        }
        val id = top.id
        col.addContent(DanaTile.text(top.title, COLOR_INK, TILE_LINE_SP, bold = true, lines = 3))
        col.addContent(DanaTile.gap(2f))
        col.addContent(DanaTile.text(getString(if (top.source == "notification") R.string.tile_from_notification else R.string.tile_from_call), COLOR_INK_SOFT, TILE_SMALL_SP))
        col.addContent(DanaTile.gap(8f))
        val cls = "io.github.ronganam.dana.wear.cards.SuggestionActionActivity"
        col.addContent(
            LayoutElementBuilders.Row.Builder()
                .addContent(button(getString(R.string.tile_accept), true, DanaTile.launch(cls, "accept_$id", mapOf("id" to id, "action" to "accept"))))
                .addContent(LayoutElementBuilders.Spacer.Builder().setWidth(DimensionBuilders.dp(10f)).build())
                .addContent(button(getString(R.string.dismiss), false, DanaTile.launch(cls, "dismiss_$id", mapOf("id" to id, "action" to "dismiss"))))
                .build()
        )
        return DanaTile.screen(col.build(), openWaiting)
    }
}
