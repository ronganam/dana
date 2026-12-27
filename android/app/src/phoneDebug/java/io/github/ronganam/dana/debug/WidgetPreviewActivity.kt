package io.github.ronganam.dana.debug

import android.app.Activity
import android.appwidget.AppWidgetHost
import android.appwidget.AppWidgetManager
import android.appwidget.AppWidgetProviderInfo
import android.content.ComponentName
import android.os.Bundle
import android.view.ViewGroup
import android.widget.FrameLayout
import android.widget.LinearLayout
import android.widget.ScrollView
import androidx.compose.runtime.Composable
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.ui.unit.DpSize
import androidx.compose.ui.unit.dp
import androidx.glance.appwidget.ExperimentalGlanceRemoteViewsApi
import androidx.glance.appwidget.GlanceRemoteViews
import androidx.glance.appwidget.composeForPreview
import io.github.ronganam.dana.data.network.ApiJson
import io.github.ronganam.dana.data.network.NowApi
import io.github.ronganam.dana.ui.theme.ThemeMode
import io.github.ronganam.dana.ui.theme.ThemeSettings
import io.github.ronganam.dana.widgets.DayWidget
import io.github.ronganam.dana.widgets.DayGlance
import io.github.ronganam.dana.widgets.Kept
import io.github.ronganam.dana.widgets.KeptWidget
import io.github.ronganam.dana.widgets.LocalLook
import io.github.ronganam.dana.widgets.LocalShift
import io.github.ronganam.dana.widgets.NeedsWidget
import io.github.ronganam.dana.widgets.NextWidget
import io.github.ronganam.dana.widgets.NowWidget
import io.github.ronganam.dana.widgets.WidgetSample
import io.github.ronganam.dana.widgets.WidgetState
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonObject
import java.io.File
import java.time.LocalDateTime

