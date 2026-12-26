package io.github.ronganam.dana.wear.face

import android.content.Context
import io.github.ronganam.dana.protocol.AgendaEvent
import io.github.ronganam.dana.protocol.AgendaGlance
import io.github.ronganam.dana.protocol.AgendaReminder
import io.github.ronganam.dana.protocol.WatchAgenda
import io.github.ronganam.dana.wear.R

/** A made-up day around [now] for the watch face picker's preview. */
internal object FaceSample {
    fun agenda(context: Context, now: Long): WatchAgenda {
        fun at(minutes: Int) = now + minutes * 60_000L
        return WatchAgenda(
            events = listOf(
                AgendaEvent(context.getString(R.string.preview_event_review), at(22), at(82)),
                AgendaEvent(context.getString(R.string.preview_event_lunch), at(142), at(202)),
                AgendaEvent(context.getString(R.string.preview_event_standup), at(292), at(322)),
            ),
            reminders = listOf(
                AgendaReminder("1", context.getString(R.string.preview_task_call), at(472), timed = true),
                AgendaReminder("2", context.getString(R.string.preview_task_groceries), moment = "home"),
            ),
            glances = listOf(AgendaGlance("sample", "train-front", "17:42", context.getString(R.string.preview_glance), at = at(454))),
        )
    }
}
