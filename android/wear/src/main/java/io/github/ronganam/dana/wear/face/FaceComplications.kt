package io.github.ronganam.dana.wear.face

import android.app.PendingIntent
import android.content.ComponentName
import android.content.Context
import android.content.Intent
import android.graphics.drawable.Icon
import android.util.Log
import androidx.wear.watchface.complications.data.ComplicationData
import androidx.wear.watchface.complications.data.ComplicationText
import androidx.wear.watchface.complications.data.ComplicationType
import androidx.wear.watchface.complications.data.CountDownTimeReference
import androidx.wear.watchface.complications.data.MonochromaticImage
import androidx.wear.watchface.complications.data.NoDataComplicationData
import androidx.wear.watchface.complications.data.PlainComplicationText
import androidx.wear.watchface.complications.data.RangedValueComplicationData
import androidx.wear.watchface.complications.data.ShortTextComplicationData
import androidx.wear.watchface.complications.data.SmallImage
import androidx.wear.watchface.complications.data.SmallImageComplicationData
import androidx.wear.watchface.complications.data.SmallImageType
import androidx.wear.watchface.complications.data.TimeDifferenceComplicationText
import androidx.wear.watchface.complications.data.TimeDifferenceStyle
import androidx.wear.watchface.complications.datasource.ComplicationDataSourceUpdateRequester
import androidx.wear.watchface.complications.datasource.ComplicationDataTimeline
import androidx.wear.watchface.complications.datasource.ComplicationRequest
import androidx.wear.watchface.complications.datasource.SuspendingTimelineComplicationDataSourceService
import androidx.wear.watchface.complications.datasource.TimeInterval
import androidx.wear.watchface.complications.datasource.TimelineEntry
import io.github.ronganam.dana.protocol.WatchAgenda
import io.github.ronganam.dana.wear.R
import io.github.ronganam.dana.wear.day.DayActivity
import io.github.ronganam.dana.wear.cards.SnapshotStore
import io.github.ronganam.dana.wear.tasks.TasksActivity
import java.time.Instant
import java.time.ZoneId
import java.time.ZonedDateTime
import java.util.concurrent.TimeUnit

/**
 * A part of the Dana watch face (docs/watch-face.md). Each answers with a timeline: what it shows
 * now and at every coming change ([FaceModel.changes]), so the face is right to the minute without
 * asking again and without the phone.
 */
abstract class FaceComplicationService(private val type: ComplicationType) :
    SuspendingTimelineComplicationDataSourceService() {

    /** The moments after [now] at which it shows something else. */
    protected open fun changes(model: FaceModel, now: Long): List<Long> = model.changes(now)

    /** What to show at [now]; null for nothing. */
    protected abstract fun at(model: FaceModel, now: Long): ComplicationData?

    override suspend fun onComplicationRequest(request: ComplicationRequest): ComplicationDataTimeline? {
        if (request.complicationType != type) return null
        SnapshotStore.freshen(this)
        val model = FaceModel(SnapshotStore.agenda(this).value ?: WatchAgenda(), ZoneId.systemDefault())
        val now = System.currentTimeMillis()
        val times = listOf(now) + changes(model, now)
        val shown = times.map { at(model, it) ?: NoDataComplicationData() }
        val entries = times.indices.drop(1).dropLast(1).map { i ->
            TimelineEntry(TimeInterval(Instant.ofEpochMilli(times[i]), Instant.ofEpochMilli(times[i + 1])), shown[i])
        }
        // The first one also stands until the first change; the last one from the last change on.
        val last = if (times.size > 1) listOf(TimelineEntry(TimeInterval(Instant.ofEpochMilli(times.last()), Instant.MAX), shown.last())) else emptyList()
        return ComplicationDataTimeline(shown.first(), entries + last)
    }

    override fun getPreviewData(type: ComplicationType): ComplicationData? {
        if (type != this.type) return null
        val now = ZonedDateTime.now().withHour(10).withMinute(8).toInstant().toEpochMilli()
        return at(FaceModel(FaceSample.agenda(this, now), ZoneId.systemDefault()), now)
    }

    protected fun opens(what: LineOpens): PendingIntent {
        val target = if (what == LineOpens.REMINDERS) TasksActivity::class.java else DayActivity::class.java
        return PendingIntent.getActivity(
            this, what.ordinal, Intent(this, target).putExtra(DayActivity.EXTRA_GLANCES, what == LineOpens.GLANCES)
                .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_CLEAR_TASK),
            PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE
        )
    }

    protected fun text(s: String): ComplicationText = PlainComplicationText.Builder(s).build()

    /** A line's [kind] as the ranged value the face colours it by. */
    protected fun line(kind: LineKind, lead: ComplicationText, title: String, said: String, opens: LineOpens): ComplicationData =
        RangedValueComplicationData.Builder(kind.code.toFloat(), 0f, 10f, text(said))
            .setText(lead).setTitle(text(Bidi.ltr(title))).setTapAction(opens(opens)).build()

    companion object {
        /** The face's parts follow a new snapshot. */
        fun refresh(context: Context) {
            for (cls in listOf(
                FaceNextService::class.java, FaceLine1Service::class.java, FaceLine2Service::class.java, FaceLine3Service::class.java,
                FaceRingService::class.java, FaceGlanceService::class.java,
            )) runCatching { ComplicationDataSourceUpdateRequester.create(context, ComponentName(context, cls)).requestUpdateAll() }
                .onFailure { Log.d("DanaFace", "Update request failed: ${it.message}") }
        }
    }
}

