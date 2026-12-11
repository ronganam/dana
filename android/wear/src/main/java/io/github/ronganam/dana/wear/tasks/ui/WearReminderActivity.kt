package io.github.ronganam.dana.wear.tasks

import io.github.ronganam.dana.protocol.ReminderAlarm
import io.github.ronganam.dana.protocol.SnoozeRequest
import io.github.ronganam.dana.protocol.TaskStatusRequest
import io.github.ronganam.dana.protocol.WearPaths
import android.content.Context
import android.os.Build
import android.os.Bundle
import android.os.VibrationEffect
import android.os.Vibrator
import android.view.HapticFeedbackConstants
import android.view.WindowManager
import androidx.activity.ComponentActivity
import androidx.activity.compose.BackHandler
import androidx.activity.compose.setContent
import androidx.compose.animation.AnimatedContent
import androidx.compose.animation.core.tween
import androidx.compose.animation.fadeIn
import androidx.compose.animation.fadeOut
import androidx.compose.animation.togetherWith
import androidx.compose.foundation.Canvas
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.focusable
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.filled.KeyboardArrowLeft
import androidx.compose.material.icons.automirrored.filled.KeyboardArrowRight
import androidx.compose.material.icons.filled.Check
import androidx.compose.material.icons.filled.Close
import androidx.compose.material.icons.outlined.Snooze
import androidx.compose.material.icons.outlined.WbSunny
import androidx.compose.material.icons.outlined.DirectionsCar
import androidx.compose.material.icons.outlined.Home
import androidx.compose.material.icons.outlined.Work
import androidx.compose.material.icons.outlined.Cottage
import androidx.compose.material.icons.outlined.FitnessCenter
import androidx.compose.material.icons.outlined.School
import androidx.compose.material.icons.outlined.ShoppingCart
import androidx.compose.material.icons.outlined.Place
import androidx.compose.material.icons.filled.SouthWest
import androidx.compose.material.icons.filled.NorthEast
import androidx.compose.runtime.*
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.ui.res.pluralStringResource
import androidx.lifecycle.lifecycleScope
import androidx.wear.compose.foundation.ExperimentalWearFoundationApi
import androidx.wear.compose.foundation.lazy.ScalingLazyColumn
import androidx.wear.compose.foundation.lazy.items
import androidx.wear.compose.foundation.lazy.rememberScalingLazyListState
import androidx.wear.compose.material.PositionIndicator
import androidx.wear.compose.material.Scaffold
import androidx.wear.compose.material.TimeText
import io.github.ronganam.dana.wear.tasks.ui.TaskRow
import io.github.ronganam.dana.wear.ui.components.ScreenHeader
import io.github.ronganam.dana.wear.ui.components.TextButton
import io.github.ronganam.dana.wear.ui.components.TonalButton
import io.github.ronganam.dana.wear.ui.components.rotaryScroll
import kotlinx.coroutines.launch
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.focus.FocusRequester
import androidx.compose.ui.focus.focusRequester
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.input.rotary.onRotaryScrollEvent
import androidx.compose.ui.platform.LocalView
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.text.style.TextDirection
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.wear.compose.foundation.CurvedLayout
import androidx.wear.compose.material.curvedText
import androidx.wear.compose.material.Icon
import androidx.wear.compose.material.Text
import androidx.compose.ui.semantics.Role
import io.github.ronganam.dana.wear.ui.components.EdgeButton
import io.github.ronganam.dana.wear.ui.components.EdgeButtonHeight
import io.github.ronganam.dana.wear.ui.components.HueDot
import io.github.ronganam.dana.wear.ui.theme.DanaInsets
import io.github.ronganam.dana.wear.ui.theme.DanaType
import io.github.ronganam.dana.wear.ui.theme.DanaWear
import io.github.ronganam.dana.wear.ui.theme.DanaWearTheme
import com.google.android.gms.wearable.Wearable
import kotlin.math.abs
import kotlin.math.cos
import kotlin.math.sin
import io.github.ronganam.dana.wear.R
import androidx.compose.ui.res.stringResource

