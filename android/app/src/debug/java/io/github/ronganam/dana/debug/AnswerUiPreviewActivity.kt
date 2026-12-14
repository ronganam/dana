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
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.unit.dp
import io.github.ronganam.dana.data.answerui.AnswerSurface
import io.github.ronganam.dana.data.models.ChatMessage
import io.github.ronganam.dana.data.network.ApiJson
import io.github.ronganam.dana.data.network.ChatApi
import io.github.ronganam.dana.ui.components.answerui.AnswerUiActions
import io.github.ronganam.dana.ui.components.answerui.AnswerUiStyle
import io.github.ronganam.dana.ui.screens.chat.ConversationMessage
import io.github.ronganam.dana.ui.theme.DanaTheme
import io.github.ronganam.dana.ui.theme.circuitColors
import kotlinx.serialization.json.jsonObject

/**
 * Debug builds only: the server's answer-UI fixture (`answer_ui_web.json`,
 * copied into the debug assets at build time) drawn as the thread draws it,
 * without a server, to look at the components. Extras: `theme` `light`
 * (dark by default), `sheet` true (on the assistant sheet's surface), `busy`
 * true (ask buttons wait as while Dana answers).
 *
 * `adb shell am start -n io.github.ronganam.dana/.debug.AnswerUiPreviewActivity --es theme light`
 */
class AnswerUiPreviewActivity : ComponentActivity() {
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        val fixture = ApiJson.parseToJsonElement(assets.open("answer_ui_web.json").bufferedReader().use { it.readText() }).jsonObject
        val final = ChatApi.parseEvent(fixture["final_event"].toString())
        val tainted = AnswerSurface.from(fixture["tainted_ui"])
        val light = intent.getStringExtra("theme") == "light"
        val sheet = intent.getBooleanExtra("sheet", false)
        val busy = intent.getBooleanExtra("busy", false)
        enableEdgeToEdge()
        setContent {
            DanaTheme(darkTheme = !light) {
                val cs = MaterialTheme.colorScheme
                var did by remember { mutableStateOf("") }
                val actions = remember { AnswerUiActions(onAsk = { _, b -> did = "Asked: ${b.label}" }, onOpen = { did = "Opened $it" }, askEnabled = !busy) }
                val style = AnswerUiStyle.phone(group = if (sheet) cs.surfaceContainerHigh else cs.surfaceContainerLow)
                val messages = listOf(
                    ChatMessage(sender = "You", message = "How much did I spend on groceries lately?", isUser = true),
                    ChatMessage(sender = "Assistant", message = final?.content.orEmpty(), isUser = false, ui = final?.ui),
                    ChatMessage(sender = "Assistant", message = "Noam asked whether dinner can move to eight.", isUser = false, ui = tainted)
                )
                LazyColumn(
                    Modifier.fillMaxSize().background(if (sheet) cs.surfaceContainerLow else cs.background).safeDrawingPadding(),
                    contentPadding = PaddingValues(start = 20.dp, end = 16.dp, top = 16.dp, bottom = 32.dp),
                    verticalArrangement = Arrangement.spacedBy(12.dp)
                ) {
                    messages.forEach { m ->
                        item(m.id) { ConversationMessage(m, serverUrl = "", apiToken = "", onSpeak = {}, answer = actions, answerStyle = style) }
                    }
                    if (did.isNotEmpty()) item("did") { Text(did, color = circuitColors.mute) }
                }
            }
        }
    }
}
