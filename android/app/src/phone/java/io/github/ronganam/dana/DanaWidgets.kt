package io.github.ronganam.dana

import android.content.Context
import io.github.ronganam.dana.widgets.ShoppingWidgetSync
import io.github.ronganam.dana.widgets.WidgetRefreshWorker

/** Phone: home-screen widgets (widgets/). Kiosk / TV have a no-op twin in src/nopush. */
object DanaWidgets {
    /** Re-read the server and redraw every widget (debounced by WorkManager's unique work). */
    fun refresh(context: Context) = WidgetRefreshWorker.refreshNow(context.applicationContext)

    /** App start: keep the 30-minute refresh scheduled. */
    fun schedule(context: Context) {
        WidgetRefreshWorker.schedule(context.applicationContext)
        WidgetRefreshWorker.refreshNow(context.applicationContext)
    }

    /**
     * Paired anew or unpaired: forget the snapshot of the old pairing (another
     * account's tasks, people and inbox), redraw at once (empty) and read the
     * new server. App start already refreshes ([schedule]).
     */
    fun pairingChanged(context: Context) = WidgetRefreshWorker.reset(context.applicationContext)

    /** What needs the owner changed: redraw its widget. */
    fun needsChanged(context: Context) = WidgetRefreshWorker.needsChanged(context.applicationContext)

    /** The shopping list the phone shows changed: redraw the Shopping widget, update the watch. */
    fun shoppingChanged(context: Context) = ShoppingWidgetSync.changed(context.applicationContext)
}