/**
 * The watch's alarm screen: one instance showing every reminder that rings
 * now ([WearRinging]). Each alarm the phone forwards reaches it in an intent
 * ([WearReminderListenerService.alarmIntent]) and joins the set, also while
 * it is up. One haptic alarm for the set: an arrival while it vibrates
 * changes nothing, an arrival after the user silenced it is a short buzz. It
 * closes when the last reminder is handled, here or on the phone.
 */
class WearReminderActivity : ComponentActivity() {

    private var vibrator: Vibrator? = null
    private var ringing = false
    private val set = WearRinging

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)

        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O_MR1) {
            setShowWhenLocked(true)
            setTurnScreenOn(true)
        } else {
            @Suppress("DEPRECATION")
            window.addFlags(
                WindowManager.LayoutParams.FLAG_SHOW_WHEN_LOCKED or
                WindowManager.LayoutParams.FLAG_TURN_SCREEN_ON
            )
        }

        // A set that is not silenced vibrates (also after the activity was recreated).
        val ring = set.join(WearReminderListenerService.alarm(intent))
        if (!set.silenced) startVibration() else if (ring == WearRing.BUZZ) buzz()

        // The last reminder was handled (here or on the phone): close.
        lifecycleScope.launch {
            set.reminders.collect { if (it.isEmpty() && !isFinishing) finish() }
        }

        val options = wearSnoozeOptions(this, WearReminderSync.zones(this))

        setContent {
            DanaWearTheme {
                val reminders by set.reminders.collectAsState()
                WearRingingScreen(
                    reminders = reminders,
                    options = options,
                    onQuiet = ::quiet,
                    onComplete = { taskId ->
                        quiet()
                        WearReminderSync.handledOnWatch(this, taskId)
                        sendAction(WearPaths.UPDATE_TASK_STATUS, TaskStatusRequest(taskId, "completed").encode())
                    },
                    onSnooze = { taskIds, option ->
                        quiet()
                        taskIds.forEach { taskId ->
                            WearReminderSync.handledOnWatch(this, taskId)
                            sendAction(WearPaths.SNOOZE_TASK, option.request(taskId).encode())
                        }
                    },
                    onDismiss = {
                        stopVibration()
                        set.reminders.value.forEach { WearReminderSync.handledOnWatch(this, it.taskId) }
                        finish()
                    }
                )
            }
        }
    }

    override fun onNewIntent(intent: android.content.Intent) {
        super.onNewIntent(intent)
        setIntent(intent)
        when (set.join(WearReminderListenerService.alarm(intent))) {
            WearRing.START -> startVibration()
            WearRing.BUZZ -> buzz()
            WearRing.NONE -> Unit
        }
    }

    private fun sendAction(path: String, payload: String) {
        val app = applicationContext
        Wearable.getNodeClient(app).connectedNodes
            .addOnSuccessListener { nodes ->
                val phoneId = nodes.firstOrNull()?.id ?: return@addOnSuccessListener
                Wearable.getMessageClient(app)
                    .sendMessage(phoneId, path, payload.toByteArray())
            }
    }

    /** The user is handling the set: the alarm stops, and later arrivals only buzz. */
    private fun quiet() {
        stopVibration()
        set.silence()
    }

    private fun startVibration() {
        if (ringing) return
        ringing = true
        @Suppress("DEPRECATION")
        vibrator = getSystemService(Context.VIBRATOR_SERVICE) as Vibrator
        val pattern = longArrayOf(0, 1000, 500, 1000)
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
            vibrator?.vibrate(VibrationEffect.createWaveform(pattern, 0))
        } else {
            @Suppress("DEPRECATION")
            vibrator?.vibrate(pattern, 0)
        }
    }

    private fun stopVibration() {
        ringing = false
        vibrator?.cancel()
    }

    /** A reminder joined a silenced set: one short buzz. */
    private fun buzz() {
        @Suppress("DEPRECATION")
        (getSystemService(Context.VIBRATOR_SERVICE) as Vibrator)
            .vibrate(VibrationEffect.createOneShot(300, VibrationEffect.DEFAULT_AMPLITUDE))
    }

    /** Closing (Dismiss, swipe back, the last one handled) ends the set: the next reminder starts a new one. */
    override fun finish() {
        stopVibration()
        set.clear()
        super.finish()
    }

    override fun onDestroy() {
        stopVibration()
        super.onDestroy()
    }
}

