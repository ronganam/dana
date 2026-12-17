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
import io.github.ronganam.dana.data.connector.HeldCall
import io.github.ronganam.dana.data.models.ApprovalWords
import io.github.ronganam.dana.ui.components.HeldCallCard
import io.github.ronganam.dana.ui.theme.DanaTheme

/**
 * Debug builds only: a connected app's held calls as Now draws them (`HeldCallCard`), to see the
 * approval card's "Read all before answering" without a server: a short card (yes at once), one
 * whose sixth fact the closed card leaves out, one whose body runs past its lines. The last
 * answer shows on top. Extras: `theme` `light`.
 *
 * `adb shell am start -n io.github.ronganam.dana/.debug.ApprovalPreviewActivity`
 */
class ApprovalPreviewActivity : ComponentActivity() {
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        val light = intent.getStringExtra("theme") == "light"
        val calls = listOf(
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
                        HeldCallCard(call, answer = null, onAnswer = { yes -> last = "${if (yes) "Approved" else "Denied"}: ${call.card.action}" })
                    }
                }
            }
        }
    }

    private fun held(id: String, card: ApprovalWords) =
        HeldCall(id = id, source = "Claude · just now", card = card, app = "Claude", answer = "/api/connector/held/$id", expiresAt = null)
}
