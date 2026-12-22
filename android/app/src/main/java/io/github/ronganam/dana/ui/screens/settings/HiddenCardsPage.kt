package io.github.ronganam.dana.ui.screens.settings

import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import io.github.ronganam.dana.data.models.FewerKind
import io.github.ronganam.dana.data.models.HiddenCard
import io.github.ronganam.dana.data.models.NowHidden
import io.github.ronganam.dana.ui.screens.now.NowModel
import io.github.ronganam.dana.ui.screens.now.NowRowLayout
import io.github.ronganam.dana.ui.screens.now.TextAction
import io.github.ronganam.dana.ui.shell.rememberNow
import io.github.ronganam.dana.ui.theme.circuitColors
import io.github.ronganam.dana.ui.viewmodels.MainViewModel
import io.github.ronganam.dana.ui.viewmodels.SettingsPage
import java.time.LocalDateTime

/** Settings → Hidden cards: `GET /api/now/hidden`, read when the page opens. */
@Composable
internal fun HiddenCardsPage(viewModel: MainViewModel, onBack: () -> Unit) {
    val nc = viewModel.nowController
    val hidden by nc.hiddenCards.collectAsState()
    val now by rememberNow()
    LaunchedEffect(Unit) { nc.loadHidden() }
    HiddenCards(hidden, now, onBack, { nc.restoreHidden(it) }) { nc.fewer(it.kind, false) }
}

/**
 * What the owner took off the Day (snoozed, dismissed, ignored), newest
 * first, each with Bring back, then the kinds seen fewer of ("Fewer like
 * this"), each with Show all. Nothing hidden is gone for good.
 */
@Composable
internal fun HiddenCards(hidden: NowHidden?, now: LocalDateTime, onBack: () -> Unit, restore: (HiddenCard) -> Unit, showAll: (FewerKind) -> Unit) {
    val c = circuitColors
    SettingsPageFrame(SettingsPage.HIDDEN_CARDS.title, onBack) {
        when {
            hidden == null -> HelpText("Looking…")
            hidden.items.isEmpty() && hidden.fewer.isEmpty() -> HelpText("Nothing is hidden. What you dismiss or snooze on your day waits here.")
        }
        val cards = hidden?.items.orEmpty()
        if (cards.isNotEmpty()) SettingsGroup {
            cards.forEach { h ->
                item(key = "h_" + h.id) {
                    NowRowLayout(
                        title = h.title,
                        supporting = NowModel.hiddenLine(h, now).ifBlank { null },
                        trailing = { TextAction("Bring back", c.accent) { restore(h) } }
                    )
                }
            }
        }
        val fewer = hidden?.fewer.orEmpty()
        if (fewer.isNotEmpty()) SettingsGroup("Fewer of these") {
            fewer.forEach { f ->
                item(key = "f_" + f.kind) {
                    NowRowLayout(
                        title = f.label,
                        supporting = NowModel.fewerLine(f, now),
                        trailing = { TextAction("Show all", c.accent) { showAll(f) } }
                    )
                }
            }
        }
    }
}