/** One snooze the watch offers; [request] is what [WearPaths.SNOOZE_TASK] sends to the phone. */
data class WearSnooze(
    val group: String,
    val label: String,
    val detail: String?,
    val sentence: String,
    val type: String,
    val minutes: Int = 0,
    val location: String = "",
    val event: String = "",
    val action: String = ""
) {
    fun request(taskId: String): SnoozeRequest = when (type) {
        "time" -> SnoozeRequest(taskId, type, minutes = minutes)
        "location" -> SnoozeRequest(taskId, type, location = location, event = event)
        "car" -> SnoozeRequest(taskId, type, action = action)
        else -> SnoozeRequest(taskId, type)
    }
}

/** Same choices as the phone's dial: time, waking up, the car, then each place (arrive / leave). */
fun wearSnoozeOptions(context: Context, zones: List<String>): List<WearSnooze> = buildList {
    fun s(id: Int): String = context.getString(id)
    listOf(R.string.reminder_snooze_15_min to 15, R.string.snooze_1_hour to 60, R.string.snooze_3_hours to 180, R.string.snooze_1_day to 1440).forEach { (id, m) ->
        val l = s(id)
        add(WearSnooze(s(R.string.snooze_group_time), l, null, context.getString(R.string.snooze_in, l), "time", minutes = m))
    }
    add(WearSnooze(s(R.string.snooze_wake_up), s(R.string.snooze_wake_up), null, s(R.string.snooze_wake_sentence), "wake"))
    add(WearSnooze(s(R.string.snooze_group_car), s(R.string.snooze_get_in), s(R.string.snooze_the_car), s(R.string.snooze_get_in_sentence), "car", action = "enter"))
    add(WearSnooze(s(R.string.snooze_group_car), s(R.string.snooze_get_out), s(R.string.snooze_of_the_car), s(R.string.snooze_get_out_sentence), "car", action = "leave"))
    zones.forEach { z ->
        add(WearSnooze(s(R.string.snooze_group_place), s(R.string.snooze_arrive), context.getString(R.string.snooze_at, z), context.getString(R.string.snooze_arrive_sentence, z), "location", location = z, event = "arrive"))
        add(WearSnooze(s(R.string.snooze_group_place), s(R.string.snooze_leave), z, context.getString(R.string.snooze_leave_sentence, z), "location", location = z, event = "leave"))
    }
}

/** The snooze picker's subject in a list: every reminder left. */
private const val ALL = "\u0000all"

/**
 * What the alarm shows for [reminders]. One: [WearReminderAlarmScreen], as it
 * always was. Several (and from then on, until the screen closes):
 * [WearReminderListScreen]. [onQuiet]: the user started handling them.
 */
@Composable
fun WearRingingScreen(
    reminders: List<ReminderAlarm>,
    options: List<WearSnooze>,
    onQuiet: () -> Unit,
    onComplete: (taskId: String) -> Unit,
    onSnooze: (taskIds: List<String>, WearSnooze) -> Unit,
    onDismiss: () -> Unit
) {
    // Once a list, it stays one: the layout never changes under the finger as rows leave.
    var wasSeveral by rememberSaveable { mutableStateOf(false) }
    LaunchedEffect(reminders.size) { if (reminders.size > 1) wasSeveral = true }
    val only = reminders.singleOrNull()
    when {
        reminders.isEmpty() -> Box(Modifier.fillMaxSize().background(DanaWear.Canvas))
        !wasSeveral && only != null -> WearReminderAlarmScreen(
            taskTitle = only.title,
            priority = only.priority,
            triggerType = only.triggerType,
            options = options,
            onPickerOpen = onQuiet,
            onComplete = { onComplete(only.taskId) },
            onSnooze = { onSnooze(listOf(only.taskId), it) },
            onDismiss = onDismiss
        )
        else -> WearReminderListScreen(reminders, options, onQuiet, onComplete, onSnooze, onDismiss)
    }
}

