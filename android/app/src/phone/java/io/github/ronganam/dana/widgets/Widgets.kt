package io.github.ronganam.dana.widgets

import io.github.ronganam.dana.ui.theme.AccentDark
import io.github.ronganam.dana.ui.theme.AccentLight
import io.github.ronganam.dana.ui.theme.DanaHues
import io.github.ronganam.dana.ui.theme.DarkInk
import io.github.ronganam.dana.ui.theme.DarkInkSoft
import io.github.ronganam.dana.ui.theme.DarkMute
import io.github.ronganam.dana.ui.theme.DarkSurface
import io.github.ronganam.dana.ui.theme.DarkSurfaceHigh
import io.github.ronganam.dana.ui.theme.Hue
import io.github.ronganam.dana.ui.theme.LightInk
import io.github.ronganam.dana.ui.theme.LightInkSoft
import io.github.ronganam.dana.ui.theme.LightMute
import io.github.ronganam.dana.ui.theme.LightSurface
import io.github.ronganam.dana.ui.theme.LightSurfaceHigh
import io.github.ronganam.dana.ui.theme.OnAccentDark
import io.github.ronganam.dana.ui.theme.OnAccentLight
import io.github.ronganam.dana.ui.theme.hueForName
import io.github.ronganam.dana.data.network.ServerConfig
import android.content.Context
import android.content.Intent
import android.util.Log
import androidx.compose.runtime.Composable
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.glance.GlanceId
import androidx.glance.GlanceModifier
import androidx.glance.action.ActionParameters
import androidx.glance.action.actionParametersOf
import androidx.glance.action.clickable
import androidx.glance.appwidget.GlanceAppWidget
import androidx.glance.appwidget.GlanceAppWidgetReceiver
import androidx.glance.appwidget.action.ActionCallback
import androidx.glance.appwidget.action.actionRunCallback
import androidx.glance.appwidget.action.actionStartActivity
import androidx.glance.appwidget.cornerRadius
import androidx.glance.appwidget.lazy.LazyColumn
import androidx.glance.appwidget.lazy.items
import androidx.glance.appwidget.provideContent
import androidx.glance.appwidget.updateAll
import androidx.glance.background
import androidx.glance.color.ColorProvider
import androidx.glance.layout.Alignment
import androidx.glance.layout.Box
import androidx.glance.layout.Column
import androidx.glance.layout.Row
import androidx.glance.layout.Spacer
import androidx.glance.layout.fillMaxSize
import androidx.glance.layout.fillMaxWidth
import androidx.glance.layout.height
import androidx.glance.layout.padding
import androidx.glance.layout.size
import androidx.glance.layout.width
import androidx.glance.text.FontWeight
import androidx.glance.text.Text
import androidx.glance.text.TextStyle
import androidx.glance.unit.ColorProvider as GlanceColor
import io.github.ronganam.dana.AskDanaActivity
import io.github.ronganam.dana.EXTRA_OPEN_PERSON_ID
import io.github.ronganam.dana.EXTRA_OPEN_SCREEN
import io.github.ronganam.dana.MainActivity
import io.github.ronganam.dana.data.sync.TaskActionQueue
import androidx.core.net.toUri

// ---- The app's tokens (day / night) and hues: surfaces, ink, the violet accent ----
internal object W {
    val surface = ColorProvider(LightSurface, DarkSurface)
    val surfaceHigh = ColorProvider(LightSurfaceHigh, DarkSurfaceHigh)
    val ink = ColorProvider(LightInk, DarkInk)
    val inkSoft = ColorProvider(LightInkSoft, DarkInkSoft)
    val mute = ColorProvider(LightMute, DarkMute)
    val accent = ColorProvider(AccentLight, AccentDark)
    val onAccent = ColorProvider(OnAccentLight, OnAccentDark)
    val danger = hueText(Hue.ROSE)
    val warning = hueText(Hue.AMBER)
    /** Needs you (EMBER): the only warm colour. */
    val warm = hueText(Hue.EMBER)
    val events = hueText(Hue.SKY)

    /** A hue as text: the day value darkened to keep 4.5:1 (as `DanaHues.text`), the night value as it is. */
    fun hueText(hue: Hue) = ColorProvider(DanaHues(dark = false).text(hue), hue.dark)
    /** A hue's tint (12% day, 14% night) for a tile behind letters. */
    fun hueTint(hue: Hue) = ColorProvider(hue.light.copy(alpha = 0.12f), hue.dark.copy(alpha = 0.14f))
}

internal fun style(color: GlanceColor = W.ink, size: Int = 14, bold: Boolean = false) =
    TextStyle(color = color, fontSize = size.sp, fontWeight = if (bold) FontWeight.Medium else FontWeight.Normal)

