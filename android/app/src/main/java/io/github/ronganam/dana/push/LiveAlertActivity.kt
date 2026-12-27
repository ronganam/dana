package io.github.ronganam.dana.push

import android.app.KeyguardManager
import android.content.Intent
import android.os.Build
import android.os.Bundle
import android.view.WindowManager
import androidx.activity.ComponentActivity
import androidx.activity.compose.setContent
import androidx.activity.enableEdgeToEdge
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.systemBarsPadding
import androidx.compose.foundation.layout.widthIn
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.Button
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.res.painterResource
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.lifecycle.lifecycleScope
import io.github.ronganam.dana.R
import io.github.ronganam.dana.ui.theme.DanaTheme
import io.github.ronganam.dana.ui.theme.ThemeSettings
import kotlinx.coroutines.Job
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch

/**
 * The screen of a [LiveAlert]: what to do now ("Get off next · Haifa"), in
 * letters read at arm's length, over the lock screen too. "Got it" ends the
 * buzzing; it closes by itself when the moment is over.
 */
class LiveAlertActivity : ComponentActivity() {
    private var over: Job? = null

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        enableEdgeToEdge()
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O_MR1) {
            setShowWhenLocked(true)
            setTurnScreenOn(true)
        }
        window.addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)
        show(intent)
    }

    override fun onNewIntent(intent: Intent) {
        super.onNewIntent(intent)
        setIntent(intent)
        show(intent)
    }

    private fun show(intent: Intent) {
        val ring = LiveAlert.Ring.from(intent)?.takeIf { it.untilMs > System.currentTimeMillis() } ?: run { finish(); return }
        over?.cancel()
        over = lifecycleScope.launch {
            launch { LiveAlert.ended.collect { if (it == ring.id) finish() } }
            delay(ring.untilMs - System.currentTimeMillis())
            LiveAlert.stop(applicationContext, ring.id)
            finish()
        }
        ThemeSettings.load(applicationContext)
        setContent {
            DanaTheme {
                LiveAlertScreen(ring, onGotIt = { LiveAlert.stop(applicationContext, ring.id); finish() }, onOpen = { open(ring) })
            }
        }
    }

    private fun open(ring: LiveAlert.Ring) {
        LiveAlert.stop(applicationContext, ring.id)
        val go = { startActivity(LiveActivities.openIntent(this, ring.open)); finish() }
        val lock = getSystemService(KeyguardManager::class.java)
        if (!lock.isKeyguardLocked) go()
        else lock.requestDismissKeyguard(this, object : KeyguardManager.KeyguardDismissCallback() {
            override fun onDismissSucceeded() = go()
            override fun onDismissCancelled() = finish()
            override fun onDismissError() = finish()
        })
    }
}

/** Icon, what to do, when and where, and one big button. */
@Composable
internal fun LiveAlertScreen(ring: LiveAlert.Ring, onGotIt: () -> Unit, onOpen: () -> Unit) {
    val colors = MaterialTheme.colorScheme
    Surface(color = colors.background, modifier = Modifier.fillMaxSize()) {
        Box(Modifier.fillMaxSize().systemBarsPadding().padding(24.dp), contentAlignment = Alignment.TopCenter) {
            Column(Modifier.widthIn(max = 560.dp).fillMaxSize(), horizontalAlignment = Alignment.CenterHorizontally) {
                // In the middle: the notification's heads-up covers the top for a moment.
                Column(
                    Modifier.weight(1f).fillMaxWidth().verticalScroll(rememberScrollState()).padding(vertical = 24.dp),
                    horizontalAlignment = Alignment.CenterHorizontally, verticalArrangement = Arrangement.Center
                ) {
                    Box(Modifier.size(112.dp).clip(CircleShape).background(colors.primary), contentAlignment = Alignment.Center) {
                        Icon(painterResource(LiveActivities.icon(ring.icon)), contentDescription = null, tint = colors.onPrimary, modifier = Modifier.size(56.dp))
                    }
                    Spacer(Modifier.height(32.dp))
                    // "Get off next · Haifa Hof HaKarmel": what to do, then where, each on its own line.
                    val parts = ring.title.split(" · ", limit = 2)
                    Text(parts[0], style = MaterialTheme.typography.displayMedium.copy(fontWeight = FontWeight.Bold, fontSize = 44.sp, lineHeight = 48.sp),
                        color = colors.onBackground, textAlign = TextAlign.Center)
                    parts.getOrNull(1)?.let {
                        Spacer(Modifier.height(8.dp))
                        Text(it, style = MaterialTheme.typography.headlineMedium.copy(fontSize = 28.sp, lineHeight = 34.sp), color = colors.primary, textAlign = TextAlign.Center)
                    }
                    if (ring.text.isNotBlank()) {
                        Spacer(Modifier.height(16.dp))
                        Text(ring.text, style = MaterialTheme.typography.titleLarge.copy(fontWeight = FontWeight.Normal), color = colors.onSurfaceVariant, textAlign = TextAlign.Center)
                    }
                }
                Button(onClick = onGotIt, modifier = Modifier.fillMaxWidth().heightIn(min = 72.dp)) {
                    Text(stringResource(R.string.need_got_it), style = MaterialTheme.typography.headlineSmall)
                }
                if (ring.open.isNotBlank()) TextButton(onClick = onOpen, modifier = Modifier.padding(top = 8.dp).heightIn(min = 48.dp)) {
                    Text(stringResource(R.string.live_alert_open), style = MaterialTheme.typography.titleMedium)
                }
            }
        }
    }
}
