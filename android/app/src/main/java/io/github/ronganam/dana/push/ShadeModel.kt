package io.github.ronganam.dana.push

import io.github.ronganam.dana.data.network.ApiJson
import io.github.ronganam.dana.data.network.LenientList
import io.github.ronganam.dana.data.network.TextList
import io.github.ronganam.dana.data.network.long
import io.github.ronganam.dana.data.network.text
import kotlinx.serialization.Serializable
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonObject
import java.time.OffsetDateTime

/**
 * What the user's notifications should be (server docs/shade.md): the `shade` event and `GET /api/shade`. [needs] is the
 * one list of what needs the user, the same on the day, the watch and here; [count] its length; [more] the keys of those
 * that did not fit in it; [partial]: some of it could not be read, so what is missing is not settled; [news] what the user
 * wanted to hear and has not seen yet, each a quiet notification.
 */
@Serializable
data class ShadeState(
    val at: String = "",
    val count: Int = 0,
    val needs: LenientList<ShadeNeed> = emptyList(),
    val more: TextList = emptyList(),
    val partial: Boolean = false,
    val news: LenientList<ShadeNews> = emptyList(),
) {
    val atMs: Long get() = millis(at)

    companion object {
        fun from(data: JsonObject): ShadeState? = runCatching { ApiJson.decodeFromJsonElement(serializer(), data) }.getOrNull()

        /** An ISO time as epoch milliseconds; 0 when it is none. */
        fun millis(iso: String?): Long = iso?.let { runCatching { OffsetDateTime.parse(it).toInstant().toEpochMilli() }.getOrNull() } ?: 0L
    }
}

/**
 * One thing that needs the user. [key] names it everywhere; [title] says what to do. [tag]: the tag its push had; [rev]
 * counts how often it was told. [elsewhere]: another app's own notification is there for it. [live]: it is one of the
 * live activities, which draw it themselves.
 */
@Serializable
data class ShadeNeed(
    val key: String = "",
    /** Its card on the Day. */
    val card: String = "",
    val live: String = "",
    val title: String = "",
    val text: String = "",
    val open: String = "",
    val tag: String = "",
    val rev: Int = 0,
    val answer: JsonObject? = null,
    val phone: String = "",
    val elsewhere: Boolean = false,
    val acts: LenientList<ShadeAct> = emptyList(),
) {
    /** The tag its notification has ([Shade.need]). */
    val slot: String get() = tag.ifBlank { key }

    /** Where a tap goes: the place it names, else its card on the Day. */
    val place: String get() = open.takeIf { it.isNotBlank() && it != "/" } ?: ("/now/" + card.ifBlank { key })

    /** What its notification shows, as one short mark: another one means it is drawn again. */
    val look: String get() = listOf(title, text, answer?.toString().orEmpty(), phone, acts.joinToString { it.label + it.id }).joinToString("\n").hashCode().toString(16)
}

/** A button that settles a need (`POST /api/now/act`). The [id] of a note's says which telling it answers (`note:<id>@<rev>`). */
@Serializable
data class ShadeAct(val id: String = "", val action: String = "", val label: String = "")

/** One quiet notification: what a watch found, how a browser task went. [rev] counts how often it was told, [open] is what it is about. */
@Serializable
data class ShadeNews(val id: String = "", val rev: Int = 0, val at: String = "", val title: String = "", val text: String = "", val open: String = "")

/** Where a push says it belongs. */
enum class Lane {
    /** It asks for the user: a sound, and it stays until it is handled. */
    NEED,
    /** Nothing to do: the state draws it when it is worth a quiet notification ([ShadeNews]), the push never does. */
    KNOW,
    /** The server names none (an older one, or a code to type in): shown as it comes. */
    NONE;

    companion object {
        fun of(data: JsonObject): Lane = when (data.text("lane")) {
            "need" -> NEED
            "know", "off" -> KNOW
            else -> NONE
        }
    }
}

/**
 * What needs the user, as a push names it: its [key] in [ShadeState.needs], when the server said it ([at], epoch ms) and,
 * for a note, which telling of it this is ([rev]; 0: not said).
 */
data class NeedRef(val key: String, val at: Long, val rev: Int = 0) {
    /** The [key] as its buttons send it. */
    val act: String get() = if (rev > 0) "$key@$rev" else key

