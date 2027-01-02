package io.github.ronganam.dana.push

import android.app.KeyguardManager
import android.app.PendingIntent
import android.content.Context
import android.content.Intent
import android.os.Build
import android.os.Bundle
import android.util.Log
import androidx.activity.ComponentActivity
import androidx.activity.compose.setContent
import androidx.activity.enableEdgeToEdge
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
import androidx.compose.foundation.layout.systemBarsPadding
import androidx.compose.foundation.layout.widthIn
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.Button
import androidx.compose.material3.FilledTonalButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.unit.dp
import androidx.lifecycle.lifecycleScope
import io.github.ronganam.dana.CallDebriefActivity
import io.github.ronganam.dana.MainActivity
import io.github.ronganam.dana.StayLit
import io.github.ronganam.dana.R
import io.github.ronganam.dana.SuggestionsReceiver
import io.github.ronganam.dana.ui.theme.DanaTheme
import io.github.ronganam.dana.ui.theme.ThemeSettings
import kotlinx.coroutines.Job
import kotlinx.coroutines.channels.BufferOverflow
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.MutableSharedFlow
import kotlinx.coroutines.flow.SharedFlow
import kotlinx.coroutines.launch

/** An idea that can't wait and is on no watch (`full`; server docs/looks.md, "How loud"): over whatever is on the screen. */
object IdeaAlert {
    private const val TAG = "IdeaAlert"
    private const val EXTRA_SAY = "say"
    /** Nobody answered by then: the screen goes, the notification stays. */
    const val SHOWN_MS = 120_000L

    private val _gone = MutableSharedFlow<Unit>(extraBufferCapacity = 1, onBufferOverflow = BufferOverflow.DROP_OLDEST)
    /** It was answered elsewhere, or is over. */
    val gone: SharedFlow<Unit> = _gone

    fun over() { _gone.tryEmit(Unit) }

    /** With its notification: that one makes the sound, and opens the screen where Dana may not do it herself. */
    fun show(context: Context, push: IdeasPush, idea: IdeasPush.One, say: String?) {
        val screen = intent(context, idea, say)
        val mayOpen = SuggestionsReceiver.canPopUp(context)
        IdeasShade.show(context, push, say, screen = if (mayOpen) null else PendingIntent.getActivity(
            context, TAG.hashCode(), screen, PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE))
        if (mayOpen) try {
            context.startActivity(screen)
        } catch (e: Exception) {
            Log.w(TAG, "Couldn't open the screen; the notification has it", e)
        }
    }

    fun intent(context: Context, idea: IdeasPush.One, say: String?): Intent = Intent(context, IdeaAlertActivity::class.java)
        .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_CLEAR_TOP or Intent.FLAG_ACTIVITY_NO_USER_ACTION)
        .putExtra("id", idea.id).putExtra("title", idea.title).putExtra("why", idea.why).putExtra(EXTRA_SAY, say).apply {
            idea.step?.let { putExtra("n", it.n).putExtra("button", it.button).putExtra("does", it.title).putExtra("body", it.body).putExtra("sends", it.sends) }
        }

    fun ideaOf(i: Intent): IdeasPush.One? {
        fun text(key: String) = i.getStringExtra(key).orEmpty()
        val id = text("id").ifBlank { return null }
        val step = text("button").takeIf { it.isNotBlank() }?.let { IdeasPush.Step(i.getIntExtra("n", 0), it, text("does"), text("body"), i.getBooleanExtra("sends", true)) }
        return IdeasPush.One(id, text("title"), text("why"), step)
    }

    fun sayOf(i: Intent): String? = i.getStringExtra(EXTRA_SAY)
}

