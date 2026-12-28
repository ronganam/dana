package io.github.ronganam.dana.debug

import android.os.Bundle
import androidx.activity.ComponentActivity
import androidx.activity.compose.setContent
import androidx.activity.enableEdgeToEdge
import io.github.ronganam.dana.data.network.ApiJson
import io.github.ronganam.dana.data.network.PeopleApi
import io.github.ronganam.dana.ui.screens.briefing.MorningHandlers
import io.github.ronganam.dana.ui.screens.briefing.MorningPage
import io.github.ronganam.dana.ui.theme.DanaTheme
import kotlinx.serialization.json.jsonObject
import java.time.LocalDateTime

/**
 * Debug builds only: the morning briefing drawn from the server's fixture (`moments_web.json`), without a server.
 * Extras: `screen` `briefing` (default) | `live` | `quiet` | `none`; `theme` `light`.
 *
 * `adb shell am start -n io.github.ronganam.dana/.debug.MomentsPreviewActivity --es screen quiet`
 */
class MomentsPreviewActivity : ComponentActivity() {
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        val fixture = ApiJson.parseToJsonElement(assets.open("moments_web.json").bufferedReader().use { it.readText() }).jsonObject
        val name = when (intent.getStringExtra("screen")) { "none" -> null; "quiet" -> "briefing_quiet"; "live" -> "briefing_live"; else -> "briefing" }
        val light = intent.getStringExtra("theme") == "light"
        val briefing = name?.let { PeopleApi.briefingDayOf("""{"briefing":${fixture[it]}}""") }
        enableEdgeToEdge()
        setContent {
            DanaTheme(darkTheme = !light) {
                MorningPage(
                    briefing, loaded = true, failed = false, making = false, handlers = MorningHandlers({}, {}),
                    onClose = { finish() }, onRetry = {}, onMake = {}, at = LocalDateTime.of(2026, 12, 9, 8, 20)
                )
            }
        }
    }
}