/**
 * Several reminders that ring together: how many, then each as a Reminders
 * row (a tap opens Done and Snooze under it; Done plays the list's motion),
 * then "Snooze all" and Dismiss. Snooze, for a row or for all, is the alarm's
 * picker ([SnoozePickerScreen]); swipe back returns to the list.
 */
@OptIn(ExperimentalWearFoundationApi::class)
@Composable
fun WearReminderListScreen(
    reminders: List<ReminderAlarm>,
    options: List<WearSnooze>,
    onQuiet: () -> Unit,
    onComplete: (taskId: String) -> Unit,
    onSnooze: (taskIds: List<String>, WearSnooze) -> Unit,
    onDismiss: () -> Unit
) {
    val view = LocalView.current
    // The snooze picker's subject: a task id, [ALL], or none (the list).
    var picking by rememberSaveable { mutableStateOf<String?>(null) }
    var expanded by remember { mutableStateOf<String?>(null) }
    var completing by remember { mutableStateOf(emptySet<String>()) }
    val today = remember { java.time.LocalDate.now() }
    val listState = rememberScalingLazyListState(initialCenterItemIndex = 0)
    val focusRequester = remember { FocusRequester() }
    val subject = picking

    if (subject != null) {
        SnoozePickerScreen(
            options = options,
            onConfirm = { option ->
                picking = null
                onSnooze(if (subject == ALL) reminders.map { it.taskId } else listOf(subject), option)
            },
            onBack = { picking = null }
        )
    } else {
        Scaffold(
            timeText = { TimeText() },
            positionIndicator = { PositionIndicator(scalingLazyListState = listState) }
        ) {
            ScalingLazyColumn(
                state = listState,
                autoCentering = null,
                modifier = Modifier
                    .fillMaxSize()
                    .background(DanaWear.Canvas)
                    .rotaryScroll(listState, focusRequester),
                horizontalAlignment = Alignment.CenterHorizontally,
                verticalArrangement = Arrangement.spacedBy(4.dp),
                contentPadding = DanaInsets.screen()
            ) {
                item(key = "title") {
                    ScreenHeader(pluralStringResource(R.plurals.reminders_ringing, reminders.size, reminders.size))
                }
                items(reminders, key = { it.taskId }) { r ->
                    TaskRow(
                        task = WearTask(r.taskId, extractLeadingEmoji(r.title).second, null, r.priority, null, "needs_action", null, null),
                        hue = DanaWear.groupHue(null),
                        today = today,
                        isExpanded = expanded == r.taskId,
                        completing = r.taskId in completing,
                        onClick = {
                            onQuiet()
                            expanded = if (expanded == r.taskId) null else r.taskId
                        },
                        onComplete = {
                            view.performHapticFeedback(HapticFeedbackConstants.CONFIRM)
                            completing = completing + r.taskId
                            expanded = null
                        },
                        onFolded = {
                            onComplete(r.taskId)
                            completing = completing - r.taskId
                        },
                        onSnooze = {
                            picking = r.taskId
                            expanded = null
                        }
                    )
                }
                item(key = "snooze_all") {
                    TonalButton(
                        stringResource(if (reminders.size > 1) R.string.snooze_all else R.string.snooze),
                        onClick = { onQuiet(); picking = ALL },
                        icon = Icons.Outlined.Snooze,
                        modifier = Modifier.padding(top = 4.dp)
                    )
                }
                item(key = "dismiss") {
                    TextButton(stringResource(R.string.dismiss), onClick = onDismiss, color = DanaWear.InkSoft)
                }
            }
        }
    }
}

