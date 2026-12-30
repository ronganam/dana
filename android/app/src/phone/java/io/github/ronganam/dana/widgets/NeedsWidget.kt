package io.github.ronganam.dana.widgets

import android.content.Context
import android.util.Log
import android.widget.Toast
import androidx.compose.runtime.Composable
import androidx.compose.ui.unit.dp
import androidx.datastore.preferences.core.Preferences
import androidx.datastore.preferences.core.stringPreferencesKey
import androidx.glance.GlanceId
import androidx.glance.GlanceModifier
import androidx.glance.LocalContext
import androidx.glance.LocalSize
import androidx.glance.action.ActionParameters
import androidx.glance.action.actionParametersOf
import androidx.glance.action.clickable
import androidx.glance.appwidget.action.ActionCallback
import androidx.glance.appwidget.action.actionRunCallback
import androidx.glance.appwidget.action.actionStartActivity
import androidx.glance.appwidget.cornerRadius
import androidx.glance.appwidget.state.updateAppWidgetState
import androidx.glance.background
import androidx.glance.currentState
import androidx.glance.layout.Alignment
import androidx.glance.layout.Box
import androidx.glance.layout.Column
import androidx.glance.layout.Row
import androidx.glance.layout.Spacer
import androidx.glance.layout.fillMaxHeight
import androidx.glance.layout.fillMaxSize
import androidx.glance.layout.fillMaxWidth
import androidx.glance.layout.height
import androidx.glance.layout.padding
import androidx.glance.text.Text
import io.github.ronganam.dana.data.network.ServerConfig
import io.github.ronganam.dana.data.notifications.DanaNotificationListener
import io.github.ronganam.dana.data.notifications.PhoneNotificationActions
import io.github.ronganam.dana.data.wear.WatchLiveBridge
import io.github.ronganam.dana.push.AnswerWorker
import io.github.ronganam.dana.push.ShadeAct
import io.github.ronganam.dana.push.ShadeWorker
import io.github.ronganam.dana.ui.components.isolate
import io.github.ronganam.dana.ui.components.isolateRtlRuns
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext

/**
 * Needs you, one at a time: who, their words, and the answer Dana already wrote, sent from here with two taps on the
 * same button. The next one is a tap away; nothing is cut in half to show that there are more.
 */
class NeedsWidget : DayGlance() {
    @Composable
    override fun Draw(s: WidgetState) {
        val context = LocalContext.current
        val size = LocalSize.current
        val needs = s.needs
        val at = needs.indexOfFirst { it.key == currentState<Preferences?>()?.get(AT) }.coerceAtLeast(0)
        val n = needs.getOrNull(at)
        if (n == null) { Clear(s); return }
        val next = needs.getOrNull((at + 1) % needs.size)?.takeIf { needs.size > 1 }
        val open = screen(context, if (n.need.key.startsWith("loop:")) "loops/" + n.need.key.removePrefix("loop:") else "now/" + n.need.key)
        val low = size.height < 120.dp
        // Two rows high, their words stand under the name, so that the answer has the middle.
        val tight = size.height < 180.dp
        val said = if (low || tight && n.draft != null) n.need.text else n.source.split(" · ").let { p -> if (p.size > 2) "${p.first()} · ${p.last()}" else n.source }
        val body = n.need.text.takeIf { it.isNotBlank() && it != said }
        val lines = ((size.height.value - 24 - 40 - 44 - 10 - (if (body == null) 0 else 22)) / (LINE * 1.2f)).toInt().coerceAtMost(6)
        val words = if (low) null else WidgetDay.sendable(n) { lineCount(context, it, size.width - 28.dp - 24.dp, LINE - 1) <= lines }
        Card(onClick = open, padding = 14.dp) {
            Column(GlanceModifier.fillMaxSize()) {
                Row(GlanceModifier.fillMaxWidth().height(40.dp), verticalAlignment = Alignment.CenterVertically) {
                    n.who?.let { Initial(it, size = 34.dp); Gap(10.dp) }
                    Column(GlanceModifier.defaultWeight()) {
                        Text(isolateRtlRuns(n.need.title), style = style(W.ink, LINE, bold = true), maxLines = if (n.who == null && !low && (body != null || n.need.text.isBlank())) 2 else 1)
                        if (said.isNotBlank() && (low || n.who != null || said == n.need.text)) Text(isolate(said), style = style(W.inkSoft, SMALL), maxLines = 1)
                    }
                    if (next != null) Box(
                        GlanceModifier.height(40.dp).padding(start = 12.dp).clickable(actionRunCallback<NextNeedAction>(actionParametersOf(KeyNeed to next.key))).says("${at + 1} of ${needs.size}, next"),
                        contentAlignment = Alignment.CenterEnd
                    ) { Text("${at + 1} of ${needs.size}  ›", style = style(W.warm, SMALL, bold = true), maxLines = 1) }
                }
                if (!low) {
                    if (body != null) Text(isolate(body), style = style(W.ink, LINE - 1), maxLines = if (words != null || size.height < 170.dp) 1 else 3, modifier = GlanceModifier.padding(top = 2.dp))
                    if (words != null) Box(GlanceModifier.padding(top = 4.dp)) {
                        Box(GlanceModifier.background(W.surfaceHigh).cornerRadius(14.dp).padding(horizontal = 12.dp, vertical = 3.dp)) {
                            Text(isolate(words), style = style(W.ink, LINE - 1), maxLines = 6)
                        }
                    }
                    Spacer(GlanceModifier.defaultWeight())
                    Buttons(s, n, words, open)
                }
            }
        }
    }