/** The screen of an [IdeaAlert]: what and why, every word its button does, later, no, and a chat about it. */
class IdeaAlertActivity : ComponentActivity() {
    private val lit = StayLit(this)
    private var over: Job? = null

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        enableEdgeToEdge()
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O_MR1) {
            setShowWhenLocked(true)
            setTurnScreenOn(true)
        }
        show(intent)
    }

    override fun onNewIntent(intent: Intent) {
        super.onNewIntent(intent)
        setIntent(intent)
        show(intent)
    }

    private fun show(intent: Intent) {
        val idea = IdeaAlert.ideaOf(intent) ?: run { finish(); return }
        val say = IdeaAlert.sayOf(intent)
        lit.start()
        over?.cancel()
        over = lifecycleScope.launch {
            launch { IdeaAlert.gone.collect { finish() } }
            delay(IdeaAlert.SHOWN_MS)
            finish()
        }
        ThemeSettings.load(applicationContext)
        setContent {
            DanaTheme {
                IdeaAlertScreen(
                    idea,
                    onDo = { step -> if (step.sends) unlocked { answer(idea, say, IdeaWorker.DO, step.n) } else answer(idea, say, IdeaWorker.DO, step.n) },
                    onOpen = { unlocked { leave(idea, say); startActivity(LiveActivities.openIntent(this, "/ideas/${idea.id}")) } },
                    onLater = { answer(idea, say, IdeaWorker.LATER) },
                    onNo = { answer(idea, say, IdeaWorker.NO) },
                    onTalk = {
                        unlocked {
                            leave(idea, say)
                            startActivity(Intent(this, MainActivity::class.java).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_CLEAR_TOP)
                                .putExtra(CallDebriefActivity.EXTRA_CONTEXT_KIND, "idea").putExtra(CallDebriefActivity.EXTRA_CONTEXT_ID, idea.id)
                                .putExtra(CallDebriefActivity.EXTRA_CONTEXT_TITLE, idea.title))
                        }
                    }
                )
            }
        }
    }

    private fun answer(idea: IdeasPush.One, say: String?, action: String, step: Int = 0) {
        leave(idea, say)
        IdeaWorker.start(applicationContext, idea.id, action, step, idea.title)
    }

    /** It was looked at: its notification goes, unless that tells of others too. */
    private fun leave(idea: IdeasPush.One, say: String?) {
        IdeasShade.looked(applicationContext, listOf(idea.id))
        say?.let { SayAnswers.opened(applicationContext, it) }
        finish()
    }

    private fun unlocked(then: () -> Unit) {
        val lock = getSystemService(KeyguardManager::class.java)
        if (!lock.isKeyguardLocked) then()
        else lock.requestDismissKeyguard(this, object : KeyguardManager.KeyguardDismissCallback() {
            override fun onDismissSucceeded() = then()
        })
    }
}

@Composable
internal fun IdeaAlertScreen(
    idea: IdeasPush.One, onDo: (IdeasPush.Step) -> Unit, onOpen: () -> Unit, onLater: () -> Unit, onNo: () -> Unit, onTalk: () -> Unit
) {
    val colors = MaterialTheme.colorScheme
    val type = MaterialTheme.typography
    Surface(color = colors.background, modifier = Modifier.fillMaxSize()) {
        Box(Modifier.fillMaxSize().systemBarsPadding().padding(24.dp), contentAlignment = Alignment.TopCenter) {
            Column(Modifier.widthIn(max = 560.dp).fillMaxSize(), horizontalAlignment = Alignment.CenterHorizontally) {
                Column(
                    Modifier.weight(1f).fillMaxWidth().verticalScroll(rememberScrollState()).padding(vertical = 24.dp),
                    horizontalAlignment = Alignment.CenterHorizontally, verticalArrangement = Arrangement.Center
                ) {
                    Text(stringResource(R.string.dana_suggests), style = type.titleMedium, color = colors.primary)
                    Spacer(Modifier.height(12.dp))
                    Text(idea.title, style = type.headlineLarge.copy(fontWeight = FontWeight.Bold), color = colors.onBackground, textAlign = TextAlign.Center)
                    if (idea.why.isNotBlank()) {
                        Spacer(Modifier.height(16.dp))
                        Text(idea.why, style = type.titleLarge.copy(fontWeight = FontWeight.Normal), color = colors.onSurfaceVariant, textAlign = TextAlign.Center)
                    }
                    idea.step?.let { s ->
                        Spacer(Modifier.height(24.dp))
                        Surface(color = colors.surfaceContainerHigh, shape = MaterialTheme.shapes.extraLarge, modifier = Modifier.fillMaxWidth()) {
                            Column(Modifier.padding(20.dp)) {
                                Text(s.title, style = type.titleMedium, color = colors.onSurface, modifier = Modifier.fillMaxWidth())
                                if (s.body.isNotBlank()) Text(s.body, style = type.bodyLarge, color = colors.onSurfaceVariant, modifier = Modifier.fillMaxWidth().padding(top = 6.dp))
                            }
                        }
                    }
                }
                val step = idea.step
                Button(onClick = { if (step != null) onDo(step) else onOpen() }, modifier = Modifier.fillMaxWidth().heightIn(min = 72.dp)) {
                    Text(step?.button ?: stringResource(R.string.idea_open), style = type.headlineSmall)
                }
                Row(Modifier.fillMaxWidth().padding(top = 12.dp), horizontalArrangement = Arrangement.spacedBy(12.dp)) {
                    FilledTonalButton(onClick = onLater, modifier = Modifier.weight(1f).heightIn(min = 56.dp)) { Text(stringResource(R.string.idea_later), style = type.titleMedium) }
                    FilledTonalButton(onClick = onNo, modifier = Modifier.weight(1f).heightIn(min = 56.dp)) { Text(stringResource(R.string.idea_no), style = type.titleMedium) }
                }
                TextButton(onClick = onTalk, modifier = Modifier.padding(top = 8.dp).heightIn(min = 48.dp)) { Text(stringResource(R.string.idea_talk), style = type.titleMedium) }
            }
        }
    }
}
