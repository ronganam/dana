package io.github.ronganam.dana.push

import android.content.Context
import io.github.ronganam.dana.RingingReminder

/** Kiosk / TV: never in a car, so reminders always ring the usual way. */
object CarReminders {
    @Suppress("UNUSED_PARAMETER", "RedundantSuspendModifier")
    suspend fun show(context: Context, reminders: List<RingingReminder>, at: Long): Boolean = false
}