/** What is on or next, with its countdown: the face's large line. */
class FaceNextService : FaceComplicationService(ComplicationType.RANGED_VALUE) {
    override fun at(model: FaceModel, now: Long): ComplicationData {
        val next = model.next(now) ?: return line(LineKind.NONE, text(""), getString(R.string.face_nothing), getString(R.string.face_nothing), LineOpens.AGENDA)
        val detail = if (next.countdownTo > 0) countdown(next) else text(next.detail)
        val opens = if (next.kind == LineKind.REMINDER || next.kind == LineKind.LATE) LineOpens.REMINDERS else LineOpens.AGENDA
        return line(next.kind, detail, next.title, "${next.title}, ${next.detail}", opens)
    }

    private fun countdown(next: FaceNext): ComplicationText = TimeDifferenceComplicationText.Builder(
        TimeDifferenceStyle.SHORT_DUAL_UNIT, CountDownTimeReference(Instant.ofEpochMilli(next.countdownTo))
    ).setMinimumTimeUnit(TimeUnit.MINUTES)
        .setText(getString(if (next.ends) R.string.face_left else R.string.face_in, "^1", next.detail)).build()
}

/** One of the lines under it: the [index]th of [FaceModel.lines]. */
abstract class FaceLineService(private val index: Int) : FaceComplicationService(ComplicationType.RANGED_VALUE) {
    override fun at(model: FaceModel, now: Long): ComplicationData? {
        val l = model.lines(now, LINES)[index]
        if (l.kind == LineKind.NONE) return null
        return line(l.kind, text(l.lead), l.title, listOf(l.lead, l.title).filter { it.isNotEmpty() }.joinToString(" "), l.opens)
    }

    private companion object {
        const val LINES = 3
    }
}

class FaceLine1Service : FaceLineService(0)
class FaceLine2Service : FaceLineService(1)
class FaceLine3Service : FaceLineService(2)

/**
 * Today as a ruler with its hours ([FaceHours]). It changes only with the day's events: where now is, the face draws.
 * (Its name is the first face's, which drew a ring: a watch keeps a slot's choice by it.)
 */
class FaceRingService : FaceComplicationService(ComplicationType.SMALL_IMAGE) {
    override fun changes(model: FaceModel, now: Long): List<Long> = model.midnights(now)

    override fun at(model: FaceModel, now: Long): ComplicationData {
        val png = FaceHours.png(model.hours(now), model.hourPoints(now), resources.displayMetrics.widthPixels)
        val image = SmallImage.Builder(Icon.createWithData(png, 0, png.size), SmallImageType.PHOTO).build()
        return SmallImageComplicationData.Builder(image, text(getString(R.string.label_face_hours))).setTapAction(opens(LineOpens.AGENDA)).build()
    }
}

/** What an add-on keeps at hand, soonest first: the next train. */
class FaceGlanceService : FaceComplicationService(ComplicationType.SHORT_TEXT) {
    override fun at(model: FaceModel, now: Long): ComplicationData? {
        val g = model.glance(now) ?: return null
        val icon = if (g.icon.startsWith("train")) R.drawable.ic_face_train else R.drawable.ic_launcher_monochrome
        val said = listOf(g.title, g.text).filter { it.isNotBlank() }.joinToString(" ")
        val text = if (!model.counts(g, now)) text(Bidi.ltr(said)) else TimeDifferenceComplicationText.Builder(
            TimeDifferenceStyle.SHORT_DUAL_UNIT, CountDownTimeReference(Instant.ofEpochMilli(g.at))
        ).setMinimumTimeUnit(TimeUnit.MINUTES).setText("$said · ^1").build()
        return ShortTextComplicationData.Builder(text, text(said))
            .setMonochromaticImage(MonochromaticImage.Builder(Icon.createWithResource(this, icon)).build())
            .setTapAction(opens(LineOpens.GLANCES)).build()
    }
}

/** A title of any language on a line that reads left to right: every title starts at the same edge. */
internal object Bidi {
    fun ltr(s: String): String = "\u200E\u2068$s\u2069"
}