internal fun openApp(context: Context, extras: Intent.() -> Unit = {}) =
    Intent(context, MainActivity::class.java)
        .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_CLEAR_TOP)
        .apply(extras)

internal fun screen(context: Context, route: String) = openApp(context) { putExtra(EXTRA_OPEN_SCREEN, route) }

@Composable
internal fun Card(onClick: Intent? = null, content: @Composable () -> Unit) {
    var m = GlanceModifier.fillMaxSize().background(W.surface).cornerRadius(24.dp).padding(horizontal = 16.dp, vertical = 12.dp)
    if (onClick != null) m = m.clickable(actionStartActivity(onClick))
    Box(modifier = m) { content() }
}

@Composable
internal fun Header(title: String, trailing: String = "", trailingColor: GlanceColor = W.mute, onClick: Intent? = null) {
    var m = GlanceModifier.fillMaxWidth()
    if (onClick != null) m = m.clickable(actionStartActivity(onClick))
    // The title in sentence case (16sp), a count or word at the end; the whole row is a 48dp target.
    Row(modifier = m.height(48.dp), verticalAlignment = Alignment.CenterVertically) {
        Text(title, style = style(W.ink, 16, bold = true), modifier = GlanceModifier.defaultWeight())
        if (trailing.isNotEmpty()) Text(trailing, style = style(trailingColor, 14, bold = true))
    }
}

@Composable
internal fun Muted(text: String) = Text(text, style = style(W.inkSoft, 14), maxLines = 2)

/** A round 48dp tap target with a glyph ("○" to tick, "✓" / "✕" to answer, "☎" to call). */
@Composable
internal fun Tap(label: String, action: androidx.glance.action.Action, color: GlanceColor = W.inkSoft) {
    Box(
        modifier = GlanceModifier.size(48.dp).cornerRadius(24.dp).clickable(action),
        contentAlignment = Alignment.Center,
    ) { Text(label, style = style(color, 18, bold = true)) }
}

internal val KeyId = ActionParameters.Key<String>("id")
private val KeyFlag = ActionParameters.Key<String>("flag")

// =====================================================================
// Ask Dana — a search-bar-like strip
// =====================================================================

class AskWidget : GlanceAppWidget() {
    override suspend fun provideGlance(context: Context, id: GlanceId) = provideContent {
        val open = Intent(context, AskDanaActivity::class.java).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
        Row(
            modifier = GlanceModifier.fillMaxSize().background(W.surface).cornerRadius(28.dp)
                .padding(horizontal = 18.dp).clickable(actionStartActivity(open)),
            verticalAlignment = Alignment.CenterVertically,
        ) {
            Text("Ask Dana…", style = style(W.inkSoft, 16), modifier = GlanceModifier.defaultWeight())
            Box(
                modifier = GlanceModifier.size(48.dp).cornerRadius(24.dp).background(W.accent),
                contentAlignment = Alignment.Center,
            ) {
                androidx.glance.Image(
                    androidx.glance.ImageProvider(io.github.ronganam.dana.R.drawable.ic_widget_mic), contentDescription = "Ask by voice",
                    colorFilter = androidx.glance.ColorFilter.tint(W.onAccent), modifier = GlanceModifier.size(22.dp)
                )
            }
        }
    }
}

// =====================================================================
// Today — briefing headline, next events, what's due (tick to complete)
// =====================================================================

class TodayWidget : GlanceAppWidget() {
    override suspend fun provideGlance(context: Context, id: GlanceId) = provideContent {
        val s = WidgetSnapshot.load(context)
        Card {
            Column(GlanceModifier.fillMaxSize()) {
                Header("Today", if (s.tasks.isNotEmpty()) "${s.tasks.size} due" else "", onClick = screen(context, "tasks"))
                LazyColumn(GlanceModifier.fillMaxSize()) {
                    s.briefingHeadline?.let { h ->
                        item {
                            Column(GlanceModifier.fillMaxWidth().padding(bottom = 6.dp).clickable(actionStartActivity(screen(context, "briefing")))) {
                                Text(h, style = style(W.ink, 15, bold = true), maxLines = 2)
                                s.briefingPoints.take(2).forEach { Text(it, style = style(W.inkSoft, 14), maxLines = 2) }
                            }
                        }
                    }
                    items(s.events) { (time, title) ->
                        Row(GlanceModifier.fillMaxWidth().height(40.dp), verticalAlignment = Alignment.CenterVertically) {
                            Text(time, style = style(W.events, 14, bold = true), modifier = GlanceModifier.width(60.dp))
                            Text(title, style = style(W.ink, 14), maxLines = 1)
                        }
                    }
                    if (s.events.isNotEmpty() && s.tasks.isNotEmpty()) item { Spacer(GlanceModifier.height(4.dp)) }
                    items(s.tasks) { (tid, title, due) ->
                        Row(GlanceModifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically) {
                            Tap("○", actionRunCallback<CompleteTaskAction>(actionParametersOf(KeyId to tid)), W.mute)
                            Text(title, style = style(W.ink, 14), maxLines = 1, modifier = GlanceModifier.defaultWeight()
                                .clickable(actionStartActivity(screen(context, "tasks"))))
                            if (due.isNotEmpty()) Text(due, style = style(if (due == "overdue") W.danger else W.inkSoft, 13, bold = due == "overdue"))
                        }
                    }
                    if (s.briefingHeadline == null && s.events.isEmpty() && s.tasks.isEmpty()) {
                        item { Muted(if (s.updatedAt == 0L) "Loading…" else "Nothing on today. Enjoy.") }
                    }
                }
            }
        }
    }
}

