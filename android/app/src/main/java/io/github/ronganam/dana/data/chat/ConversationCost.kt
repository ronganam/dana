package io.github.ronganam.dana.data.chat

import io.github.ronganam.dana.data.network.LenientList
import kotlinx.serialization.Serializable
import java.util.Locale
import kotlin.math.roundToLong

/** One line of a conversation's cost: what for ([key] a purpose, `chat` for Dana's own steps) and USD. */
@Serializable
data class CostPart(val key: String = "", val label: String = "", val cost: Double = 0.0)

/**
 * What a conversation has cost so far (`cost` in every session state, and
 * `GET /api/sessions/{id}/cost`; server `docs/usage.md`, "Per conversation"):
 * its own steps and the work it started (a browsing task) together, in USD.
 * The shared thread's is its current topic's ([since] when it began). Model
 * calls are billed in dollars, so this is never the user's currency.
 */
@Serializable
data class ConversationCost(
    val total: Double = 0.0,
    /** Calls whose price is unknown (left out of [total]). */
    val unpriced: Int = 0,
    /** Epoch seconds the shared thread's topic began; null for a whole chat. */
    val since: Double? = null,
    val parts: LenientList<CostPart> = emptyList()
) {
    /** Shown once something was spent (a new chat or topic shows nothing). */
    val shown: Boolean get() = total > 0 || unpriced > 0

    /** The breakdown, the costliest first, then the calls without a known price (no amount). */
    fun lines(): List<Pair<String, String>> {
        if (!shown) return emptyList()
        val out = parts.filter { it.cost > 0 }.map { (it.label.ifBlank { it.key.ifBlank { "Other" } }) to usd(it.cost) }
        return if (unpriced > 0) out + ((if (unpriced == 1) "1 call without a known price" else "$unpriced calls without a known price") to "")
        else out
    }

    /** One sentence for screen readers: "This topic has cost $3.75: Browsing for you $2.75, Chat $1.00". */
    fun summary(thread: Boolean): String {
        if (!shown) return ""
        val parts = lines().joinToString(", ") { (label, value) -> if (value.isEmpty()) label else "$label $value" }
        return (if (thread) "This topic has cost " else "This chat has cost ") + usd(total) + (if (parts.isEmpty()) "" else ": $parts")
    }

    companion object {
        /** "$0.84"; "<$0.01" for a fraction of a cent; whole dollars from $100. The same as the web's. */
        fun usd(value: Double): String = when {
            value <= 0.0 -> "$0.00"
            value < 0.01 -> "<$0.01"
            value >= 100.0 -> "$" + String.format(Locale.US, "%,d", value.roundToLong())
            else -> "$" + String.format(Locale.US, "%.2f", value)
        }
    }
}
