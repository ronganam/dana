package io.github.ronganam.dana.widgets

import android.app.Activity
import android.appwidget.AppWidgetManager
import android.content.Context
import android.content.Intent
import android.os.Bundle
import androidx.activity.ComponentActivity
import androidx.activity.compose.setContent
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.interaction.MutableInteractionSource
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.KeyboardActions
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.material3.Button
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.text.input.ImeAction
import androidx.compose.ui.text.style.TextDirection
import androidx.compose.ui.unit.dp
import io.github.ronganam.dana.data.network.ApiException
import io.github.ronganam.dana.ui.theme.DanaTheme
import io.github.ronganam.dana.ui.theme.ThemeSettings
import io.github.ronganam.dana.ui.theme.edgeToEdge
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.launch

/**
 * What a kept-answer widget is asked ([KeptWidget]): shown when it is placed, and when it is tapped, to read the
 * question again or ask something else.
 */
class KeptSetupActivity : ComponentActivity() {
    override fun onCreate(savedInstanceState: Bundle?) {
        edgeToEdge()
        super.onCreate(savedInstanceState)
        val id = intent.getIntExtra(AppWidgetManager.EXTRA_APPWIDGET_ID, AppWidgetManager.INVALID_APPWIDGET_ID)
        if (id == AppWidgetManager.INVALID_APPWIDGET_ID) { finish(); return }
        val result = Intent().putExtra(AppWidgetManager.EXTRA_APPWIDGET_ID, id)
        // Left without a question the widget stays, and says how to ask one.
        setResult(Activity.RESULT_OK, result)
        ThemeSettings.load(applicationContext)
        WidgetStore.load(applicationContext)
        val before = WidgetStore.state.value.kept["$id"]?.ask.orEmpty()
        setContent {
            DanaTheme {
                // No Surface here to say it: words are the theme's ink, not black.
                androidx.compose.runtime.CompositionLocalProvider(androidx.compose.material3.LocalContentColor provides MaterialTheme.colorScheme.onBackground) {
                    Sheet(before, ask = { KeptStore.ask(applicationContext, id, it) }, onClose = ::finish)
                }
            }
        }
    }

    companion object {
        fun intent(context: Context, widget: Int): Intent = Intent(context, KeptSetupActivity::class.java)
            .setAction("io.github.ronganam.dana.KEPT.$widget").putExtra(AppWidgetManager.EXTRA_APPWIDGET_ID, widget)
            .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_CLEAR_TASK)
    }
}

private val IDEAS = listOf(
    "What did I spend on food each month this year?", "How much have I spent this month, by category?",
    "Which reminders are late?", "What is on my calendar this week?"
)

@Composable
private fun Sheet(before: String, ask: suspend (String) -> Unit, onClose: () -> Unit) {
    val scope = rememberCoroutineScope()
    var text by remember { mutableStateOf(before) }
    var busy by remember { mutableStateOf(false) }
    var failed by remember { mutableStateOf("") }
    fun go() {
        val words = text.trim()
        if (busy || words.isEmpty()) return
        busy = true; failed = ""
        scope.launch {
            try {
                ask(words); onClose()
            } catch (e: CancellationException) {
                throw e
            } catch (e: Exception) {
                busy = false
                failed = (e as? ApiException)?.takeIf { it.code != 404 }?.message ?: if (e is ApiException) "Your Dana server is too old for this. Update it first." else "Can't reach Dana. Try again in a moment."
            }
        }
    }
    Box(
        Modifier.fillMaxSize().background(Color.Black.copy(alpha = 0.32f))
            .clickable(interactionSource = remember { MutableInteractionSource() }, indication = null, onClick = onClose),
        contentAlignment = Alignment.BottomCenter
    ) {
        Column(
            Modifier.widthIn(max = 560.dp).fillMaxWidth().clip(RoundedCornerShape(topStart = 28.dp, topEnd = 28.dp)).background(MaterialTheme.colorScheme.background)
                .clickable(interactionSource = remember { MutableInteractionSource() }, indication = null) {}
                .imePadding().navigationBarsPadding().padding(horizontal = 20.dp, vertical = 20.dp),
            verticalArrangement = Arrangement.spacedBy(12.dp)
        ) {
            Text("What should this widget keep an eye on?", style = MaterialTheme.typography.titleLarge)
            OutlinedTextField(
                text, { text = it.take(300) }, Modifier.fillMaxWidth(), enabled = !busy, maxLines = 3,
                placeholder = { Text("Ask it the way you would ask Dana") }, textStyle = MaterialTheme.typography.bodyLarge.copy(textDirection = TextDirection.Content),
                keyboardOptions = KeyboardOptions(imeAction = ImeAction.Done), keyboardActions = KeyboardActions(onDone = { go() })
            )
            if (failed.isNotEmpty()) Text(failed, style = MaterialTheme.typography.bodyMedium, color = MaterialTheme.colorScheme.error)
            Column(Modifier.clip(RoundedCornerShape(16.dp)).background(MaterialTheme.colorScheme.surfaceContainerLow)) {
                IDEAS.forEach { idea ->
                    Text(idea, style = MaterialTheme.typography.bodyMedium, modifier = Modifier.fillMaxWidth().clickable(enabled = !busy) { text = idea }.heightIn(min = 48.dp).padding(horizontal = 16.dp, vertical = 14.dp))
                }
            }
            Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.End, verticalAlignment = Alignment.CenterVertically) {
                TextButton(onClick = onClose) { Text("Cancel") }
                Spacer(Modifier.width(8.dp))
                Button(onClick = ::go, enabled = !busy && text.isNotBlank()) { Text(if (busy) "Asking…" else "Keep the answer") }
            }
        }
    }
}