class CompleteTaskAction : ActionCallback {
    override suspend fun onAction(context: Context, glanceId: GlanceId, parameters: ActionParameters) {
        val id = parameters[KeyId] ?: return
        Snapshot.removeTask(context, id)
        TodayWidget().updateAll(context)
        runCatching { TaskActionQueue.complete(context, id) }.onFailure { Log.w("Widgets", "Complete failed", it) }
        WidgetRefreshWorker.refreshNow(context)
    }
}

// =====================================================================
// Waiting on you — pending suggestions with accept / dismiss
// =====================================================================

class WaitingWidget : GlanceAppWidget() {
    override suspend fun provideGlance(context: Context, id: GlanceId) = provideContent {
        val s = WidgetSnapshot.load(context)
        Card {
            Column(GlanceModifier.fillMaxSize()) {
                Header("Waiting on you", if (s.suggestionCount > 0) "${s.suggestionCount}" else "", W.accent, screen(context, "waiting"))
                if (s.suggestions.isEmpty()) Muted("Nothing to decide right now.")
                LazyColumn(GlanceModifier.fillMaxSize()) {
                    items(s.suggestions) { (sid, title, source) ->
                        Row(GlanceModifier.fillMaxWidth().padding(vertical = 2.dp), verticalAlignment = Alignment.CenterVertically) {
                            Column(GlanceModifier.defaultWeight().clickable(actionStartActivity(screen(context, if (source == "notification") "inbox" else "waiting")))) {
                                Text(title.ifBlank { "Suggestion" }, style = style(W.ink, 14), maxLines = 2)
                                Text(if (source == "notification") "From a notification" else "From a call", style = style(W.inkSoft, 13))
                            }
                            Tap("✓", actionRunCallback<SuggestionAction>(actionParametersOf(KeyId to sid, KeyFlag to "accept")), W.accent)
                            Tap("✕", actionRunCallback<SuggestionAction>(actionParametersOf(KeyId to sid, KeyFlag to "dismiss")), W.mute)
                        }
                    }
                }
            }
        }
    }
}

class SuggestionAction : ActionCallback {
    override suspend fun onAction(context: Context, glanceId: GlanceId, parameters: ActionParameters) {
        val id = parameters[KeyId] ?: return
        val accept = parameters[KeyFlag] == "accept"
        Snapshot.removeSuggestion(context, id)
        WaitingWidget().updateAll(context)
        runCatching {
            val api = ServerConfig.load(context).api()
            if (accept) api.calls.accept(id) else api.calls.dismiss(id)
        }.onFailure { Log.w("Widgets", "Suggestion action failed", it) }
        WidgetRefreshWorker.refreshNow(context)
    }
}

// =====================================================================
// People — pinned people: tap for their page, ☎ to call
// =====================================================================

