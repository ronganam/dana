package io.github.ronganam.dana.wear.face

import android.os.Bundle
import androidx.activity.ComponentActivity
import androidx.activity.compose.setContent
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.widthIn
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableLongStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.focus.FocusRequester
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.text.style.TextDirection
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.wear.compose.foundation.ExperimentalWearFoundationApi
import androidx.wear.compose.foundation.lazy.ScalingLazyColumn
import androidx.wear.compose.foundation.lazy.ScalingLazyListScope
import androidx.wear.compose.foundation.lazy.items
import androidx.wear.compose.foundation.lazy.rememberScalingLazyListState
import androidx.wear.compose.material.PositionIndicator
import androidx.wear.compose.material.Scaffold
import androidx.wear.compose.material.Text
import androidx.wear.compose.material.TimeText
import io.github.ronganam.dana.protocol.AgendaGlance
import io.github.ronganam.dana.wear.R
import io.github.ronganam.dana.wear.live.WatchWaiting
import io.github.ronganam.dana.wear.ui.components.GroupLabel
import io.github.ronganam.dana.wear.ui.components.QuietLine
import io.github.ronganam.dana.wear.ui.components.RowShape
import io.github.ronganam.dana.wear.ui.components.ScreenHeader
import io.github.ronganam.dana.wear.ui.components.rotaryScroll
import io.github.ronganam.dana.wear.ui.theme.DanaInsets
import io.github.ronganam.dana.wear.ui.theme.DanaType
import io.github.ronganam.dana.wear.ui.theme.DanaWear
import io.github.ronganam.dana.wear.ui.theme.DanaWearTheme
import kotlinx.coroutines.delay
import java.time.ZoneId

/**
 * Everything the watch face had no room for: the coming events under their days and the
 * add-ons' lines (the next trains), the one that was tapped first. Opened from the face's events, ring and train.
 */
class AgendaActivity : ComponentActivity() {
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        WatchWaiting.init(this)
        setContent { DanaWearTheme { AgendaScreen(glancesFirst = intent.getBooleanExtra(EXTRA_GLANCES, false)) } }
    }

    override fun onStart() {
        super.onStart()
        WatchWaiting.requestFresh(this)
    }

    companion object {
        /** Opened from the train: those lines first. */
        const val EXTRA_GLANCES = "glances"
    }
}

@OptIn(ExperimentalWearFoundationApi::class)
@Composable
private fun AgendaScreen(glancesFirst: Boolean) {
    val snapshot by WatchWaiting.snapshot.collectAsState()
    var now by remember { mutableLongStateOf(System.currentTimeMillis()) }
    LaunchedEffect(Unit) {
        while (true) {
            delay(60_000L - System.currentTimeMillis() % 60_000L)
            now = System.currentTimeMillis()
        }
    }
    val agenda = snapshot?.agenda
    val model = remember(agenda) { agenda?.let { FaceModel(it, ZoneId.systemDefault()) } }
    val days = remember(model, now) { model?.days(now).orEmpty() }
    val glances = remember(model, now) { model?.glances(now).orEmpty() }
    val listState = rememberScalingLazyListState(initialCenterItemIndex = 0)
    val focusRequester = remember { FocusRequester() }
    Scaffold(timeText = { TimeText() }, positionIndicator = { PositionIndicator(scalingLazyListState = listState) }) {
        ScalingLazyColumn(
            state = listState,
            autoCentering = null,
            modifier = Modifier.fillMaxSize().rotaryScroll(listState, focusRequester),
            horizontalAlignment = Alignment.CenterHorizontally,
            contentPadding = DanaInsets.screen(),
            verticalArrangement = Arrangement.spacedBy(4.dp),
        ) {
            item { ScreenHeader(stringResource(R.string.agenda_title)) }
            if (days.isEmpty() && glances.isEmpty()) item { QuietLine(stringResource(if (agenda == null) R.string.open_dana_on_phone else R.string.face_nothing)) }
            if (glancesFirst) glanceRows(glances)
            for (day in days) {
                item { GroupLabel(day.name, DanaWear.Sky) }
                items(day.events) { e ->
                    AgendaRow(if (e.allDay) stringResource(R.string.agenda_all_day) else model!!.clock(e.start), e.title, e.place, if (e.start <= now && !e.allDay) DanaWear.Accent else DanaWear.Sky)
                }
            }
            if (!glancesFirst) glanceRows(glances)
        }
    }
}

private fun ScalingLazyListScope.glanceRows(glances: Map<String, List<AgendaGlance>>) {
    for ((source, rows) in glances) {
        item { GroupLabel(source, DanaWear.Teal) }
        items(rows) { AgendaRow(it.title, it.text.replaceFirstChar { c -> c.uppercase() }, it.note, DanaWear.Teal) }
    }
}

/** A time and what is then; the times of a day stand under each other. */
@Composable
private fun AgendaRow(lead: String, title: String, supporting: String, hue: Color) {
    Row(Modifier.fillMaxWidth().clip(RowShape).background(DanaWear.Surface).padding(horizontal = 14.dp, vertical = 9.dp)) {
        Text(lead, style = DanaType.Row.copy(fontFeatureSettings = "tnum"), color = hue, modifier = Modifier.widthIn(min = 42.dp))
        Column(Modifier.padding(start = 8.dp)) {
            Text(title, style = DanaType.Row.copy(textDirection = TextDirection.Ltr), color = DanaWear.Ink, maxLines = 2, overflow = TextOverflow.Ellipsis)
            if (supporting.isNotBlank()) Text(supporting, style = DanaType.Supporting.copy(textDirection = TextDirection.Ltr), color = DanaWear.InkSoft, maxLines = 2, overflow = TextOverflow.Ellipsis)
        }
    }
}
