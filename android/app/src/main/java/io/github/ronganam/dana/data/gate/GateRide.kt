package io.github.ronganam.dana.data.gate

/** What a moment of a ride changes: the button comes, goes, or nothing. */
enum class GateStep { NONE, SHOW, OVER }

/** How often a ride asks where it is: every [everyMs], with GPS when [precise]. */
data class FixPace(val everyMs: Long, val precise: Boolean)

/**
 * One ride in the car, from getting in to getting out, and when the gate button belongs on the watch: at once when the
 * ride starts within [showM] of home (leaving), and when it comes back within [showM] (arriving). It goes when the car
 * is past [GONE_M] more than that, a while after the gate opened, or after [SHOWN_MS] unanswered; then only driving
 * away and coming back brings it again. Pure: the distances and the time come from outside.
 */
class GateRide(private val showM: Int) {
    private enum class Phase { UNKNOWN, AWAY, SHOWN, QUIET }

    private var phase = Phase.UNKNOWN
    private var overAt = 0L

    val shown: Boolean get() = phase == Phase.SHOWN

    /** The car is [distanceM] from home, known to within [accuracyM]. */
    fun at(distanceM: Double, accuracyM: Double, nowMs: Long): GateStep {
        // A rough fix (a car park, the first seconds) says nothing about the last 200 metres.
        if (accuracyM > ROUGH_M && distanceM - accuracyM <= showM + GONE_M) return time(nowMs)
        return when {
            distanceM > showM + GONE_M -> {
                val had = shown
                phase = Phase.AWAY
                if (had) GateStep.OVER else GateStep.NONE
            }
            distanceM <= showM && (phase == Phase.AWAY || phase == Phase.UNKNOWN) -> {
                phase = Phase.SHOWN
                overAt = nowMs + SHOWN_MS
                GateStep.SHOW
            }
            // Started a little further than the button's distance: coming closer is arriving.
            phase == Phase.UNKNOWN -> { phase = Phase.AWAY; GateStep.NONE }
            else -> time(nowMs)
        }
    }

    /** The gate opened: the button stays a little longer, for one that closes before the car is through. */
    fun opened(nowMs: Long) {
        if (shown) overAt = minOf(overAt, nowMs + AFTER_OPEN_MS)
    }

    /** Time passed without a new place. */
    fun time(nowMs: Long): GateStep {
        if (!shown || nowMs < overAt) return GateStep.NONE
        phase = Phase.QUIET
        return GateStep.OVER
    }

    companion object {
        const val GONE_M = 100
        const val SHOWN_MS = 4 * 60_000L
        const val AFTER_OPEN_MS = 60_000L
        const val ROUGH_M = 100.0

        /** Rarely far away and every 2 seconds on the last stretch, never late at highway speed. Without GPS only where a kilometre more or less changes nothing. */
        fun pace(distanceM: Double?, showM: Int): FixPace {
            val left = (distanceM ?: 0.0) - showM
            return when {
                left > 15_000 -> FixPace(120_000, precise = false)
                left > 5_000 -> FixPace(30_000, precise = true)
                left > 1_500 -> FixPace(10_000, precise = true)
                else -> FixPace(2_000, precise = true)
            }
        }
    }
}