/** The alarm's snooze picker on its own screen: the crown steps through [options], a tap confirms, back returns. */
@Composable
private fun SnoozePickerScreen(options: List<WearSnooze>, onConfirm: (WearSnooze) -> Unit, onBack: () -> Unit) {
    val view = LocalView.current
    val focusRequester = remember { FocusRequester() }
    var index by remember { mutableIntStateOf(1) } // "1 hour" — the usual pick
    val accumulated = remember { FloatArray(1) }

    LaunchedEffect(Unit) { runCatching { focusRequester.requestFocus() } }
    BackHandler(onBack = onBack)

    fun step(delta: Int) {
        val next = (index + delta).coerceIn(0, options.lastIndex)
        if (next != index) {
            index = next
            view.performHapticFeedback(HapticFeedbackConstants.CLOCK_TICK)
        }
    }

    Box(
        modifier = Modifier
            .fillMaxSize()
            .background(DanaWear.Canvas)
            .onRotaryScrollEvent { e ->
                accumulated[0] += e.verticalScrollPixels
                if (abs(accumulated[0]) >= ROTARY_STEP_PX) {
                    val dir = if (accumulated[0] > 0) 1 else -1
                    accumulated[0] = 0f
                    step(dir)
                }
                true
            }
            .focusRequester(focusRequester)
            .focusable(),
        contentAlignment = Alignment.Center
    ) {
        SnoozePicker(options = options, index = index, onStep = ::step, onConfirm = { onConfirm(options[index]) })
    }
}

/**
 * The watch alarm, in Dana's shared language: a curved kicker (warm: it needs
 * you now), the title large in the system sans, Snooze (tonal) and Dismiss
 * (outlined) as round buttons, and Done as the filled edge button — the one
 * primary action.
 *
 * Snoozing is the watch's version of the phone's drag dial: turn the crown
 * (or bezel) — or tap Snooze — and the screen becomes a picker. Each click of
 * the crown steps to the next option (time → wake up → car → places), a ring
 * of dots around the edge shows where you are, and the centre reads out the
 * result. Tap it, or the Snooze pill, to confirm; swipe back to return.
 */
@Composable
fun WearReminderAlarmScreen(
    taskTitle: String,
    priority: String,
    triggerType: String,
    options: List<WearSnooze>,
    onPickerOpen: () -> Unit,
    onComplete: () -> Unit,
    onSnooze: (WearSnooze) -> Unit,
    onDismiss: () -> Unit
) {
    val view = LocalView.current
    val focusRequester = remember { FocusRequester() }
    var picking by remember { mutableStateOf(false) }
    var index by remember { mutableIntStateOf(1) } // "1 hour" — the usual pick
    val accumulated = remember { FloatArray(1) }
    val cleanTitle = remember(taskTitle) { extractLeadingEmoji(taskTitle).second }
    val now = remember { java.time.LocalTime.now() }

    LaunchedEffect(Unit) { runCatching { focusRequester.requestFocus() } }
    LaunchedEffect(picking) {
        if (picking) onPickerOpen()
        runCatching { focusRequester.requestFocus() }
    }
    BackHandler(enabled = picking) { picking = false }

    fun step(delta: Int) {
        val next = (index + delta).coerceIn(0, options.lastIndex)
        if (next != index) {
            index = next
            view.performHapticFeedback(HapticFeedbackConstants.CLOCK_TICK)
        }
    }

    Box(
        modifier = Modifier
            .fillMaxSize()
            .background(DanaWear.Canvas)
            .onRotaryScrollEvent { e ->
                accumulated[0] += e.verticalScrollPixels
                if (abs(accumulated[0]) >= ROTARY_STEP_PX) {
                    val dir = if (accumulated[0] > 0) 1 else -1
                    accumulated[0] = 0f
                    if (!picking) {
                        picking = true
                        view.performHapticFeedback(HapticFeedbackConstants.CLOCK_TICK)
                    } else step(dir)
                }
                true
            }
            .focusRequester(focusRequester)
            .focusable(),
        contentAlignment = Alignment.Center
    ) {
        AnimatedContent(
            targetState = picking,
            transitionSpec = { fadeIn(tween(160)) togetherWith fadeOut(tween(120)) },
            label = "mode"
        ) { isPicking ->
            if (!isPicking) {
                AlarmFace(
                    kicker = triggerName(triggerType).let { t ->
                        val time = "%02d:%02d".format(now.hour, now.minute)
                        if (t == null) stringResource(R.string.reminder_kicker, time) else stringResource(R.string.reminder_kicker_trigger, time, stringResource(t))
                    },
                    priority = priority,
                    title = cleanTitle,
                    onSnooze = { picking = true },
                    onComplete = onComplete,
                    onDismiss = onDismiss
                )
            } else {
                SnoozePicker(
                    options = options,
                    index = index,
                    onStep = ::step,
                    onConfirm = { onSnooze(options[index]) }
                )
            }
        }
    }
}

