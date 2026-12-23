package io.github.ronganam.dana.wear.ui

/**
 * The user's own line while they talk: the words so far, growing in one bubble that becomes the
 * message once the whole utterance is transcribed.
 */
internal object HeardWords {
    const val ID = "heard-words"

    /** [list] with the words so far as its last line. */
    fun show(list: List<WearChatMessage>, words: String): List<WearChatMessage> =
        if (words.isBlank()) list else drop(list) + WearChatMessage(ID, words, isUser = true)

    /** [list] without the words: they became the message, or the turn was dropped. */
    fun drop(list: List<WearChatMessage>): List<WearChatMessage> = list.filter { it.id != ID }
}
