package io.github.ronganam.dana.protocol

import kotlinx.serialization.SerialName
import kotlinx.serialization.Serializable
import kotlinx.serialization.builtins.ListSerializer

/**
 * What is live and what waits for the owner, as the watch gets it inside the
 * snapshot ([DanaSnapshot.live], [DanaSnapshot.approvals]): the phone fills it
 * from the server's live activities (`/api/live` and the `live` push) and the
 * approvals of Now (`/api/now`). The watch answers on [WearPaths.WAITING_ACTION]
 * ([WatchAnswer]); the phone answers on its response path ([WatchAnswerReply]).
 * Times are epoch milliseconds, 0 when there is none.
 */

/** A button of a live activity: [kind] `server` (the add-on's action [id]) or `stop`. */
@Serializable
data class WatchLiveAction(val id: String = "", val label: String = "", val kind: String = "server")

/**
 * A running live activity (a train, a coding-agent session), already with its
 * selected choice applied. [needsYou]: it asks the owner for an answer (a
 * coding agent's permission prompt: its [subtitle] is exactly what is asked,
 * its [actions] the answers it takes).
 */
@Serializable
data class WatchLive(
    val id: String = "",
    val title: String = "",
    val subtitle: String = "",
    val context: String = "",
    val source: String = "",
    val icon: String = "",
    val tone: String = "neutral",
    @SerialName("countdown_to") val countdownTo: Long = 0,
    @SerialName("countdown_label") val countdownLabel: String = "",
    val since: Long = 0,
    @SerialName("ends_at") val endsAt: Long = 0,
    @SerialName("needs_you") val needsYou: Boolean = false,
    val actions: List<WatchLiveAction> = emptyList(),
) {
    /** Still running at [nowMs]: no end time, or one still ahead. */
    fun runningAt(nowMs: Long): Boolean = endsAt == 0L || endsAt > nowMs

    companion object {
        /**
         * The order the watch shows them in: the ones that need the owner, then
         * the nearest countdown still ahead, then the rest as they came (the
         * server's newest-updated first).
         */
        fun rank(items: List<WatchLive>, nowMs: Long): List<WatchLive> =
            items.withIndex().sortedWith(
                compareBy<IndexedValue<WatchLive>>(
                    { if (it.value.needsYou) 0 else 1 },
                    { it.value.countdownTo.takeIf { to -> to > nowMs } ?: Long.MAX_VALUE },
                    { it.index },
                )
            ).map { it.value }
    }
}

/**
 * A run waiting for the owner's approval (Now's `approval` card): [id] is the
 * Now item (`approval:<session id>`), [callId] the waiting call, [title] the
 * action in words, [detail] exactly what it will do (the message, the
 * details). [cut]: [detail] was too long to show in full, so the watch offers
 * only the no (approve it where it can be read).
 */
@Serializable
data class WatchApproval(
    val id: String = "",
    @SerialName("session_id") val sessionId: String = "",
    @SerialName("call_id") val callId: String = "",
    val title: String = "",
    val detail: String = "",
    val why: String = "",
    val cut: Boolean = false,
    /** The card's buttons in words: the outcome verb ("Send") and the no ("Don't send"); empty from an older phone. */
    val yes: String = "",
    val no: String = "",
    /**
     * The connected app that asks ("Claude"; "" for Dana's own): approved only on its card on the
     * phone, never on the watch (server docs/connector.md, "Approve only on the card"). Such an
     * approval also comes [cut], so a watch from before this field offers only the no too.
     */
    val asker: String = "",
) {
    fun encode(): String = WearJson.encodeToString(serializer(), this)

    companion object {
        fun decode(text: String): WatchApproval? = serializer().decodeOrNull(text)
    }
}

/**
 * One thing of the day line (server docs/day.md), in the order the watch says them: what is
 * happening, what asks (a late reminder), what is ahead. [at] is its time in words ("17:30",
 * "about 18:30", "" for one without); [until] the moment it stops being shown (the day's end when
 * nothing else says).
 */
@Serializable
data class WatchPoint(
    val title: String = "",
    val at: String = "",
    val kind: String = "",
    /** It waits for the owner: shown warm. */
    val asks: Boolean = false,
    val until: Long = 0,
) {
    fun shownAt(nowMs: Long): Boolean = title.isNotBlank() && (until == 0L || nowMs < until)
}

/** A button that settles a need: the phone sends [action] for [id] (`POST /api/now/act`). */
@Serializable
data class WatchNeedAct(val id: String = "", val action: String = "", val label: String = "")

/** An answer Dana prepared, whole: "Yes", "Yes, see you there". */
@Serializable
data class WatchReply(val label: String = "", val text: String = "")

