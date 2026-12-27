package io.github.ronganam.dana

import android.content.Context

/** Kiosk / TV: no home-screen widgets. */
object DanaWidgets {
    fun refresh(context: Context) {}
    fun schedule(context: Context) {}
    fun watch(context: Context) {}
    fun needsChanged(context: Context) {}
    fun shoppingChanged(context: Context) {}
    fun pairingChanged(context: Context) {}
    fun notAnswered(context: Context, key: String) = Unit
}
