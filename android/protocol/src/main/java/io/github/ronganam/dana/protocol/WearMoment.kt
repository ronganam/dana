package io.github.ronganam.dana.protocol

import kotlinx.serialization.Serializable

/**
 * What a chat on the watch starts from (server `@addon.context`): the [kind] and [id] of the thing it is about; the
 * watch shows [title] over it.
 */
@Serializable
data class WatchTalk(val kind: String = "", val id: String = "", val title: String = "")

/**
 * A big button of a [WatchMoment]. [text]: everything it sends or does, shown whole under [label]. [phone]: it only opens
 * this link on the phone (the way there, a page); else the phone does it ([WatchAnswer.MOMENT]).
 */
@Serializable
data class WatchMomentOption(val label: String = "", val text: String = "", val phone: String = "")

/**
 * [WearPaths.MOMENT]: something that is answered with one press (server docs/wrist.md): what happened, its [options], the
 * quiet [no] ("" when there is none: it is only closed) and a chat about it by voice ([talk]). The same [id] again takes
 * the place of the earlier one; [at] tells them apart, so a press on an older card never does what a newer one says.
 * [full]: it opens over the watch face at once; else a soft buzz and a notification that opens it. [buzz] false: it came
 * with another that buzzes. [until]: when it goes by itself (epoch ms, 0 when it doesn't). [WearPaths.MOMENT_DONE] only
 * needs [id].
 */
@Serializable
data class WatchMoment(
    val id: String = "",
    val kicker: String = "",
    val title: String = "",
    val text: String = "",
    val options: List<WatchMomentOption> = emptyList(),
    val no: String = "",
    val talk: WatchTalk? = null,
    val until: Long = 0,
    val full: Boolean = false,
    val buzz: Boolean = true,
    val at: Long = 0,
) {
    fun encode(): String = WearJson.encodeToString(serializer(), this)

    companion object {
        /** What a watch app that shows these announces (`wear/src/main/res/values/wear.xml`). */
        const val CAPABILITY = "dana_moment"

        fun decode(text: String): WatchMoment? = serializer().decodeOrNull(text)
    }
}