private const val ROTARY_STEP_PX = 48f

@Composable
private fun AlarmFace(
    kicker: String,
    priority: String,
    title: String,
    onSnooze: () -> Unit,
    onComplete: () -> Unit,
    onDismiss: () -> Unit
) {
    val high = priority.equals("high", ignoreCase = true)
    Box(Modifier.fillMaxSize()) {
        CurvedLayout(anchor = 270f, modifier = Modifier.padding(top = 8.dp)) {
            curvedText(text = kicker, fontSize = 12.sp, color = DanaWear.Warm)
        }
        Column(
            Modifier
                .fillMaxSize()
                .padding(horizontal = DanaInsets.side() + 10.dp)
                .padding(top = 30.dp, bottom = EdgeButtonHeight + 6.dp),
            horizontalAlignment = Alignment.CenterHorizontally
        ) {
            if (high) Row(verticalAlignment = Alignment.CenterVertically) {
                HueDot(DanaWear.Warm, 6.dp)
                Spacer(Modifier.width(6.dp))
                Text(stringResource(R.string.reminder_high_priority), style = DanaType.Label, color = DanaWear.Warm)
            }
            Column(
                Modifier.weight(1f).fillMaxWidth(),
                horizontalAlignment = Alignment.CenterHorizontally,
                verticalArrangement = Arrangement.Center
            ) {
                Text(
                    text = title,
                    style = DanaType.Title.copy(
                        fontSize = if (title.length > 40) 17.sp else 20.sp,
                        lineHeight = if (title.length > 40) 21.sp else 24.sp,
                        textDirection = TextDirection.Content
                    ),
                    color = DanaWear.Ink,
                    textAlign = TextAlign.Center,
                    maxLines = 3,
                    overflow = TextOverflow.Ellipsis
                )
            }
            Row(horizontalArrangement = Arrangement.spacedBy(20.dp), verticalAlignment = Alignment.Top) {
                RoundAction(Icons.Outlined.Snooze, stringResource(R.string.snooze), tonal = true, onClick = onSnooze)
                RoundAction(Icons.Filled.Close, stringResource(R.string.dismiss), tonal = false, onClick = onDismiss)
            }
        }
        EdgeButton(onClick = onComplete, contentDescription = stringResource(R.string.done), modifier = Modifier.align(Alignment.BottomCenter)) {
            Row(verticalAlignment = Alignment.CenterVertically) {
                Icon(Icons.Filled.Check, contentDescription = null, tint = DanaWear.OnFilled, modifier = Modifier.size(22.dp))
                Spacer(Modifier.width(6.dp))
                Text(stringResource(R.string.done), style = DanaType.Button, color = DanaWear.OnFilled)
            }
        }
    }
}

/** A secondary alarm action: a 48dp round button (tonal, or outlined) with its word under it. */
@Composable
private fun RoundAction(icon: ImageVector, label: String, tonal: Boolean, onClick: () -> Unit) {
    Column(horizontalAlignment = Alignment.CenterHorizontally) {
        Box(
            Modifier
                .size(48.dp)
                .clip(CircleShape)
                .then(
                    if (tonal) Modifier.background(DanaWear.AccentContainer)
                    else Modifier.background(DanaWear.Surface).border(1.dp, DanaWear.Outline, CircleShape)
                )
                .clickable(role = Role.Button, onClick = onClick),
            contentAlignment = Alignment.Center
        ) {
            Icon(icon, contentDescription = label, tint = DanaWear.Ink, modifier = Modifier.size(22.dp))
        }
        Text(label, style = DanaType.Label, color = DanaWear.InkSoft, modifier = Modifier.padding(top = 2.dp))
    }
}

