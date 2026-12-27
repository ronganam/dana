package io.github.ronganam.dana.protocol

import kotlinx.serialization.SerialName
import kotlinx.serialization.Serializable

/**
 * [WearPaths.ALERT]: a live activity's alert that must not be missed ("Get off next"): the watch buzzes and
 * shows it until "Got it" or [until]. [id] is the live activity's; [momentAt] the moment its countdown runs to
 * (epoch ms, 0 when there is none); [until] when the alert is over by itself (epoch ms).
 * [WearPaths.ALERT_DONE] and [WearPaths.ALERT_HANDLED_ON_WATCH] only need [id].
 */
@Serializable
data class WatchAlert(
    val id: String = "",
    val title: String = "",
    val text: String = "",
    val context: String = "",
    @SerialName("moment_at") val momentAt: Long = 0,
    val until: Long = 0,
) {
    fun encode(): String = WearJson.encodeToString(serializer(), this)

    companion object {
        /** What a watch app that rings for these announces (`wear/src/main/res/values/wear.xml`). */
        const val CAPABILITY = "dana_alert"

        fun decode(text: String): WatchAlert? = serializer().decodeOrNull(text)
    }
}
