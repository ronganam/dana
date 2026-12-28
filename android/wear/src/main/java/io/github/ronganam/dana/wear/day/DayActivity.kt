package io.github.ronganam.dana.wear.day

import android.content.Context
import android.content.Intent
import android.os.Bundle
import android.os.SystemClock
import android.view.HapticFeedbackConstants
import androidx.activity.ComponentActivity
import androidx.activity.compose.setContent
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.outlined.Lightbulb
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableLongStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.draw.drawBehind
import androidx.compose.ui.focus.FocusRequester
import androidx.compose.ui.geometry.CornerRadius
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.Size
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.LocalView
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.text.style.TextDirection
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.wear.compose.foundation.ExperimentalWearFoundationApi
import androidx.wear.compose.foundation.lazy.ScalingLazyColumn
import androidx.wear.compose.foundation.lazy.ScalingLazyListScope
import androidx.wear.compose.foundation.lazy.items
import androidx.wear.compose.foundation.lazy.rememberScalingLazyListState
import androidx.wear.compose.material.Icon
import androidx.wear.compose.material.PositionIndicator
import androidx.wear.compose.material.Scaffold
import androidx.wear.compose.material.Text
import androidx.wear.compose.material.TimeText
import io.github.ronganam.dana.protocol.AgendaEvent
import io.github.ronganam.dana.protocol.AgendaGlance
import io.github.ronganam.dana.protocol.AgendaReminder
import io.github.ronganam.dana.wear.R
import io.github.ronganam.dana.wear.cards.SnapshotStore
import io.github.ronganam.dana.wear.face.DayRow
import io.github.ronganam.dana.wear.face.FaceModel
import io.github.ronganam.dana.wear.live.LiveActivity
import io.github.ronganam.dana.wear.live.WaitingModel
import io.github.ronganam.dana.wear.live.WatchWaiting
import io.github.ronganam.dana.wear.tasks.ReminderOutbox
import io.github.ronganam.dana.wear.tasks.TasksActivity
import io.github.ronganam.dana.wear.ui.components.GroupLabel
import io.github.ronganam.dana.wear.ui.components.QuietLine
import io.github.ronganam.dana.wear.ui.components.RowShape
import io.github.ronganam.dana.wear.ui.components.ScreenHeader
import io.github.ronganam.dana.wear.ui.components.TonalButton
import io.github.ronganam.dana.wear.ui.components.FilledButton
import io.github.ronganam.dana.wear.ui.components.rotaryScroll
import io.github.ronganam.dana.wear.ui.theme.DanaInsets
import io.github.ronganam.dana.wear.ui.theme.DanaType
import io.github.ronganam.dana.wear.ui.theme.DanaWear
import io.github.ronganam.dana.wear.ui.theme.DanaWearTheme
import java.time.ZoneId
import kotlinx.coroutines.delay

/**
 * The Day: what is left of today in order, the longer a thing or the free time after it the taller its
 * row, then the coming days and the add-ons' lines (the next trains). All of it is on the watch
 * already ([SnapshotStore.agenda]), so it opens full; a fresh copy is asked for behind it. Opened from
 * the face, the Day tiles, the menu, and by itself (it can sit on a button of the watch).
 */
class DayActivity : ComponentActivity() {
    private var glancesFirst by mutableStateOf(false)
    /** Counts the times it was opened: each starts at the top. */
    private var opened by mutableIntStateOf(0)
    private var leftAt = 0L

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        glancesFirst = intent.getBooleanExtra(EXTRA_GLANCES, false)
        setContent { DanaWearTheme { DayScreen(glancesFirst, opened) } }
    }

    override fun onNewIntent(intent: Intent) {
        super.onNewIntent(intent)
        setIntent(intent)
        glancesFirst = intent.getBooleanExtra(EXTRA_GLANCES, false)
        opened++
    }

    override fun onStop() {
        super.onStop()
        leftAt = SystemClock.elapsedRealtime()
    }

    override fun onStart() {
        super.onStart()
        // Back from the snooze picker it stays where it was; a new look at the day starts at the top.
        if (leftAt > 0 && SystemClock.elapsedRealtime() - leftAt > SAME_LOOK_MS) opened++
        ReminderOutbox.flush(this)
        WatchWaiting.requestFresh(this)
    }

    companion object {
        /** Opened from the train: those lines first. */
        const val EXTRA_GLANCES = "glances"
        private const val SAME_LOOK_MS = 30_000L

        fun intent(context: Context): Intent = Intent(context, DayActivity::class.java)
    }
}

