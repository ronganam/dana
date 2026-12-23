package io.github.ronganam.dana

import io.github.ronganam.dana.data.network.SuggestionEdits
import io.github.ronganam.dana.data.network.ServerConfig
import android.app.Application
import android.content.Context
import android.content.Intent
import android.os.Bundle
import androidx.activity.ComponentActivity
import androidx.activity.compose.setContent
import androidx.activity.viewModels
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.outlined.Chat
import androidx.compose.material.icons.filled.Close
import androidx.compose.material.icons.outlined.Edit
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.text.font.FontStyle
import androidx.compose.ui.text.style.TextDirection
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.lifecycle.AndroidViewModel
import androidx.lifecycle.viewModelScope
import io.github.ronganam.dana.data.models.CallDetail
import io.github.ronganam.dana.data.models.CallLabel
import io.github.ronganam.dana.data.models.CallSuggestion
import io.github.ronganam.dana.ui.components.*
import io.github.ronganam.dana.ui.screens.calls.RtlSupportingText
import io.github.ronganam.dana.ui.screens.calls.CallSection
import io.github.ronganam.dana.ui.screens.calls.CallSuggestionRow
import io.github.ronganam.dana.ui.screens.calls.JoinedRows
import io.github.ronganam.dana.ui.screens.calls.LineRow
import io.github.ronganam.dana.ui.screens.calls.joined
import androidx.compose.foundation.lazy.itemsIndexed
import androidx.compose.material.icons.outlined.Lock
import io.github.ronganam.dana.ui.screens.calls.formatDuration
import io.github.ronganam.dana.ui.screens.calls.fullDateLabel
import io.github.ronganam.dana.ui.screens.calls.parseMarkdownToAnnotatedString
import io.github.ronganam.dana.ui.theme.Danger
import io.github.ronganam.dana.ui.theme.DanaTheme
import io.github.ronganam.dana.ui.theme.ThemeSettings
import io.github.ronganam.dana.ui.theme.edgeToEdge
import io.github.ronganam.dana.ui.viewmodels.Texts
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.launch

/**
 * The call Debrief: opened from the "call analysed" notification or any call.
 * Summary, labels, key facts, and the call's suggestions as cards you act on
 * in one tap — Create, Edit, Ask the assistant (opens a chat with the
 * suggestion attached) or Dismiss.
 */
class CallDebriefActivity : ComponentActivity() {

    private val vm: DebriefViewModel by viewModels()

    override fun onCreate(savedInstanceState: Bundle?) {
        edgeToEdge()
        super.onCreate(savedInstanceState)
        ThemeSettings.load(applicationContext)
        vm.load(intent.getStringExtra(EXTRA_CALL_ID).orEmpty())
        setContent {
            DanaTheme {
                io.github.ronganam.dana.ui.screens.calls.DebriefScreen(
                    vm = vm,
                    onClose = { finish() },
                    onAsk = { kind, id -> openInApp(EXTRA_CONTEXT_KIND to kind, EXTRA_CONTEXT_ID to id, EXTRA_CONTEXT_TITLE to askTitle(kind, id)) },
                    onOpenCall = { openInApp(EXTRA_OPEN_CALL_ID to it) }
                )
            }
        }
    }

    override fun onNewIntent(intent: Intent) {
        super.onNewIntent(intent)
        intent.getStringExtra(EXTRA_CALL_ID)?.let { vm.load(it) }
    }

    /** The name the thread's "On screen ·" line shows (the main app may not have the call loaded yet). */
    private fun askTitle(kind: String, id: String): String {
        val d = vm.detail.value ?: return ""
        return when (kind) {
            "call" -> d.call.title ?: d.call.caller
            "suggestion" -> d.suggestions.firstOrNull { it.id == id }?.title
            else -> null
        }.orEmpty()
    }

    /** Hand over to the main app (the shared thread with something on screen, or the call). */
    private fun openInApp(vararg extras: Pair<String, String>) {
        val i = Intent(this, MainActivity::class.java).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_SINGLE_TOP)
        extras.forEach { (k, v) -> i.putExtra(k, v) }
        startActivity(i)
        finish()
    }

    companion object {
        const val EXTRA_CALL_ID = "call_id"
        /** MainActivity extras: open a chat with [EXTRA_CONTEXT_KIND]/[EXTRA_CONTEXT_ID] attached, or a call. */
        const val EXTRA_CONTEXT_KIND = "open_context_kind"
        const val EXTRA_CONTEXT_ID = "open_context_id"
        /** Optional: what [EXTRA_CONTEXT_ID] is called, for the "On screen ·" line. */
        const val EXTRA_CONTEXT_TITLE = "open_context_title"
        const val EXTRA_OPEN_CALL_ID = "open_call_id"

        fun open(context: Context, callId: String) {
            context.startActivity(
                Intent(context, CallDebriefActivity::class.java)
                    .putExtra(EXTRA_CALL_ID, callId)
                    .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
            )
        }
    }
}

