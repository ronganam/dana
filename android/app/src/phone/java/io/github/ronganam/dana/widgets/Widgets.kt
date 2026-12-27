package io.github.ronganam.dana.widgets

import android.content.Context
import android.content.Intent
import androidx.compose.runtime.Composable
import androidx.compose.ui.unit.dp
import androidx.core.net.toUri
import androidx.glance.ColorFilter
import androidx.glance.GlanceModifier
import androidx.glance.Image
import androidx.glance.ImageProvider
import androidx.glance.LocalContext
import androidx.glance.LocalSize
import androidx.glance.action.ActionParameters
import androidx.glance.action.clickable
import androidx.glance.appwidget.GlanceAppWidget
import androidx.glance.appwidget.GlanceAppWidgetReceiver
import androidx.glance.appwidget.action.actionStartActivity
import androidx.glance.appwidget.cornerRadius
import androidx.glance.appwidget.lazy.LazyColumn
import androidx.glance.appwidget.lazy.items
import androidx.glance.background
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
import androidx.glance.text.Text
import io.github.ronganam.dana.AskDanaActivity
import io.github.ronganam.dana.EXTRA_OPEN_PERSON_ID
import io.github.ronganam.dana.R

/*
 * The home-screen widgets (docs/widgets.md): Now ([NowWidget]), Day ([DayWidget]), Needs you ([NeedsWidget]), Coming up
 * ([NextWidget]) and a kept answer ([KeptWidget]) in their own files; here Ask Dana and People, and every receiver.
 */

internal val KeyId = ActionParameters.Key<String>("id")

// =====================================================================
// Ask Dana — a search-bar-like strip; one cell wide, only the microphone
// =====================================================================

class AskWidget : DayGlance() {
    @Composable
    override fun Draw(s: WidgetState) {
        val open = actionStartActivity(Intent(LocalContext.current, AskDanaActivity::class.java).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK))
        val narrow = LocalSize.current.width < 130.dp
        val mic: @Composable () -> Unit = {
            Box(GlanceModifier.size(48.dp).cornerRadius(24.dp).background(W.filled).clickable(open), contentAlignment = Alignment.Center) {
                Image(ImageProvider(R.drawable.ic_widget_mic), "Ask Dana by voice", colorFilter = ColorFilter.tint(W.onFilled), modifier = GlanceModifier.size(22.dp))
            }
        }
        if (narrow) Box(GlanceModifier.fillMaxSize(), contentAlignment = Alignment.Center) { mic() }
        else Row(
            GlanceModifier.fillMaxSize().background(W.surface).cornerRadius(28.dp).padding(start = 20.dp, end = 6.dp).clickable(open),
            verticalAlignment = Alignment.CenterVertically,
        ) {
            Text("Ask Dana", style = style(W.inkSoft, 16), modifier = GlanceModifier.defaultWeight())
            mic()
        }
    }
}

// =====================================================================
// People — pinned people: tap for their page, ☎ to call
// =====================================================================

class PeopleWidget : DayGlance() {
    @Composable
    override fun Draw(s: WidgetState) {
        val context = LocalContext.current
        val people = WidgetSnapshot.people(context)
        Card {
            Column(GlanceModifier.fillMaxSize()) {
                Header("People", onClick = screen(context, "people"))
                if (people.isEmpty()) Muted("Pin people in Dana to see them here.")
                LazyColumn(GlanceModifier.fillMaxSize()) {
                    items(people) { p ->
                        Row(GlanceModifier.fillMaxWidth().height(56.dp), verticalAlignment = Alignment.CenterVertically) {
                            Initial(p.name, p.initials.ifBlank { p.name.take(1) })
                            Spacer(GlanceModifier.width(10.dp))
                            Column(GlanceModifier.defaultWeight().clickable(actionStartActivity(openApp(context) { putExtra(EXTRA_OPEN_PERSON_ID, p.id) }))) {
                                Text(p.name, style = style(W.ink, LINE, bold = true), maxLines = 1)
                                val sub = listOfNotNull(
                                    p.ago.takeIf { it.isNotBlank() },
                                    "${p.open} open".takeIf { p.open > 0 },
                                    "been a while".takeIf { p.drifting },
                                ).joinToString(" · ")
                                // Warm only for what needs you (been a while).
                                if (sub.isNotEmpty()) Text(sub, style = style(if (p.drifting) W.warm else W.inkSoft, SMALL), maxLines = 1)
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

// ---- Receivers (declared in the phone manifest) ----

/** Every widget's receiver: the first one placed starts the refreshes. */
abstract class DanaWidgetReceiver(override val glanceAppWidget: GlanceAppWidget) : GlanceAppWidgetReceiver() {
    override fun onEnabled(context: Context) { super.onEnabled(context); io.github.ronganam.dana.DanaWidgets.schedule(context) }
}

class AskWidgetReceiver : DanaWidgetReceiver(AskWidget())
/** The Day. The names of these three are older than what they show: a home screen keeps a widget by its receiver's name. */
class TodayWidgetReceiver : DanaWidgetReceiver(DayWidget())
/** Needs you. */
class WaitingWidgetReceiver : DanaWidgetReceiver(NeedsWidget())
/** Now (it was the Messages widget). */
class InboxWidgetReceiver : DanaWidgetReceiver(NowWidget())
class PeopleWidgetReceiver : DanaWidgetReceiver(PeopleWidget())
class ShoppingWidgetReceiver : DanaWidgetReceiver(ShoppingWidget())
class NextWidgetReceiver : DanaWidgetReceiver(NextWidget())
class KeptWidgetReceiver : DanaWidgetReceiver(KeptWidget()) {
    override fun onDeleted(context: Context, appWidgetIds: IntArray) { super.onDeleted(context, appWidgetIds); KeptStore.removed(context, appWidgetIds) }
}