@OptIn(ExperimentalWearFoundationApi::class)
@Composable
private fun DayScreen(glancesFirst: Boolean, opened: Int) {
    val context = LocalContext.current
    val agenda by remember { SnapshotStore.agenda(context) }.collectAsState()
    var now by remember { mutableLongStateOf(System.currentTimeMillis()) }
    LaunchedEffect(Unit) {
        while (true) {
            delay(60_000L - System.currentTimeMillis() % 60_000L)
            now = System.currentTimeMillis()
        }
    }
    val model = remember(agenda) { agenda?.let { FaceModel(it, ZoneId.systemDefault()) } }
    val today = remember(model, now) { model?.today(now).orEmpty() }
    val allDay = remember(model, now) { model?.allDay(now).orEmpty() }
    val anytime = remember(model, now) { model?.anytime(now).orEmpty() }
    val later = remember(model, now) { model?.laterDays(now).orEmpty() }
    val glances = remember(model, now) { model?.glances(now).orEmpty() }
    val snapshot by WatchWaiting.snapshot.collectAsState()
    val answers by WatchWaiting.answers.collectAsState()
    val ideas = WaitingModel.ideas(snapshot, now, answers)
    var open by remember { mutableStateOf<String?>(null) }
    val listState = rememberScalingLazyListState(initialCenterItemIndex = 0)
    val focusRequester = remember { FocusRequester() }
    LaunchedEffect(opened) {
        now = System.currentTimeMillis()
        if (opened > 0) listState.scrollToItem(0)
    }

    Scaffold(timeText = { TimeText() }, positionIndicator = { PositionIndicator(scalingLazyListState = listState) }) {
        ScalingLazyColumn(
            state = listState,
            autoCentering = null,
            modifier = Modifier.fillMaxSize().rotaryScroll(listState, focusRequester),
            horizontalAlignment = Alignment.CenterHorizontally,
            contentPadding = DanaInsets.screen(),
            verticalArrangement = Arrangement.spacedBy(4.dp),
        ) {
            item(key = "title") { ScreenHeader(stringResource(R.string.label_today)) }
            if (glancesFirst) glanceRows(glances)
            ideas.firstOrNull()?.let { first -> item(key = "ideas") { IdeasRow(first.title, ideas.size) } }
            items(allDay) { AllDayRow(it) }
            if (model == null) item { QuietLine(stringResource(R.string.open_dana_on_phone)) }
            else if (today.isEmpty() && allDay.isEmpty()) item { QuietLine(stringResource(R.string.day_nothing_left)) }
            items(today) { row ->
                when (row) {
                    is DayRow.Event -> EventRow(row.event, row.on, now, model!!)
                    is DayRow.Reminder -> ReminderRow(
                        row.reminder, if (row.late) stringResource(R.string.day_late) else model!!.clock(row.reminder.at), row.late,
                        open = open == row.reminder.id, onOpen = { open = if (open == row.reminder.id) null else row.reminder.id },
                    )
                    is DayRow.Free -> FreeRow(row)
                }
            }
            if (anytime.isNotEmpty()) {
                item { GroupLabel(stringResource(R.string.day_anytime), DanaWear.Amber) }
                items(anytime.take(ANYTIME)) { r ->
                    ReminderRow(r, "", false, open = open == r.id, onOpen = { open = if (open == r.id) null else r.id })
                }
                if (anytime.size > ANYTIME) item {
                    TonalButton(stringResource(R.string.day_all_reminders), onClick = { context.startActivity(Intent(context, TasksActivity::class.java)) })
                }
            }
            if (!glancesFirst) glanceRows(glances)
            for (day in later) {
                item { GroupLabel(day.name, DanaWear.Sky) }
                items(day.events) { e -> if (e.allDay) AllDayRow(e) else PlainRow(model!!.clock(e.start), e.title, e.place, DanaWear.Sky) }
            }
        }
    }
}

