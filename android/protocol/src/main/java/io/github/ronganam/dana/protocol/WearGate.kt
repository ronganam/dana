package io.github.ronganam.dana.protocol

import kotlinx.serialization.Serializable

/**
 * [WearPaths.GATE]: the way in is close (driving home, or just got in the car there), so the watch shows one big
 * button that opens it, until [until] (epoch ms) at the latest. The same [id] again changes what it says; an [at]
 * older than what the watch has is a message that came late. [WearPaths.GATE_DONE] and [WearPaths.GATE_OPEN]
 * (the button was pressed) only need [id].
 */
@Serializable
data class WatchGate(
    val id: String = "",
    /** The gate's own name ("Parking gate"). */
    val name: String = "",
    /** [ASK], [OPENING], [OPEN] or [FAILED]. */
    val state: String = ASK,
    /** Why it didn't open, for [FAILED]. */
    val text: String = "",
    val at: Long = 0,
    val until: Long = 0,
) {
    fun encode(): String = WearJson.encodeToString(serializer(), this)

    companion object {
        const val ASK = "ask"
        const val OPENING = "opening"
        const val OPEN = "open"
        const val FAILED = "failed"

        fun decode(text: String): WatchGate? = serializer().decodeOrNull(text)
    }
}
