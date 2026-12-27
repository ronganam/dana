package io.github.ronganam.dana

import android.content.Context
import io.github.ronganam.dana.widgets.DanaWidgetsImpl
import io.github.ronganam.dana.widgets.ShoppingWidgetSync
import io.github.ronganam.dana.widgets.WidgetRefreshWorker
import io.github.ronganam.dana.widgets.WidgetStore
import kotlinx.coroutines.launch

/** Phone: home-screen widgets (widgets/). Kiosk / TV have a no-op twin in src/nopush. */
object DanaWidgets {
    /** Re-read the server and redraw every widget (debounced by WorkManager's unique work). */
    fun refresh(context: Context) = WidgetRefreshWorker.refreshNow(context.applicationContext)

    /** App start: keep the 30-minute refresh scheduled. */
    fun schedule(context: Context) {
        WidgetRefreshWorker.schedule(context.applicationContext)
        WidgetRefreshWorker.refreshNow(context.applicationContext)
        kotlinx.coroutines.CoroutineScope(kotlinx.coroutines.Dispatchers.Default).launch { DanaWidgetsImpl.previews(context.applicationContext) }
    }

    /** Follow the clock while the screen is on, so a widget never says what has passed. */
    fun watch(context: Context) = WidgetStore.watch(context.applicationContext)

    /**
     * Paired anew or unpaired: forget the snapshot of the old pairing (another
     * account's tasks, people and inbox), redraw at once (empty) and read the
     * new server. App start already refreshes ([schedule]).
     */
    fun pairingChanged(context: Context) = WidgetRefreshWorker.reset(context.applicationContext)

    /** What needs the owner changed: its widget reads the day again (the answers Dana wrote come with it). */
    fun needsChanged(context: Context) = WidgetStore.refresh(context.applicationContext)

    /** What was answered from here did not go: it needs the owner again. */
    fun notAnswered(context: Context, key: String) = WidgetStore.notAnswered(context.applicationContext, key)

    /** The shopping list the phone shows changed: redraw the Shopping widget, update the watch. */
    fun shoppingChanged(context: Context) = ShoppingWidgetSync.changed(context.applicationContext)
}