/** How many reminders without a time the Day lists before it leaves the rest to Reminders. */
private const val ANYTIME = 3
private const val HOUR = 60 * 60_000L

/** The height of [ms]: an hour is always as tall, between a readable row and half the screen. */
private fun heightOf(ms: Long, min: Int, max: Int) = (ms * 44 / HOUR).toInt().coerceIn(min, max).dp

/** An event: a bar as long as it lasts, its hours, its name and place; what is on now has the accent and what is left. */
@Composable
private fun EventRow(e: AgendaEvent, on: Boolean, now: Long, model: FaceModel) {
    val hue = if (on) DanaWear.Accent else DanaWear.Sky
    Row(
        Modifier.fillMaxWidth().heightIn(min = heightOf(e.end - maxOf(e.start, now), 52, 150)).clip(RoundedCornerShape(20.dp))
            .background(if (on) DanaWear.AccentContainer else DanaWear.Surface)
            .drawBehind { drawRoundRect(hue, Offset(14.dp.toPx(), 11.dp.toPx()), Size(4.dp.toPx(), size.height - 22.dp.toPx()), CornerRadius(2.dp.toPx())) }
            .padding(start = 28.dp, end = 14.dp, top = 8.dp, bottom = 8.dp),
    ) {
        Column(Modifier.weight(1f)) {
            Text(e.title, style = DanaType.Row.copy(textDirection = TextDirection.Ltr), color = DanaWear.Ink, maxLines = 2, overflow = TextOverflow.Ellipsis)
            Text(
                if (on) stringResource(R.string.day_left, duration(e.end - now), model.clock(e.end)) else "${model.clock(e.start)}–${model.clock(e.end)}",
                style = DanaType.Supporting.copy(fontFeatureSettings = "tnum"), color = hue,
            )
            if (e.place.isNotBlank()) Text(e.place, style = DanaType.Supporting.copy(textDirection = TextDirection.Ltr), color = DanaWear.InkSoft, maxLines = 2, overflow = TextOverflow.Ellipsis)
        }
    }
}

/** Free time: its length, as tall as it is long, with nothing around it. */
@Composable
private fun FreeRow(row: DayRow.Free) {
    Box(Modifier.fillMaxWidth().height(heightOf(row.to - row.from, 24, 84)), contentAlignment = Alignment.Center) {
        Text(stringResource(R.string.day_free, duration(row.to - row.from)), style = DanaType.Label, color = DanaWear.Mute, textAlign = TextAlign.Center)
    }
}

/** A reminder: a tap opens Done and the reminders under it. */
@Composable
private fun ReminderRow(r: AgendaReminder, lead: String, late: Boolean, open: Boolean, onOpen: () -> Unit) {
    val context = LocalContext.current
    val view = LocalView.current
    Column(verticalArrangement = Arrangement.spacedBy(4.dp)) {
        Row(
            Modifier.fillMaxWidth().heightIn(min = 48.dp).clip(RowShape).background(if (open) DanaWear.SurfaceHigh else DanaWear.Surface)
                .clickable(role = Role.Button, onClick = onOpen).padding(horizontal = 14.dp, vertical = 8.dp),
            verticalAlignment = Alignment.CenterVertically,
        ) {
            Box(Modifier.size(18.dp).border(2.dp, if (late) DanaWear.Warm else DanaWear.Amber, CircleShape))
            Spacer(Modifier.width(10.dp))
            Column(Modifier.weight(1f)) {
                Text(r.title, style = DanaType.Row.copy(textDirection = TextDirection.Ltr), color = DanaWear.Ink, maxLines = 2, overflow = TextOverflow.Ellipsis)
                val said = lead.ifBlank { moment(r.moment) }
                if (said.isNotBlank()) Text(said, style = DanaType.Supporting.copy(fontFeatureSettings = "tnum"), color = if (late) DanaWear.Warm else DanaWear.Amber)
            }
        }
        if (open) {
            FilledButton(stringResource(R.string.done), onClick = {
                view.performHapticFeedback(HapticFeedbackConstants.CONFIRM)
                ReminderOutbox.complete(context, r.id)
            })
            TonalButton(stringResource(R.string.snooze), onClick = { context.startActivity(TasksActivity.snooze(context, r.id, r.title)) })
        }
    }
}

