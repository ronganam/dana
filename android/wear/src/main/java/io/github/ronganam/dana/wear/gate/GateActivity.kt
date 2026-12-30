package io.github.ronganam.dana.wear.gate

import android.content.Context
import android.content.Intent
import android.os.Bundle
import android.view.WindowManager
import androidx.activity.ComponentActivity
import androidx.activity.compose.setContent
import androidx.compose.animation.animateColorAsState
import androidx.compose.foundation.Canvas
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.runtime.Composable
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.StrokeCap
import androidx.compose.ui.platform.LocalConfiguration
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.text.style.TextDirection
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.lifecycle.lifecycleScope
import androidx.wear.compose.material.Text
import io.github.ronganam.dana.protocol.WatchGate
import io.github.ronganam.dana.wear.ui.theme.DanaInsets
import io.github.ronganam.dana.wear.ui.theme.DanaType
import io.github.ronganam.dana.wear.ui.theme.DanaWear
import io.github.ronganam.dana.wear.ui.theme.DanaWearTheme
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch

/**
 * The screen of [WatchGates]: the whole of it is the button, over the lock and the watch face (the manifest turns the
 * screen on), and it stays lit. Swiping it away puts the button away for this time. It closes when its moment is over.
 */
class GateActivity : ComponentActivity() {
    private var id: String? = null

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        val first = WatchGates.gate.value
        if (first == null) { finish(); return }
        id = first.id
        WatchGates.shown(this)
        window.addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)
        lifecycleScope.launch {
            delay(SCREEN_ON_MS)
            window.clearFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)
        }
        lifecycleScope.launch {
            WatchGates.gate.collect { if (it == null) finish() else id = it.id }
        }
        setContent {
            DanaWearTheme {
                val gate by WatchGates.gate.collectAsState()
                GateScreen(gate ?: first) { WatchGates.press(this) }
            }
        }
    }

    override fun onDestroy() {
        super.onDestroy()
        WatchGates.onScreen = false
        // Swiped away, or Back: not again for this time.
        if (isFinishing) id?.let { if (WatchGates.gate.value?.id == it) WatchGates.over(this, it) }
    }

    companion object {
        private const val SCREEN_ON_MS = 2 * 60_000L

        fun intent(context: Context): Intent = Intent(context, GateActivity::class.java)
            .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_SINGLE_TOP)
    }
}

/** One round button to the screen's edge: found and pressed without looking. */
@Composable
internal fun GateScreen(gate: WatchGate, onPress: () -> Unit) {
    val large = DanaInsets.large()
    val side = (LocalConfiguration.current.screenWidthDp * 0.13f).dp
    val fill by animateColorAsState(
        when (gate.state) {
            WatchGate.OPENING -> DanaWear.AccentContainer
            WatchGate.OPEN -> DanaWear.Done
            WatchGate.FAILED -> DanaWear.Warm
            else -> DanaWear.Filled
        }, label = "gate"
    )
    val ink = if (gate.state == WatchGate.OPENING) DanaWear.Ink else DanaWear.OnFilled
    Box(
        Modifier.fillMaxSize().background(DanaWear.Canvas).padding(4.dp).clip(CircleShape).background(fill)
            .clickable(role = Role.Button, enabled = gate.state != WatchGate.OPENING, onClick = onPress),
        contentAlignment = Alignment.Center
    ) {
        Column(Modifier.padding(horizontal = side), verticalArrangement = Arrangement.spacedBy(6.dp), horizontalAlignment = Alignment.CenterHorizontally) {
            GateGlyph(ink, open = gate.state == WatchGate.OPEN)
            Text(
                WatchGates.title(LocalContext.current, gate),
                style = DanaType.Name.copy(fontWeight = FontWeight.Bold, fontSize = if (large) 34.sp else 30.sp, lineHeight = if (large) 37.sp else 33.sp),
                color = ink, textAlign = TextAlign.Center, maxLines = 2
            )
            val under = gate.text.ifBlank { gate.name }
            if (under.isNotBlank()) Text(
                under, style = DanaType.Row.copy(textDirection = TextDirection.Content), color = ink.copy(alpha = 0.8f),
                textAlign = TextAlign.Center, maxLines = 2, overflow = TextOverflow.Ellipsis
            )
        }
    }
}

/** A car park barrier: its arm across, or up. */
@Composable
private fun GateGlyph(color: Color, open: Boolean) {
    Canvas(Modifier.size(width = 56.dp, height = 40.dp)) {
        val w = 5.dp.toPx()
        val post = Offset(size.width * 0.16f, size.height * 0.48f)
        drawLine(color, Offset(post.x, size.height - w / 2), post, strokeWidth = w * 1.6f, cap = StrokeCap.Round)
        val end = if (open) Offset(size.width * 0.52f, w / 2) else Offset(size.width - w / 2, post.y)
        drawLine(color, post, end, strokeWidth = w, cap = StrokeCap.Round)
    }
}