    companion object {
        fun from(data: JsonObject, at: Long): NeedRef? =
            data.text("need")?.takeIf { it.isNotBlank() && Lane.of(data) == Lane.NEED }?.let { NeedRef(it, at, data.long("rev")?.toInt() ?: 0) }
    }
}

/** The rules that make the shade match the server's list (no Android in here). */
object ShadePlan {
    /** A notification on the phone that is about a need. */
    data class Active(val key: String, val at: Long, val tag: String?, val id: Int)

    /** What to do: take [cancel] away, draw [post] without a sound; [shown] is what to remember. */
    data class Steps(val cancel: List<Active>, val post: List<ShadeNeed>, val shown: Map<String, String>)

    /** Remembered for a need whose push was shown before its [ShadeNeed.rev] was known. */
    const val JUST = "?"

    /**
     * [shown]: the needs the user has had in the shade, by key, as [stamp]s: one they swiped away stays away until it is
     * told again. [draw] false (the app is open and shows the same list): nothing new is drawn now.
     */
    fun of(state: ShadeState, active: List<Active>, shown: Map<String, String>, draw: Boolean): Steps {
        val listed = state.needs.filter { it.key.isNotEmpty() }.associateBy { it.key }
        // One told after this list was made is not in it yet: it stays. A live activity goes by its own event.
        val gone = { key: String -> key !in listed && key !in state.more && !state.partial }
        val cancel = active.filter { gone(it.key) && it.at < state.atMs && !it.key.startsWith(LIVE) }
        val there = active.associateBy { it.key }
        val remembered = mutableMapOf<String, String>()
        val post = mutableListOf<ShadeNeed>()
        for (n in listed.values) {
            val was = shown[n.key]
            when {
                n.key.startsWith(LIVE) -> Unit
                // It says something else now (an answer is ready, a time moved): drawn again in its place, without a sound.
                n.key in there -> {
                    remembered[n.key] = stamp(n)
                    if (was != null && was != JUST && was != stamp(n) && there[n.key]?.tag == n.slot) post += n
                }
                was == JUST -> remembered[n.key] = stamp(n)
                // The other app's own is there: when the user swipes that one away, this is no news either.
                n.elsewhere -> remembered[n.key] = stamp(n)
                was != null && was.substringBefore('#') == n.rev.toString() -> remembered[n.key] = was
                draw -> { post += n; remembered[n.key] = stamp(n) }
                was != null -> remembered[n.key] = was
            }
        }
        // What was told after the list keeps its mark, and what the list only names.
        (active - cancel.toSet()).filter { it.key !in listed }.forEach { a -> shown[a.key]?.let { remembered[a.key] = it } }
        shown.forEach { (key, was) -> if (key !in listed && !gone(key)) remembered[key] = was }
        return Steps(cancel, post, remembered)
    }

    /** The quiet ones to take away, to draw, and to remember ([shown]: id → the telling the user had). */
    data class NewsSteps(val cancel: List<String>, val post: List<ShadeNews>, val shown: Map<String, Int>)

    /** [there]: the ids in the shade now. One that was swiped away, or drawn before, comes back only when it is told again. */
    fun news(list: List<ShadeNews>, there: Set<String>, shown: Map<String, Int>, draw: Boolean): NewsSteps {
        val listed = list.filter { it.id.isNotEmpty() && it.title.isNotBlank() }
        val ids = listed.map { it.id }.toSet()
        val post = if (draw) listed.filter { shown[it.id] != it.rev } else emptyList()
        return NewsSteps((there - ids).toList(), post, shown.filterKeys { it in ids } + post.associate { it.id to it.rev })
    }

    /** Which telling, and what it looks like: only a new telling brings back one that was swiped away. */
    private fun stamp(n: ShadeNeed): String = "${n.rev}#${n.look}"

    const val LIVE = "live:"

    /**
     * The notifications of one `notify` event: the event itself, or each of its `items` (several things told at once)
     * that asks for the user.
     */
    fun messages(data: JsonObject): List<JsonObject> {
        val items = (data["items"] as? JsonArray)?.filterIsInstance<JsonObject>()
        return items?.filter { Lane.of(it) == Lane.NEED } ?: listOf(data).filter { Lane.of(it) != Lane.KNOW }
    }
}