    @Composable
    private fun Buttons(s: WidgetState, n: WidgetDay.Need, words: String?, open: android.content.Intent) {
        val act = n.need.acts.firstOrNull()?.takeIf { !n.approval }
        Row(verticalAlignment = Alignment.CenterVertically) {
            when {
                words != null -> {
                    val armed = s.armed == n.key
                    Pill(
                        if (armed) "Tap again to send" else "Send this", actionRunCallback<SendAction>(actionParametersOf(KeyNeed to n.key, KeyWords to words)),
                        if (armed) W.warm else W.filled, if (armed) W.surface else W.onFilled
                    )
                }
                // A longer answer, or one that needs something added, is read before it goes.
                n.draft != null -> Pill("See the answer", actionStartActivity(open), W.filled, W.onFilled)
                n.approval || act == null -> Pill("Open", actionStartActivity(open), W.filled, W.onFilled)
            }
            if (act != null) {
                if (n.draft != null) Gap()
                val back = if (n.draft != null) W.surface else W.tonal
                Pill(act.label, actionRunCallback<NeedAction>(actionParametersOf(KeyNeed to n.key, KeyId to act.id, KeyAct to act.action)), back, if (n.draft != null) W.accent else W.onTonal)
            }
        }
    }

    /** Nothing asks: it says so and what the day holds next, instead of an empty card. */
    @Composable
    private fun Clear(s: WidgetState) {
        val next = WidgetDay.track(s.payload?.line, s.now)?.let { t -> t.blocks.firstOrNull { !it.on }?.let { (if (t.today) "" else "Tomorrow ") + "${it.start.format(HM)} ${isolate(it.title)}" } }
        Card(onClick = screen(LocalContext.current, "now")) {
            Column(GlanceModifier.fillMaxSize().fillMaxHeight(), verticalAlignment = Alignment.CenterVertically) {
                Text(if (s.payload == null) "Open Dana to begin" else "Nothing needs you", style = style(W.ink, 18, bold = true), maxLines = 1)
                if (next != null) Text("Next: $next", style = style(W.inkSoft, LINE), maxLines = 1)
            }
        }
    }

    companion object {
        /** Which one this widget shows. */
        internal val AT = stringPreferencesKey("need")
    }
}

internal val KeyNeed = ActionParameters.Key<String>("need")
private val KeyAct = ActionParameters.Key<String>("act")
private val KeyWords = ActionParameters.Key<String>("words")

class NextNeedAction : ActionCallback {
    override suspend fun onAction(context: Context, glanceId: GlanceId, parameters: ActionParameters) {
        val key = parameters[KeyNeed] ?: return
        updateAppWidgetState(context, glanceId) { it[NeedsWidget.AT] = key }
        NeedsWidget().update(context, glanceId)
    }
}

class NeedAction : ActionCallback {
    override suspend fun onAction(context: Context, glanceId: GlanceId, parameters: ActionParameters) {
        val key = parameters[KeyNeed] ?: return
        val act = ShadeAct(parameters[KeyId] ?: return, parameters[KeyAct] ?: return)
        WatchLiveBridge.dropNeed(context, key)
        WidgetStore.answered(context, key)
        ShadeWorker.now(context, act)
        WidgetRefreshWorker.refreshNow(context)
    }
}

/** Sends the words that were on the widget, on the second tap: by Dana in its chat, or with the notification's own reply button. */
class SendAction : ActionCallback {
    override suspend fun onAction(context: Context, glanceId: GlanceId, parameters: ActionParameters) {
        val key = parameters[KeyNeed] ?: return
        val words = parameters[KeyWords] ?: return
        WidgetStore.load(context)
        val s = WidgetStore.state.value
        if (s.armed != key) { WidgetStore.arm(context, key); return }
        // Only what is still the answer: a newer one is shown first.
        val n = s.needs.firstOrNull { it.key == key }
        val draft = n?.draft
        if (draft == null || draft.options.singleOrNull()?.text?.trim() != words) { WidgetStore.refresh(context, after = 0); return }
        val loop = draft.loopId.ifBlank { null }
        if (loop != null) {
            WatchLiveBridge.dropNeed(context, key)
            WidgetStore.answered(context, key)
            AnswerWorker.start(context, loop, words, own = false, madeAt = draft.madeAt.orEmpty(), to = draft.to, tag = null)
            return
        }
        val why = PhoneNotificationActions.reply(context, n.notificationKey, words)
        if (why == null) {
            WatchLiveBridge.dropNeed(context, key)
            WidgetStore.answered(context, key)
            try {
                DanaNotificationListener.cancel(ServerConfig.load(context).api().notifications.replied(draft.notificationId, words))
            } catch (e: CancellationException) {
                throw e
            } catch (e: Exception) {
                Log.w("NeedsWidget", "Sent, but Dana was not told", e)  // the next refresh asks again
            }
        }
        withContext(Dispatchers.Main) { Toast.makeText(context, if (why == null) "Sent to ${isolate(draft.to)}" else why, Toast.LENGTH_SHORT).show() }
        WidgetRefreshWorker.refreshNow(context)
    }
}
