package io.github.ronganam.dana.wear.alert

import io.github.ronganam.dana.protocol.WatchAlert

/** What an alert from the phone does here. */
enum class AlertStep { IGNORE, START, UPDATE }

/** The pure rules of [WatchAlerts]. */
object AlertRule {
    /** Never longer than this, whatever the phone says. */
    const val MAX_MS = 180_000L

    /** Three hard pulses and a short rest: on, off, on, off… in ms. */
    private val PULSES = longArrayOf(700, 150, 700, 150, 700, 800)

    /** [incoming] while [ringing] (null: nothing) rings: too late, new words for the same one, or a new alert. */
    fun step(ringing: WatchAlert?, incoming: WatchAlert, nowMs: Long): AlertStep = when {
        incoming.id.isBlank() || incoming.title.isBlank() || incoming.until <= nowMs -> AlertStep.IGNORE
        ringing != null && ringing.id == incoming.id && ringing.until > nowMs -> AlertStep.UPDATE
        else -> AlertStep.START
    }

    /** [alert] as it rings here from [nowMs]: over after [MAX_MS] at the latest. */
    fun bounded(alert: WatchAlert, nowMs: Long): WatchAlert = alert.copy(until = alert.until.coerceAtMost(nowMs + MAX_MS))

    /** The buzz for [forMs], over exactly then: off and on in turn, starting off. */
    fun waveform(forMs: Long): LongArray {
        val timings = mutableListOf(0L)
        var left = forMs
        var i = 0
        while (left > 0) {
            val next = PULSES[i++ % PULSES.size].coerceAtMost(left)
            timings += next
            left -= next
        }
        return timings.toLongArray()
    }
}
