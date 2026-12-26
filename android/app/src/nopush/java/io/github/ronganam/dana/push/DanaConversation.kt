package io.github.ronganam.dana.push

import android.content.Context
import kotlinx.serialization.json.JsonObject

/** Kiosk / TV: no push, so no "Dana" conversation notification. */
object DanaConversation {
    @Suppress("UNUSED_PARAMETER", "RedundantSuspendModifier")
    suspend fun show(context: Context, data: JsonObject, at: Long) {}

    @Suppress("UNUSED_PARAMETER")
    fun settled(context: Context, tag: String?) {}
}