@Composable
private fun SnoozePicker(
    options: List<WearSnooze>,
    index: Int,
    onStep: (Int) -> Unit,
    onConfirm: () -> Unit
) {
    val opt = options[index]
    Box(Modifier.fillMaxSize()) {
        // Bezel ring: one small marker per option along the edge, so you can see
        // what's where — "15m"/"1h" for times, a sun, the car, each place's icon
        // (with an in / out arrow). The current one is filled in accent.
        BoxWithConstraints(Modifier.fillMaxSize()) {
            val n = options.size
            val span = 256f // clockwise from lower-left over the top; the gap holds the label
            val half = minOf(maxWidth, maxHeight) / 2
            // Shrink markers when there are many places so they never touch.
            val gap = (half.value - 16f) * Math.toRadians(span.toDouble()).toFloat() / (n - 1).coerceAtLeast(1)
            val marker = gap.coerceIn(14f, 22f).dp
            val r = half - marker / 2 - 3.dp
            options.forEachIndexed { i, o ->
                val a = Math.toRadians((-90f - span / 2f + span * i / (n - 1).coerceAtLeast(1)).toDouble())
                val selected = i == index
                val size = if (selected) marker + 6.dp else marker
                Box(
                    Modifier
                        .offset(
                            x = half + r * cos(a).toFloat() - size / 2,
                            y = half + r * sin(a).toFloat() - size / 2
                        )
                        .size(size)
                        .clip(CircleShape)
                        .then(if (selected) Modifier.background(DanaWear.Filled) else Modifier)
                        .clickable { onStep(i - index) },
                    contentAlignment = Alignment.Center
                ) {
                    SnoozeMarker(o, tint = if (selected) DanaWear.OnFilled else DanaWear.InkSoft, size = size)
                }
            }
        }
        val groupLine = stringResource(R.string.snooze_group, opt.group)
        CurvedLayout(anchor = 90f, modifier = Modifier.padding(bottom = 16.dp)) {
            curvedText(
                text = groupLine,
                fontSize = 12.sp, color = DanaWear.Accent,
                angularDirection = androidx.wear.compose.foundation.CurvedDirection.Angular.CounterClockwise
            )
        }
        Row(
            Modifier.fillMaxSize().padding(horizontal = 20.dp),
            verticalAlignment = Alignment.CenterVertically
        ) {
            StepArrow(Icons.AutoMirrored.Filled.KeyboardArrowLeft, stringResource(R.string.previous), enabled = index > 0) { onStep(-1) }
            Column(
                Modifier
                    .weight(1f)
                    .clip(RoundedCornerShape(20.dp))
                    .clickable(onClick = onConfirm)
                    .padding(vertical = 8.dp),
                horizontalAlignment = Alignment.CenterHorizontally
            ) {
                Text(
                    opt.label,
                    style = DanaType.Name.copy(fontSize = 28.sp, lineHeight = 32.sp, fontFeatureSettings = "tnum"),
                    color = DanaWear.Ink, textAlign = TextAlign.Center, maxLines = 1
                )
                opt.detail?.let {
                    Text(
                        it, color = DanaWear.InkSoft,
                        textAlign = TextAlign.Center, maxLines = 1, overflow = TextOverflow.Ellipsis,
                        style = DanaType.Body.copy(fontSize = 16.sp)
                    )
                }
                Spacer(Modifier.height(10.dp))
                Box(
                    Modifier
                        .heightIn(min = 40.dp)
                        .clip(RoundedCornerShape(50))
                        .background(DanaWear.Filled)
                        .padding(horizontal = 18.dp, vertical = 10.dp),
                    contentAlignment = Alignment.Center
                ) {
                    Text(stringResource(R.string.snooze), style = DanaType.Button, color = DanaWear.OnFilled)
                }
            }
            StepArrow(Icons.AutoMirrored.Filled.KeyboardArrowRight, stringResource(R.string.next), enabled = index < options.lastIndex) { onStep(1) }
        }
    }
}