class PeopleWidget : GlanceAppWidget() {
    override suspend fun provideGlance(context: Context, id: GlanceId) = provideContent {
        val s = WidgetSnapshot.load(context)
        Card {
            Column(GlanceModifier.fillMaxSize()) {
                Header("People", onClick = screen(context, "people"))
                if (s.people.isEmpty()) Muted("Pin people in Dana to see them here.")
                LazyColumn(GlanceModifier.fillMaxSize()) {
                    items(s.people) { p ->
                        Row(GlanceModifier.fillMaxWidth().height(56.dp), verticalAlignment = Alignment.CenterVertically) {
                            // Initials on the person's hue (the same one as in the app).
                            val hue = hueForName(p.name)
                            Box(GlanceModifier.size(36.dp).cornerRadius(18.dp).background(W.hueTint(hue)), contentAlignment = Alignment.Center) {
                                Text(p.initials.ifBlank { p.name.take(1) }, style = style(W.hueText(hue), 13, bold = true))
                            }
                            Spacer(GlanceModifier.width(10.dp))
                            Column(GlanceModifier.defaultWeight().clickable(actionStartActivity(openApp(context) { putExtra(EXTRA_OPEN_PERSON_ID, p.id) }))) {
                                Text(p.name, style = style(W.ink, 14, bold = true), maxLines = 1)
                                val sub = listOfNotNull(
                                    p.ago.takeIf { it.isNotBlank() },
                                    "${p.open} open".takeIf { p.open > 0 },
                                    "been a while".takeIf { p.drifting },
                                ).joinToString(" · ")
                                // Warm only for what needs you (been a while).
                                if (sub.isNotEmpty()) Text(sub, style = style(if (p.drifting) W.warm else W.inkSoft, 13), maxLines = 1)
                            }
                            if (p.phone.isNotBlank()) {
                                Tap("☎", actionStartActivity(Intent(Intent.ACTION_DIAL, "tel:${p.phone}".toUri()).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)), W.accent)
                            }
                        }
                    }
                }
            }
        }
    }
}

// =====================================================================
// Inbox — needs-you count + the AI overview
// =====================================================================

class InboxWidget : GlanceAppWidget() {
    override suspend fun provideGlance(context: Context, id: GlanceId) = provideContent {
        val s = WidgetSnapshot.load(context)
        Card(onClick = screen(context, "inbox")) {
            Column(GlanceModifier.fillMaxSize()) {
                Header("Inbox", "${s.inboxActive} active")
                Row(verticalAlignment = Alignment.Bottom) {
                    Text("${s.inboxNeeds}", style = style(if (s.inboxNeeds > 0) W.warm else W.ink, 30, bold = true))
                    Spacer(GlanceModifier.width(6.dp))
                    Text(if (s.inboxNeeds == 1) "needs you" else "need you", style = style(W.inkSoft, 14), modifier = GlanceModifier.padding(bottom = 5.dp))
                }
                Spacer(GlanceModifier.height(4.dp))
                if (s.inboxPoints.isEmpty()) Muted(if (s.inboxActive == 0) "All clear." else "")
                s.inboxPoints.forEach { Text(it, style = style(W.inkSoft, 14), maxLines = 2, modifier = GlanceModifier.padding(bottom = 2.dp)) }
            }
        }
    }
}

// ---- Optimistic snapshot edits ----

private object Snapshot {
    @Synchronized
    fun removeTask(context: Context, id: String) {
        val o = WidgetSnapshot.stored(context)
        WidgetSnapshot.save(context, o.copy(tasks = o.tasks.filter { it.id != id }), commit = true)
    }

    @Synchronized
    fun removeSuggestion(context: Context, id: String) {
        val o = WidgetSnapshot.stored(context)
        val kept = o.suggestions.filter { it.id != id }
        val count = if (kept.size < o.suggestions.size) (o.suggestionCount - 1).coerceAtLeast(0) else o.suggestionCount
        WidgetSnapshot.save(context, o.copy(suggestions = kept, suggestionCount = count), commit = true)
    }
}

// ---- Receivers (declared in the phone manifest) ----

class AskWidgetReceiver : GlanceAppWidgetReceiver() { override val glanceAppWidget: GlanceAppWidget = AskWidget() }
class TodayWidgetReceiver : GlanceAppWidgetReceiver() {
    override val glanceAppWidget: GlanceAppWidget = TodayWidget()
    override fun onEnabled(context: Context) { super.onEnabled(context); io.github.ronganam.dana.DanaWidgets.schedule(context) }
}
class WaitingWidgetReceiver : GlanceAppWidgetReceiver() {
    override val glanceAppWidget: GlanceAppWidget = WaitingWidget()
    override fun onEnabled(context: Context) { super.onEnabled(context); io.github.ronganam.dana.DanaWidgets.schedule(context) }
}
class PeopleWidgetReceiver : GlanceAppWidgetReceiver() {
    override val glanceAppWidget: GlanceAppWidget = PeopleWidget()
    override fun onEnabled(context: Context) { super.onEnabled(context); io.github.ronganam.dana.DanaWidgets.schedule(context) }
}
class InboxWidgetReceiver : GlanceAppWidgetReceiver() {
    override val glanceAppWidget: GlanceAppWidget = InboxWidget()
    override fun onEnabled(context: Context) { super.onEnabled(context); io.github.ronganam.dana.DanaWidgets.schedule(context) }
}
class ShoppingWidgetReceiver : GlanceAppWidgetReceiver() {
    override val glanceAppWidget: GlanceAppWidget = ShoppingWidget()
    override fun onEnabled(context: Context) { super.onEnabled(context); io.github.ronganam.dana.DanaWidgets.schedule(context) }
}
