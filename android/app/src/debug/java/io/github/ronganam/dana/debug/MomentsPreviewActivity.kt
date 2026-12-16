package io.github.ronganam.dana.debug

import android.os.Bundle
import androidx.activity.ComponentActivity
import androidx.activity.compose.setContent
import androidx.activity.enableEdgeToEdge
import androidx.lifecycle.lifecycleScope
import io.github.ronganam.dana.data.models.ReviewResult
import io.github.ronganam.dana.data.money.MoneyFormat
import io.github.ronganam.dana.data.network.ApiJson
import io.github.ronganam.dana.data.network.PeopleApi
import io.github.ronganam.dana.data.network.SuggestionList
import io.github.ronganam.dana.ui.screens.briefing.MorningHandlers
import io.github.ronganam.dana.ui.screens.briefing.MorningPage
import io.github.ronganam.dana.ui.screens.review.ReviewPage
import io.github.ronganam.dana.ui.theme.DanaTheme
import io.github.ronganam.dana.ui.viewmodels.ControllerContext
import io.github.ronganam.dana.ui.viewmodels.ReviewController
import io.github.ronganam.dana.ui.viewmodels.Texts
import io.github.ronganam.dana.ui.viewmodels.UserMessages
import kotlinx.serialization.json.jsonObject
import java.time.LocalDate
import java.time.LocalDateTime

/**
 * Debug builds only: the morning briefing and the weekly review drawn from the
 * server's fixture (`moments_web.json`), without a server. Extras: `screen`
 * `briefing` (default) | `live` | `quiet` | `none` | `review` | `applied`; `theme` `light`.
 *
 * `adb shell am start -n io.github.ronganam.dana/.debug.MomentsPreviewActivity --es screen review`
 */
class MomentsPreviewActivity : ComponentActivity() {
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        val fixture = ApiJson.parseToJsonElement(assets.open("moments_web.json").bufferedReader().use { it.readText() }).jsonObject
        val screen = intent.getStringExtra("screen") ?: "briefing"
        val light = intent.getStringExtra("theme") == "light"
        val controller = ReviewController(ControllerContext(lifecycleScope, UserMessages(), Texts.of(this)) { error("the preview has no server") }) { LocalDate.of(2026, 12, 12) }
        MoneyFormat.use("ILS")
        if (screen == "review" || screen == "applied") {
            controller.setReview(PeopleApi.reviewOf("""{"review":${fixture[if (screen == "applied") "review_applied" else "review"]}}""")
                ?.let { r -> if (screen == "applied") r.copy(result = ApiJson.decodeFromJsonElement(ReviewResult.serializer(), fixture["apply_answer"]!!)) else r })
        }
        val briefing = when (screen) {
            "none" -> null
            "quiet" -> PeopleApi.briefingDayOf("""{"briefing":${fixture["briefing_quiet"]}}""")
            "live" -> PeopleApi.briefingDayOf("""{"briefing":${fixture["briefing_live"]}}""")
            else -> PeopleApi.briefingDayOf("""{"briefing":${fixture["briefing"]}}""")
        }
        val suggestions = if (screen == "briefing" || screen == "live") ApiJson.decodeFromJsonElement(SuggestionList.serializer(), fixture["suggestions"]!!).items else emptyList()
        enableEdgeToEdge()
        setContent {
            DanaTheme(darkTheme = !light) {
                if (screen == "review" || screen == "applied") ReviewPage(controller, onClose = { finish() }, today = LocalDate.of(2026, 12, 12))
                else MorningPage(
                    briefing, suggestions, evening = false, loaded = true, failed = false, making = false,
                    handlers = MorningHandlers({}, {}, {}, {}),
                    onEdition = {}, onClose = { finish() }, onRetry = {}, onMake = {}, at = LocalDateTime.of(2026, 12, 9, 8, 20)
                )
            }
        }
    }
}