/** What Dana suggests: the first idea, and how many more; a tap opens them. */
@Composable
private fun IdeasRow(first: String, count: Int) {
    val context = LocalContext.current
    Row(
        Modifier.fillMaxWidth().heightIn(min = 48.dp).clip(RowShape).background(DanaWear.Surface)
            .clickable(role = Role.Button) { context.startActivity(LiveActivity.intent(context, LiveActivity.IDEAS)) }.padding(horizontal = 14.dp, vertical = 8.dp),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        Icon(Icons.Outlined.Lightbulb, contentDescription = null, tint = DanaWear.Accent, modifier = Modifier.size(20.dp))
        Spacer(Modifier.width(10.dp))
        Column(Modifier.weight(1f)) {
            Text(first, Modifier.fillMaxWidth(), style = DanaType.Row.copy(textDirection = TextDirection.Content), color = DanaWear.Ink, maxLines = 2, overflow = TextOverflow.Ellipsis)
            Text(if (count > 1) stringResource(R.string.ideas_more, count - 1) else stringResource(R.string.label_ideas), style = DanaType.Supporting, color = DanaWear.Accent)
        }
    }
}

@Composable
private fun moment(moment: String): String = when (moment) {
    "home" -> stringResource(R.string.moment_home)
    "wake" -> stringResource(R.string.moment_wake)
    "car" -> stringResource(R.string.moment_car)
    "place" -> stringResource(R.string.moment_place)
    else -> ""
}

@Composable
private fun AllDayRow(e: AgendaEvent) = PlainRow(stringResource(R.string.agenda_all_day), e.title, e.place, DanaWear.Sky)

private fun ScalingLazyListScope.glanceRows(glances: Map<String, List<AgendaGlance>>) {
    for ((source, rows) in glances) {
        item { GroupLabel(source, DanaWear.Teal) }
        items(rows) { PlainRow(it.title, it.text.replaceFirstChar { c -> c.uppercase() }, it.note, DanaWear.Teal) }
    }
}

/** A time and what is then; the times under a heading stand under each other. */
@Composable
private fun PlainRow(lead: String, title: String, supporting: String, hue: Color) {
    Row(Modifier.fillMaxWidth().clip(RowShape).background(DanaWear.Surface).padding(horizontal = 14.dp, vertical = 9.dp)) {
        Text(lead, style = DanaType.Row.copy(fontFeatureSettings = "tnum"), color = hue, modifier = Modifier.width(48.dp))
        Column(Modifier.padding(start = 6.dp)) {
            Text(title, style = DanaType.Row.copy(textDirection = TextDirection.Ltr), color = DanaWear.Ink, maxLines = 2, overflow = TextOverflow.Ellipsis)
            if (supporting.isNotBlank()) Text(supporting, style = DanaType.Supporting.copy(textDirection = TextDirection.Ltr), color = DanaWear.InkSoft, maxLines = 2, overflow = TextOverflow.Ellipsis)
        }
    }
}

/** "35 min", "2 h", "1 h 20". */
@Composable
private fun duration(ms: Long): String {
    val minutes = ((ms + 59_999L) / 60_000L).toInt()
    return when {
        minutes < 60 -> stringResource(R.string.duration_minutes, minutes)
        minutes % 60 == 0 -> stringResource(R.string.duration_hours, minutes / 60)
        else -> stringResource(R.string.duration_both, minutes / 60, minutes % 60)
    }
}
