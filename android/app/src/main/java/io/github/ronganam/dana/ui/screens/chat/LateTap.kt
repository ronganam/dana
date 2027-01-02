package io.github.ronganam.dana.ui.screens.chat

/**
 * The tap that meant "stop listening" but came just after Dana heard the end
 * by herself: the button under the finger has changed by then, so for
 * [GRACE_MS] it does nothing. Listening the user ended themselves has no late tap.
 */
internal class LateTap(private val now: () -> Long = { System.nanoTime() / 1_000_000 }) {
    private var listening = false
    private var byUser = false
    private var endedAt: Long? = null

    /** What the button shows now. */
    fun listening(on: Boolean) {
        if (on == listening) return
        listening = on
        endedAt = if (on || byUser) null else now()
        byUser = false
    }

    /** The user ends the listening with the button. */
    fun ended() { byUser = listening }

    /** A press now was meant for the listening that just ended. */
    fun isLate(): Boolean = endedAt?.let { now() - it < GRACE_MS } == true

    companion object { const val GRACE_MS = 1_200L }
}
