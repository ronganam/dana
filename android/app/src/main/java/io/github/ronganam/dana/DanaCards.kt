package io.github.ronganam.dana

import io.github.ronganam.dana.data.network.ServerConfig
import android.app.PendingIntent
import android.content.Context
import android.content.Intent
import androidx.core.app.NotificationCompat
import io.github.ronganam.dana.data.models.Briefing
import io.github.ronganam.dana.data.models.PersonCard
import io.github.ronganam.dana.data.wear.WearCards
import io.github.ronganam.dana.data.network.PeopleApi
import androidx.core.content.edit
import io.github.ronganam.dana.push.NeedRef
import io.github.ronganam.dana.push.Shade

/** Opens the person's page (People screen) from a card, widget or notification. */
const val EXTRA_OPEN_PERSON_ID = "io.github.ronganam.dana.OPEN_PERSON_ID"
/** Opens the weekly review screen. */
const val EXTRA_OPEN_REVIEW = "io.github.ronganam.dana.OPEN_REVIEW"
/** Opens a screen by route ("chat", "tasks", "inbox", "calls", "people"); used by widgets. */
const val EXTRA_OPEN_SCREEN = "io.github.ronganam.dana.OPEN_SCREEN"
/** Opens a conversation by session id in the thread pane (a watch's agent run, from its live activity). */
const val EXTRA_OPEN_SESSION = "io.github.ronganam.dana.OPEN_SESSION"

/**
 * Server pushes for the newer cards (server docs/people.md):
 * - `briefing`      → the morning briefing as an expandable notification (a tap opens the Morning page), on the watch, in the widgets
 * - `context_card`  → a person's card before a meeting with them
 * - `weekly_review` → "Weekly review is ready" opening the review screen
 */
object DanaCards {
    const val KEY_BRIEFING = "briefing_cache"

    private fun openApp(context: Context, code: Int, extras: Intent.() -> Unit): PendingIntent =
        PendingIntent.getActivity(
            context, code,
            Intent(context, MainActivity::class.java).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_CLEAR_TOP).apply(extras),
            PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE
        )

    // --- Briefing ---

    fun cachedBriefing(context: Context): Briefing? {
        val raw = ServerConfig.prefs(context).getString(KEY_BRIEFING, null) ?: return null
        return PeopleApi.briefing(raw)
    }

    fun storeBriefing(context: Context, b: Briefing) {
        storeBriefingQuietly(context, b)
        DanaWidgets.refresh(context)
    }

    /** Store without asking the widgets to refresh (used by the widget refresh itself). */
    fun storeBriefingQuietly(context: Context, b: Briefing) {
        ServerConfig.prefs(context).edit { putString(KEY_BRIEFING, PeopleApi.briefingText(b)) }
    }

    /** The `briefing` push: kept for the app and the widgets, on the watch, and in the shade when it is one that [show]s itself ([need]: with a sound). */
    fun showBriefing(context: Context, b: Briefing, show: Boolean, need: NeedRef?) {
        if (b.headline.isBlank()) return
        storeBriefing(context, b)
        WearCards.send(context, "briefing", b.headline, b.nextEvent.orEmpty(), b.points)
        if (!show) return
        val style = NotificationCompat.InboxStyle().setBigContentTitle(b.headline)
        b.points.forEach { style.addLine(it) }
        Shade.post(context, "briefing", 1, Shade.mark(Shade.builder(context), need, alert = need != null)
            .setContentTitle(b.headline)
            .setContentText(b.points.firstOrNull().orEmpty())
            .setStyle(style)
            .setCategory(NotificationCompat.CATEGORY_REMINDER)
            .setAutoCancel(true)
            .setContentIntent(openApp(context, 7101) { putExtra(EXTRA_OPEN_SCREEN, "briefing") }).build(), need)
    }

    // --- Person card before a meeting ---

    /** The `context_card` push: [c] before a meeting called [event], [mins] from now. */
    fun showMeetingCard(context: Context, c: PersonCard, event: String, mins: Int, show: Boolean, need: NeedRef?) {
        WearCards.send(context, "meeting", c.name, "$event · ${c.headline}", c.summaryLines(), c.personId)
        if (!show) return
        val title = "${c.name} · $event"
        val lines = listOf(c.headline) + c.summaryLines()
        val style = NotificationCompat.InboxStyle().setBigContentTitle(title)
        lines.take(6).forEach { style.addLine(it) }
        Shade.post(context, "meeting:${c.personId}", 2, Shade.mark(Shade.builder(context), need, alert = need != null)
            .setContentTitle(title)
            .setContentText(if (mins > 0) "In $mins min · ${c.headline}" else c.headline)
            .setStyle(style)
            .setAutoCancel(true)
            .setTimeoutAfter(45 * 60 * 1000L)
            .setContentIntent(openApp(context, c.personId.hashCode()) { putExtra(EXTRA_OPEN_PERSON_ID, c.personId) }).build(), need)
    }

    // --- Weekly review ---

    /** The `weekly_review` push: [items] things to decide, [summaryLines] the review's summary. */
    fun showReviewReady(context: Context, headline: String, items: Int, summaryLines: List<String>, need: NeedRef?) {
        val summary = summaryLines.joinToString(" · ")
        Shade.post(context, "weekly_review", 3, Shade.mark(Shade.builder(context), need, alert = need != null)
            .setContentTitle("Weekly review: $headline")
            .setContentText(if (items > 0) "$items things to decide. Tap to review." else "Nothing to decide this week.")
            .setStyle(NotificationCompat.BigTextStyle().bigText(listOf(summary, if (items > 0) "$items things to decide. Tap to review." else "").filter { it.isNotBlank() }.joinToString("\n")))
            .setAutoCancel(true)
            .setContentIntent(openApp(context, 7103) { putExtra(EXTRA_OPEN_REVIEW, true) }).build(), need)
    }
}