@Composable
private fun StepArrow(icon: ImageVector, label: String, enabled: Boolean, onClick: () -> Unit) {
    Box(
        Modifier
            .size(48.dp)
            .clip(CircleShape)
            .clickable(enabled = enabled, role = Role.Button, onClick = onClick),
        contentAlignment = Alignment.Center
    ) {
        Icon(icon, contentDescription = label, tint = if (enabled) DanaWear.InkSoft else Color.Transparent, modifier = Modifier.size(22.dp))
    }
}

/** The ring marker for one option: short text for times, an icon (+ in/out arrow) for the rest. */
@Composable
private fun SnoozeMarker(o: WearSnooze, tint: Color, size: Dp) {
    if (o.type == "time") {
        val short = when (o.minutes) {
            15 -> stringResource(R.string.snooze_short_15)
            60 -> stringResource(R.string.snooze_short_60)
            180 -> stringResource(R.string.snooze_short_180)
            1440 -> stringResource(R.string.snooze_short_1440)
            else -> stringResource(R.string.snooze_short_minutes, o.minutes)
        }
        Text(short, style = DanaType.Label.copy(fontFeatureSettings = "tnum"), fontSize = (size.value * 0.45f).coerceAtLeast(10f).sp, color = tint, maxLines = 1)
        return
    }
    val icon = when (o.type) {
        "wake" -> Icons.Outlined.WbSunny
        "car" -> Icons.Outlined.DirectionsCar
        else -> zoneIcon(o.location)
    }
    val inOut = when {
        o.type == "location" && o.event == "arrive" || o.type == "car" && o.action == "enter" -> Icons.Filled.SouthWest
        o.type == "location" || o.type == "car" -> Icons.Filled.NorthEast
        else -> null
    }
    Box(Modifier.fillMaxSize(), contentAlignment = Alignment.Center) {
        Icon(icon, contentDescription = o.sentence, tint = tint, modifier = Modifier.size(size * 0.62f))
        if (inOut != null) {
            Icon(
                inOut, contentDescription = null, tint = tint,
                modifier = Modifier.align(Alignment.TopEnd).size(size * 0.36f)
            )
        }
    }
}

/** A recognisable icon for a zone name (English or Hebrew). */
private fun zoneIcon(zone: String): ImageVector {
    val z = zone.lowercase()
    return when {
        "home" in z || "בית" in z && "אמא" !in z && "הורים" !in z -> Icons.Outlined.Home
        "work" in z || "office" in z || "עבודה" in z || "משרד" in z -> Icons.Outlined.Work
        "parent" in z || "mom" in z || "אמא" in z || "הורים" in z -> Icons.Outlined.Cottage
        "gym" in z || "חדר כושר" in z -> Icons.Outlined.FitnessCenter
        "school" in z || "university" in z || "בית ספר" in z -> Icons.Outlined.School
        "shop" in z || "market" in z || "סופר" in z -> Icons.Outlined.ShoppingCart
        else -> Icons.Outlined.Place
    }
}

private fun triggerName(type: String): Int? = when (type.lowercase()) {
    "location_arrive", "location_leave" -> R.string.trigger_place
    "car_enter", "car_leave" -> R.string.trigger_car
    "wake" -> R.string.trigger_wake
    else -> null
}

private fun extractLeadingEmoji(text: String): Pair<String?, String> {
    if (text.isEmpty()) return Pair(null, text)
    val codePoint = text.codePointAt(0)
    val isEmoji = (codePoint in 0x1F300..0x1F9FF) ||
            (codePoint in 0x1FA00..0x1FAFF) ||
            (codePoint in 0x2600..0x27BF) ||
            (codePoint in 0x1F1E6..0x1F1FF)
    if (isEmoji) {
        val emojiStr = String(Character.toChars(codePoint))
        var remaining = text.substring(emojiStr.length)
        remaining = remaining.trimStart { it == ' ' || it == '-' || it == ':' || it == '–' }
        return Pair(emojiStr, remaining)
    }
    return Pair(null, text)
}
