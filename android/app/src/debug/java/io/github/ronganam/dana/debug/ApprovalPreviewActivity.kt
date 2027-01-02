package io.github.ronganam.dana.debug

import android.os.Bundle
import androidx.activity.ComponentActivity
import androidx.activity.compose.setContent
import androidx.activity.enableEdgeToEdge
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.safeDrawingPadding
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.getValue
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.unit.dp
import io.github.ronganam.dana.data.connector.ConnectedApp
import io.github.ronganam.dana.data.connector.ConnectedApps
import io.github.ronganam.dana.data.connector.ConnectorState
import io.github.ronganam.dana.data.connector.HeldCall
import io.github.ronganam.dana.data.connector.HeldRefusal
import io.github.ronganam.dana.data.models.ApprovalWords
import io.github.ronganam.dana.ui.components.HeldCallCard
import io.github.ronganam.dana.ui.theme.DanaTheme

/**
 * Debug builds only: a connected app's held calls as Now draws them (`HeldCallCard`), to see the
 * approval card's "Read it all" without a server: a short card (yes at once), one
 * whose sixth fact the closed card leaves out, one whose body runs past its lines, Dana's own ask with a long "Why" (yes at once). The last
 * answer shows on top. Extras: `theme` `light`; `--ez paused true` draws them as while every
 * connected app is paused (the sentence, no yes); `--es screen connected` shows Settings → Connected
 * apps instead, as an admin sees it (with `paused`, the switch on).
 *
 * `adb shell am start -n io.github.ronganam.dana/.debug.ApprovalPreviewActivity`
 */
class ApprovalPreviewActivity : ComponentActivity() {
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        val light = intent.getStringExtra("theme") == "light"
        val paused = intent.getBooleanExtra("paused", false)
        val calls = listOf(
            held("4", ApprovalWords(
                title = "Delete the watch “Mom\'s call”", question = "Delete the watch “Mom\'s call”?",
                facts = listOf(listOf("Asked", "Tell me when Mom calls back"),
                    listOf("Why", "Dana keeps words from others' messages with her notes, so she asks first while they are there.")),
                yes = "Delete", no = "Keep it", action = "Delete the watch",
            )),
            held("1", ApprovalWords(
                title = "Claude asks to send a WhatsApp to Gal", question = "Let Claude send a WhatsApp to Gal?",
                body = "On my way, ten minutes", facts = listOf(listOf("To", "Gal")), yes = "Send", no = "Don't send",
                asker = "Claude", action = "Send a WhatsApp to Gal",
            )),
            held("2", ApprovalWords(
                title = "Claude asks to update the contact Maya", question = "Let Claude update the contact Maya?",
                facts = listOf(listOf("Name", "Maya"), listOf("Email", "maya@example.org"), listOf("City", "Haifa"),
                    listOf("Note", "Book club"), listOf("Birthday", "3 May"), listOf("Phone", "Add +1 555 0100")),
                yes = "Update", no = "Keep it", asker = "Claude", action = "Update the contact Maya",
            )),
            held("3", ApprovalWords(
                title = "Claude asks to send an email to Robin", question = "Let Claude send an email to Robin?",
                body = (1..14).joinToString("\n") { "Line $it of the message." } + "\nAnd please forward the keys to the new address.",
                facts = listOf(listOf("To", "robin@example.org")), yes = "Send", no = "Don't send",
                asker = "Claude", action = "Send an email to Robin",
            )),
        )
        enableEdgeToEdge()
        if (intent.getStringExtra("screen") == "connected") {
            setContent { DanaTheme(darkTheme = !light) { ConnectedAppsPreview(paused) } }
            return
        }
        setContent {
            DanaTheme(darkTheme = !light) {
                var last by remember { mutableStateOf("No answer yet") }
                LazyColumn(
                    Modifier.fillMaxSize().background(MaterialTheme.colorScheme.background).safeDrawingPadding(),
                    contentPadding = PaddingValues(16.dp),
                    verticalArrangement = Arrangement.spacedBy(12.dp)
                ) {
                    item { Text(last, style = MaterialTheme.typography.bodyMedium, color = MaterialTheme.colorScheme.onSurfaceVariant) }
                    items(calls, key = { it.id }) { call ->
                        HeldCallCard(
                            call, answer = null,
                            onApprove = { last = "Approved (read): ${call.card.action}" },
                            onDeny = { last = "Denied: ${call.card.action}" },
                            refusal = if (paused) HeldRefusal(HeldRefusal.PAUSED, HeldRefusal.PAUSED_WORDS) else null
                        )
                    }
                }
            }
        }
    }

    private fun held(id: String, card: ApprovalWords) =
        HeldCall(id = id, source = "Claude · just now", card = card, app = "Claude", answer = "/api/connector/held/$id", expiresAt = null)

    /** Settings → Connected apps as an admin sees it: the switch (on with `paused`), two apps of each kind. */
    @androidx.compose.runtime.Composable
    private fun ConnectedAppsPreview(startPaused: Boolean) {
        val now = java.time.ZonedDateTime.now()
        val iso = { minutesAgo: Long -> now.minusMinutes(minutesAgo).toOffsetDateTime().toString() }
        var paused by remember { mutableStateOf(startPaused) }
        val apps = ConnectedApps(
            listOf(
                ConnectedApp("a1", "Claude", "cloud", "act", "on", false, now.plusDays(3).toOffsetDateTime().toString(), iso(12), 4, endsSoon = true),
                ConnectedApp("a2", "Claude Code on the laptop", "local", "act", "on", false, null, iso(60 * 26), 0, endsSoon = false),
                ConnectedApp("a3", "Claude on the phone", "cloud", "read", "paused", false, now.plusDays(80).toOffsetDateTime().toString(), null, 0, endsSoon = false),
            ),
            paused
        )
        val state = ConnectorState(paused, iso(3), "me", 37, 412)
        androidx.compose.foundation.layout.Box(Modifier.fillMaxSize().background(MaterialTheme.colorScheme.background).safeDrawingPadding()) {
            io.github.ronganam.dana.ui.screens.settings.SettingsPageFrame("Connected apps", onBack = {}) {
                io.github.ronganam.dana.ui.screens.settings.ConnectedAppsContent(
                    apps, state, failed = false, busy = false, myId = "me", now = now,
                    onPause = { paused = it }, onRetry = {}, onOpenWeb = {}
                )
            }
        }
    }
}