class DebriefViewModel(app: Application) : AndroidViewModel(app) {
    private val api get() = ServerConfig.load(getApplication()).api()

    private val _detail = MutableStateFlow<CallDetail?>(null)
    val detail = _detail.asStateFlow()
    private val _error = MutableStateFlow<String?>(null)
    val error = _error.asStateFlow()
    private val _busy = MutableStateFlow<Set<String>>(emptySet())
    val busy = _busy.asStateFlow()
    private val _labels = MutableStateFlow<List<CallLabel>>(emptyList())
    val labelCatalog = _labels.asStateFlow()
    private val _groups = MutableStateFlow<List<String>>(emptyList())
    val groups = _groups.asStateFlow()
    private val _toast = MutableStateFlow<String?>(null)
    val toast = _toast.asStateFlow()

    private var callId = ""

    fun load(id: String) {
        if (id.isBlank()) return
        callId = id
        viewModelScope.launch {
            refresh()
            // Still analysing: keep checking until it's done.
            var tries = 0
            while (_detail.value?.call?.status == "processing" && tries++ < 60) {
                delay(4000)
                refresh()
            }
        }
        viewModelScope.launch {
            runCatching { _labels.value = api.calls.labels() }
            runCatching { _groups.value = api.tasks.groups().map { it.name } }
        }
    }

    suspend fun refresh() {
        try {
            _detail.value = api.calls.detail(callId)
            _error.value = null
        } catch (e: CancellationException) {
            throw e
        } catch (e: Exception) {
            if (_detail.value == null) _error.value = Texts.of(getApplication()).reason(e)
        }
    }

    fun consumeToast() { _toast.value = null }

    private fun withBusy(id: String, block: suspend () -> Unit) {
        if (id in _busy.value) return
        _busy.value = _busy.value + id
        viewModelScope.launch {
            try {
                block()
                refresh()
            } catch (e: CancellationException) {
                throw e
            } catch (e: Exception) {
                _toast.value = Texts.of(getApplication()).reason(e)
            } finally {
                _busy.value = _busy.value - id
            }
        }
    }

    fun accept(s: CallSuggestion, overrides: SuggestionEdits = SuggestionEdits.None) = withBusy(s.id) {
        val r = api.calls.accept(s.id, overrides)
        _toast.value = when (r.kind) {
            "event" -> "Added to your calendar"
            "task" -> "Reminder created"
            else -> "Done"
        }
    }

    fun dismiss(s: CallSuggestion) = withBusy(s.id) { api.calls.dismiss(s.id) }

    fun setLabels(ids: List<String>) = withBusy("labels") { api.calls.setLabels(callId, ids) }
}

/** Pick up to three labels from the catalog. */
@OptIn(ExperimentalLayoutApi::class)
@Composable
fun LabelEditorDialog(
    catalog: List<CallLabel>,
    selected: List<String>,
    onDismiss: () -> Unit,
    onSave: (List<String>) -> Unit
) {
    var picked by remember(selected) { mutableStateOf(selected) }
    AlertDialog(
        onDismissRequest = onDismiss,
        title = { Text("Labels") },
        text = {
            Column {
                Text("Up to three.", style = MaterialTheme.typography.bodyMedium, color = MaterialTheme.colorScheme.onSurfaceVariant)
                Spacer(Modifier.height(12.dp))
                if (catalog.isEmpty()) Text("Loading…", style = MaterialTheme.typography.bodyMedium, color = MaterialTheme.colorScheme.onSurfaceVariant)
                FlowRow(horizontalArrangement = Arrangement.spacedBy(6.dp), verticalArrangement = Arrangement.spacedBy(6.dp)) {
                    catalog.forEach { l ->
                        val on = l.id in picked
                        FilterChip(selected = on, onClick = {
                            picked = if (on) picked - l.id else if (picked.size < 3) picked + l.id else picked
                        }, label = { Text(l.name) })
                    }
                }
            }
        },
        confirmButton = { TextButton(onClick = { onSave(picked) }) { Text("Save") } },
        dismissButton = { TextButton(onClick = onDismiss) { Text("Cancel") } }
    )
}