/**
 * One thing that needs the owner, from the server's one list (server docs/shade.md): [key] names it on every device.
 * An approval's key is its [WatchApproval.id]; a live activity's is `live:<id>`. [replies]: the prepared answers of
 * [madeAt], each sent with one press. [talk]: a chat about it can be started by voice.
 */
@Serializable
data class WatchNeed(
    val key: String = "",
    val title: String = "",
    val text: String = "",
    val acts: List<WatchNeedAct> = emptyList(),
    val replies: List<WatchReply> = emptyList(),
    @SerialName("made_at") val madeAt: String = "",
    val talk: WatchTalk? = null,
)

/**
 * Something Dana suggests (server docs/looks.md): [words] are everything its first step does, [button] the word on the
 * button that does it, exactly so. [cut]: [words] were too long to show whole, so the watch does not offer it.
 */
@Serializable
data class WatchIdea(
    val id: String = "",
    val title: String = "",
    val why: String = "",
    val words: String = "",
    val button: String = "",
    val step: Int = 0,
    val cut: Boolean = false,
)

/** The live part of the snapshot; [rev] changes exactly when what the watch shows of it changes. */
@Serializable
data class WatchLivePart(
    val live: List<WatchLive> = emptyList(),
    val approvals: List<WatchApproval> = emptyList(),
    /** Null until the phone has read the day. */
    val day: List<WatchPoint>? = null,
    /** Everything that needs the owner; null until the phone knows (or from an older server). */
    val needs: List<WatchNeed>? = null,
    /** What Dana suggests, best first. */
    val ideas: List<WatchIdea> = emptyList(),
) {
    val rev: String
        get() {
            val text = WearJson.encodeToString(ListSerializer(WatchLive.serializer()), live) +
                WearJson.encodeToString(ListSerializer(WatchApproval.serializer()), approvals) +
                WearJson.encodeToString(ListSerializer(WatchPoint.serializer()), day.orEmpty()) +
                needs?.let { WearJson.encodeToString(ListSerializer(WatchNeed.serializer()), it) }.orEmpty() +
                WearJson.encodeToString(ListSerializer(WatchIdea.serializer()), ideas)
            return Integer.toHexString(text.hashCode()) + ":" + text.length
        }

    fun encode(): String = WearJson.encodeToString(serializer(), this)

    companion object {
        /** At most this many live activities and approvals go to the watch. */
        const val MAX_LIVE = 4
        const val MAX_APPROVALS = 3
        /** At most this many points of the day. */
        const val MAX_DAY = 6
        /** At most this many needs, each text at most [MAX_NEED_TEXT] long. */
        const val MAX_NEEDS = 20
        const val MAX_NEED_TEXT = 300
        /** At most this many ideas; a step longer than [MAX_IDEA_WORDS] is done on the phone. */
        const val MAX_IDEAS = 3
        const val MAX_IDEA_WORDS = 400

        /** The part in [text]; empty when there is none or it doesn't read. */
        fun decode(text: String?): WatchLivePart = text?.let { serializer().decodeOrNull(it) } ?: WatchLivePart()
    }
}

/**
 * [WearPaths.WAITING_ACTION]: the owner answered on the watch. [kind] `live`:
 * the live activity [id]'s action [action] (`stop` stops it); `approval`: the
 * Now item [id], [action] `approve` | `deny` for the call [callId]; `need`: a
 * [WatchNeedAct]'s [id] and [action], or [SEND]: the reply [step] of the need [id] made at [callId]; `idea`: the
 * [WatchIdea] [id], `do` (its [step]) | `later` (tomorrow morning) | `no`; `moment`: the [WatchMoment] [id] of
 * [callId] (its `at`), `option` (number [step]) | `no`. [ref] is
 * the watch's own id for the request, sent back with the answer.
 */
@Serializable
data class WatchAnswer(
    val kind: String = "",
    val id: String = "",
    val action: String = "",
    @SerialName("call_id") val callId: String = "",
    val ref: String = "",
    val step: Int = 0,
) {
    fun encode(): String = WearJson.encodeToString(serializer(), this)

    companion object {
        const val LIVE = "live"
        const val APPROVAL = "approval"
        const val NEED = "need"
        const val IDEA = "idea"
        const val MOMENT = "moment"
        /** The action that sends a prepared answer (the server's own name for it). */
        const val SEND = "send_draft"
        const val OPTION = "option"
        const val NO = "no"

        fun decode(text: String): WatchAnswer? = serializer().decodeOrNull(text)
    }
}

/** The phone's answer to a [WatchAnswer]: [error] is a sentence to show. */
@Serializable
data class WatchAnswerReply(val ok: Boolean = false, val error: String? = null, val ref: String = "") {
    fun encode(): String = WearJson.encodeToString(serializer(), this)

    companion object {
        fun decode(text: String): WatchAnswerReply? = serializer().decodeOrNull(text)
    }
}