/** Every day widget at the sizes a home screen gives it, drawn through the same RemoteViews (debug builds only). */
@OptIn(ExperimentalGlanceRemoteViewsApi::class)
class WidgetPreviewActivity : Activity() {
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        ThemeSettings.load(this)
        intent.getStringExtra("mode")?.let { m -> ThemeSettings.set(this, ThemeMode.valueOf(m)) }
        if (intent.getStringExtra("set") == "host") { host(); return }
        val file = File(filesDir, "widget_preview.json")
        val at = intent.getStringExtra("at")?.let(LocalDateTime::parse)
        val state = if (file.exists() && at != null) WidgetState(NowApi.parse(file.readText()), LocalDateTime.parse(intent.getStringExtra("read") ?: "$at"), at) else WidgetSample.state()
        val kept = File(filesDir, "kept_preview.json").takeIf { it.exists() }?.let { f ->
            (ApiJson.parseToJsonElement(f.readText()) as JsonObject)["items"].let { it as JsonArray }.map { ApiJson.decodeFromJsonElement(Kept.serializer(), it).drawable() }
        } ?: listOf(WidgetSample.kept)
        val shift = java.time.Duration.between(LocalDateTime.now(), state.now).toMillis()
        val column = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL; setBackgroundColor(0xFF5B7A66.toInt()); setPadding(24, 90, 24, 24) }
        setContentView(ScrollView(this).apply { addView(column) })
        fun add(rows: List<Pair<DpSize, @Composable () -> Unit>>) {
            val row = LinearLayout(this)
            column.addView(row)
            rows.forEach { (size, content) ->
                val d = resources.displayMetrics.density
                val box = FrameLayout(this)
                row.addView(box, LinearLayout.LayoutParams((size.width.value * d).toInt(), (size.height.value * d).toInt()).apply { setMargins(12, 12, 12, 12) })
                CoroutineScope(Dispatchers.Main).launch {
                    val views = GlanceRemoteViews().compose(this@WidgetPreviewActivity, size, content = content).remoteViews
                    box.addView(views.apply(this@WidgetPreviewActivity, box), ViewGroup.LayoutParams(-1, -1))
                }
            }
        }
        fun w(g: DayGlance, w: Int, h: Int): Pair<DpSize, @Composable () -> Unit> = DpSize(w.dp, h.dp) to { CompositionLocalProvider(LocalShift provides shift) { g.Themed(state) } }
        fun k(k: Kept, w: Int, h: Int): Pair<DpSize, @Composable () -> Unit> =
            DpSize(w.dp, h.dp) to { CompositionLocalProvider(LocalLook provides state.look) { KeptWidget().Show(k, android.content.Intent()) } }
        when (intent.getStringExtra("set")) {
            // As the widget picker gets them (the system asks for these on Android 15 and later).
            "picker" -> listOf(Triple(NowWidget(), 300, 150), Triple(NeedsWidget(), 300, 150), Triple(DayWidget(), 300, 150), Triple(KeptWidget(), 220, 150), Triple(NextWidget(), 140, 150)).forEach { (g, w, h) ->
                val d = resources.displayMetrics.density
                val box = FrameLayout(this)
                column.addView(box, LinearLayout.LayoutParams((w * d).toInt(), (h * d).toInt()).apply { setMargins(12, 12, 12, 12) })
                CoroutineScope(Dispatchers.Main).launch { box.addView(g.composeForPreview(this@WidgetPreviewActivity, AppWidgetProviderInfo.WIDGET_CATEGORY_HOME_SCREEN).apply(this@WidgetPreviewActivity, box), ViewGroup.LayoutParams(-1, -1)) }
            }
            "small" -> {
                add(listOf(w(NowWidget(), 307, 68), w(NowWidget(), 156, 68)))
                add(listOf(w(DayWidget(), 307, 68), w(NextWidget(), 156, 68)))
                add(listOf(w(NeedsWidget(), 307, 68), w(NowWidget(), 156, 156)))
                add(listOf(w(NowWidget(), 307, 156)))
                add(listOf(w(NextWidget(), 307, 68), w(NextWidget(), 156, 156)))
                add(listOf(w(DayWidget(), 230, 330), w(NeedsWidget(), 230, 244)))
            }
            "kept" -> kept.chunked(2).forEach { two -> add(two.map { k(it, 230, 156) }); add(two.map { k(it, 230, 244) }) }
            else -> {
                add(listOf(w(NowWidget(), 474, 156)))
                add(listOf(w(NeedsWidget(), 307, 156), w(NextWidget(), 156, 156)))
                add(listOf(w(DayWidget(), 307, 244), k(kept.first(), 156, 244)))
            }
        }
    }

    /** Held here: the system only knows it weakly, and its updates stop with it. */
    private var hosted: AppWidgetHost? = null

    /** The installed widgets themselves, placed in a host of our own, so their buttons work (needs `adb shell appwidget grantbind`). */
    private fun host() {
        val manager = AppWidgetManager.getInstance(this)
        val host = AppWidgetHost(applicationContext, 7).also { hosted = it }
        host.deleteHost()
        val column = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL; setBackgroundColor(0xFF5B7A66.toInt()); setPadding(24, 90, 24, 24) }
        setContentView(ScrollView(this).apply { addView(column) })
        listOf(Triple("InboxWidgetReceiver", 474, 156), Triple("WaitingWidgetReceiver", 307, 156), Triple("TodayWidgetReceiver", 307, 244), Triple("KeptWidgetReceiver", 307, 156), Triple("NextWidgetReceiver", 307, 68)).forEach { (name, w, h) ->
            val id = host.allocateAppWidgetId()
            val options = Bundle().apply {
                putInt(AppWidgetManager.OPTION_APPWIDGET_MIN_WIDTH, w); putInt(AppWidgetManager.OPTION_APPWIDGET_MAX_WIDTH, w)
                putInt(AppWidgetManager.OPTION_APPWIDGET_MIN_HEIGHT, h); putInt(AppWidgetManager.OPTION_APPWIDGET_MAX_HEIGHT, h)
                putParcelableArrayList(AppWidgetManager.OPTION_APPWIDGET_SIZES, arrayListOf(android.util.SizeF(w.toFloat(), h.toFloat())))
            }
            val provider = ComponentName(this, "io.github.ronganam.dana.widgets.$name")
            if (!manager.bindAppWidgetIdIfAllowed(id, provider, options)) { android.util.Log.e("WidgetPreview", "Not allowed to bind"); return }
            val view = host.createView(applicationContext, id, manager.getAppWidgetInfo(id))
            val d = resources.displayMetrics.density
            view.setPadding(0, 0, 0, 0)   // a launcher gives the size without them
            column.addView(view, LinearLayout.LayoutParams((w * d).toInt(), (h * d).toInt()).apply { setMargins(12, 12, 12, 12) })
        }
        host.startListening()
    }
}
