package io.github.ronganam.dana.wear.complications

import android.app.Activity
import android.app.PendingIntent
import android.content.Intent
import androidx.wear.watchface.complications.data.ComplicationData
import androidx.wear.watchface.complications.data.ComplicationType
import androidx.wear.watchface.complications.data.NoDataComplicationData
import androidx.wear.watchface.complications.data.PlainComplicationText
import androidx.wear.watchface.complications.data.RangedValueComplicationData
import androidx.wear.watchface.complications.data.ShortTextComplicationData
import androidx.wear.watchface.complications.datasource.ComplicationRequest
import androidx.wear.watchface.complications.datasource.SuspendingComplicationDataSourceService
import io.github.ronganam.dana.wear.MainActivity
import androidx.annotation.StringRes
import io.github.ronganam.dana.protocol.DanaSnapshot
import io.github.ronganam.dana.wear.R
import io.github.ronganam.dana.wear.cards.SnapshotStore
import io.github.ronganam.dana.wear.live.LiveActivity
import io.github.ronganam.dana.wear.live.WaitingModel
import io.github.ronganam.dana.wear.live.WatchWaiting
import io.github.ronganam.dana.wear.shopping.ShoppingActivity
import io.github.ronganam.dana.wear.shopping.WatchShopping

/** A number + label complication from the phone's snapshot (refreshed when a new snapshot arrives). */
abstract class SnapshotCountComplication(
    /** The count in the snapshot; null when the phone hasn't sent it. */
    private val count: (DanaSnapshot) -> Int?,
    /** A stable id for the tap's PendingIntent. */
    private val key: String,
    @param:StringRes private val labelRes: Int,
    private val preview: String,
    private val opens: Class<out Activity> = MainActivity::class.java
) : SuspendingComplicationDataSourceService() {

    override suspend fun onComplicationRequest(request: ComplicationRequest): ComplicationData {
        val shown = SnapshotStore.load(applicationContext)?.let(count)
        if (request.complicationType == ComplicationType.RANGED_VALUE) return ranged(shown?.let(::value)?.toIntOrNull() ?: 0)
        if (request.complicationType != ComplicationType.SHORT_TEXT) return NoDataComplicationData()
        return build(if (shown != null) value(shown) else "--")
    }

    /** What the complication says for the snapshot's [count]. */
    protected open fun value(count: Int): String = count.toString()

    /** What a tap on the complication opens. */
    protected open fun tapIntent(): Intent =
        Intent(applicationContext, opens).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)

    override fun getPreviewData(type: ComplicationType): ComplicationData? = when (type) {
        ComplicationType.SHORT_TEXT -> build(preview)
        ComplicationType.RANGED_VALUE -> ranged(preview.toInt())
        else -> null
    }

    private fun tap(): PendingIntent = PendingIntent.getActivity(
        applicationContext, key.hashCode(),
        tapIntent(),
        PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE
    )

    /** The count as a number too: the Dana face draws nothing for 0. */
    private fun ranged(count: Int): RangedValueComplicationData =
        RangedValueComplicationData.Builder(
            count.coerceIn(0, 99).toFloat(), 0f, 99f, PlainComplicationText.Builder("${getString(labelRes)}: $count").build()
        ).setText(PlainComplicationText.Builder(count.toString()).build()).setTapAction(tap()).build()

    private fun build(value: String): ShortTextComplicationData {
        val label = getString(labelRes)
        return ShortTextComplicationData.Builder(
            text = PlainComplicationText.Builder(value).build(),
            contentDescription = PlainComplicationText.Builder("$label: $value").build()
        ).setTitle(PlainComplicationText.Builder(label).build()).setTapAction(tap()).build()
    }
}

/** Inbox notifications that need you (urgent + important). */
class InboxComplicationService : SnapshotCountComplication({ it.inboxNeeds }, "inbox_needs", R.string.complication_inbox, "3")

/** Shopping-list items not ticked yet (the watch's own waiting ticks included); a tap opens the Shopping screen. */
class ShoppingComplicationService : SnapshotCountComplication({ it.shoppingCount }, "shopping_count", R.string.complication_shop, "7", ShoppingActivity::class.java) {
    override fun value(count: Int): String = WatchShopping.toBuy(applicationContext).toString()
}

/** How many things need the owner (the phone's own count); a tap opens Needs you. */
class WaitingComplicationService : SnapshotCountComplication(
    { WaitingModel.count(it, System.currentTimeMillis()) },
    "waiting_count",
    R.string.complication_waiting,
    "2",
    LiveActivity::class.java
) {
    override fun value(count: Int): String = WatchWaiting.count(applicationContext).toString()
    override fun tapIntent(): Intent = LiveActivity.intent(applicationContext, LiveActivity.WAITING)
}
