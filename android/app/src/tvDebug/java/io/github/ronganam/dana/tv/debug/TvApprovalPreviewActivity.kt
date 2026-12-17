package io.github.ronganam.dana.tv.debug

import android.os.Bundle
import androidx.activity.ComponentActivity
import androidx.activity.compose.setContent
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.widthIn
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.getValue
import androidx.compose.runtime.key
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.unit.dp
import io.github.ronganam.dana.data.chat.approvalView
import io.github.ronganam.dana.data.models.ApprovalWords
import io.github.ronganam.dana.tv.ApprovalRow
import io.github.ronganam.dana.tv.TvSafe
import io.github.ronganam.dana.tv.TvType
import io.github.ronganam.dana.ui.theme.DanaTheme

/**
 * Debug TV builds only: the assistant overlay's approval row ([ApprovalRow]) in its panel, to try
 * "Read all before answering" with the remote, no server needed. Extra `card`: `short` (yes at
 * once), `facts` (a fourth fact the closed card leaves out), `long` (the default: a body past its
 * lines). The last answer shows above the panel.
 *
 * `adb shell am start -n io.github.ronganam.dana.tv/io.github.ronganam.dana.tv.debug.TvApprovalPreviewActivity --es card long`
 */
class TvApprovalPreviewActivity : ComponentActivity() {
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        val words = when (intent.getStringExtra("card")) {
            "short" -> ApprovalWords(
                title = "Send a WhatsApp to Gal", question = "Send a WhatsApp to Gal?", body = "On my way, ten minutes",
                facts = listOf(listOf("To", "Gal")), yes = "Send", no = "Don't send",
            )
            "facts" -> ApprovalWords(
                title = "Update the contact Maya", question = "Update the contact Maya?",
                facts = listOf(listOf("Name", "Maya"), listOf("Email", "maya@example.org"), listOf("City", "Haifa"),
                    listOf("Phone", "Add +1 555 0100")), yes = "Update", no = "Keep it",
            )
            else -> ApprovalWords(
                title = "Send an email to Robin", question = "Send an email to Robin?",
                body = (1..14).joinToString("\n") { "Line $it of the message." } + "\nAnd please forward the keys to the new address.",
                facts = listOf(listOf("To", "robin@example.org")), yes = "Send", no = "Don't send",
            )
        }
        val view = approvalView("send_email", "{}", words, "")
        setContent {
            DanaTheme(darkTheme = true) {
                var last by remember { mutableStateOf("No answer yet") }
                Box(Modifier.fillMaxSize().background(MaterialTheme.colorScheme.background)) {
                    Column(
                        Modifier.align(Alignment.BottomCenter).padding(bottom = TvSafe.y).widthIn(max = 760.dp).fillMaxWidth(0.8f)
                            .background(MaterialTheme.colorScheme.surfaceContainer, RoundedCornerShape(28.dp))
                            .padding(horizontal = 28.dp, vertical = 20.dp),
                        verticalArrangement = Arrangement.spacedBy(10.dp)
                    ) {
                        Text(last, style = TvType.small, color = MaterialTheme.colorScheme.outline)
                        key(view) { ApprovalRow(view, onApprove = { last = "Approved (read)" }, onDeny = { last = "Denied" }) }
                    }
                }
            }
        }
    }
}
