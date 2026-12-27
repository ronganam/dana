package io.github.ronganam.dana.wear.alert

import android.content.Context
import android.content.Intent
import android.os.Bundle
import android.view.WindowManager
import androidx.activity.ComponentActivity
import androidx.activity.compose.setContent
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.runtime.Composable
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableLongStateOf
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalConfiguration
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.text.style.TextDirection
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.lifecycle.Lifecycle
import androidx.lifecycle.lifecycleScope
import androidx.lifecycle.repeatOnLifecycle
import androidx.wear.compose.material.Text
import io.github.ronganam.dana.protocol.WatchAlert
import io.github.ronganam.dana.wear.R
import io.github.ronganam.dana.wear.live.WaitingModel
import io.github.ronganam.dana.wear.ui.theme.DanaInsets
import io.github.ronganam.dana.wear.ui.theme.DanaType
import io.github.ronganam.dana.wear.ui.theme.DanaWear
import io.github.ronganam.dana.wear.ui.theme.DanaWearTheme
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch

/**
 * The screen of [WatchAlerts]: what to do now, the time left and one big "Got it", over the lock and the watch face
 * (the manifest turns the screen on). Swiping it away is "Got it" too. It closes with the alert.
 */
class WatchAlertActivity : ComponentActivity() {
    private var now by mutableLongStateOf(System.currentTimeMillis())
    /** The alert ended by itself or on the phone: closing is not the owner's answer. */
    private var over = false

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        val alert = intent.getStringExtra(EXTRA_ALERT)?.let(WatchAlert::decode)
        if (alert == null || !WatchAlerts.resume(this, alert)) {
            over = true
            finish()
            return
        }
        window.addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)
        lifecycleScope.launch {
            delay(SCREEN_ON_MS)
            window.clearFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)
        }
        lifecycleScope.launch {
            WatchAlerts.ringing.collect { if (it == null && !isFinishing) { over = true; finish() } }
        }
        lifecycleScope.launch {
            repeatOnLifecycle(Lifecycle.State.STARTED) {
                while (true) {
                    now = System.currentTimeMillis()
                    delay(1_000L - now % 1_000L)
                }
            }
        }
        setContent {
            DanaWearTheme {
                val ringing by WatchAlerts.ringing.collectAsState()
                // The last frames of closing keep its words.
                AlertScreen(ringing ?: alert, now, ::gotIt)
            }
        }
    }

    private fun gotIt() {
        if (over) return
        over = true
        WatchAlerts.ringing.value?.let { WatchAlerts.gotIt(this, it.id) }
        finish()
    }

    /** Swiped away, or Back. */
    override fun onPause() {
        super.onPause()
        if (isFinishing) gotIt()
    }

    companion object {
        private const val EXTRA_ALERT = "alert"
        private const val SCREEN_ON_MS = 30_000L

        fun intent(context: Context, alert: WatchAlert): Intent = Intent(context, WatchAlertActivity::class.java)
            .putExtra(EXTRA_ALERT, alert.encode())
            .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_SINGLE_TOP)
    }
}

/** "Get off next · Harbour": what to do, large, then where (else the alert's text), the time left, and the button. */
@Composable
internal fun AlertScreen(alert: WatchAlert, nowMs: Long, onGotIt: () -> Unit) {
    val parts = alert.title.split(" · ", limit = 2)
    val line = parts.getOrNull(1) ?: alert.text
    val large = DanaInsets.large()
    val screen = LocalConfiguration.current
    Column(Modifier.fillMaxSize().background(DanaWear.Canvas)) {
        Column(
            Modifier.weight(0.64f).fillMaxWidth()
                .padding(start = (screen.screenWidthDp * 0.09f).dp, end = (screen.screenWidthDp * 0.09f).dp, top = (screen.screenHeightDp * 0.09f).dp, bottom = 4.dp),
            verticalArrangement = Arrangement.Center, horizontalAlignment = Alignment.CenterHorizontally
        ) {
            Text(
                parts[0], modifier = Modifier.weight(1f, fill = false),
                style = DanaType.Name.copy(fontWeight = FontWeight.Bold, fontSize = if (large) 30.sp else 26.sp, lineHeight = if (large) 33.sp else 29.sp),
                color = DanaWear.Ink, textAlign = TextAlign.Center, maxLines = 2, overflow = TextOverflow.Ellipsis
            )
            if (line.isNotBlank()) Text(
                line, style = DanaType.Row.copy(textDirection = TextDirection.Content), color = DanaWear.InkSoft,
                textAlign = TextAlign.Center, maxLines = 1, overflow = TextOverflow.Ellipsis
            )
            WaitingModel.countdown(alert.momentAt, nowMs)?.let {
                Text(it, style = DanaType.Name.copy(fontSize = 24.sp, lineHeight = 28.sp, fontFeatureSettings = "tnum"), color = DanaWear.Warm, maxLines = 1)
            }
        }
        // To the screen's edge: found without looking.
        Box(
            Modifier.weight(0.36f).fillMaxWidth().background(DanaWear.Filled).clickable(role = Role.Button, onClick = onGotIt),
            contentAlignment = Alignment.Center
        ) {
            Text(stringResource(R.string.alert_got_it), style = DanaType.Button.copy(fontSize = 22.sp, lineHeight = 26.sp, fontWeight = FontWeight.SemiBold), color = DanaWear.OnFilled)
        }
    }
}
