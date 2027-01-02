package io.github.ronganam.dana.wake

import io.github.ronganam.dana.data.models.ChatMessage

/**
 * The replies to read out loud: those to what was said on this [device] since
 * the assistant opened. The shared thread also brings what was asked and
 * answered on the phone or the watch, which the room should not hear.
 */
class RepliesHere(private val device: String, atOpening: List<ChatMessage>) {
    private var saidBefore = atOpening.count(::saidHere)

    /** No device: a conversation of this device alone. */
    private fun saidHere(m: ChatMessage) = m.isUser && (m.device.isEmpty() || m.device == device)

    /** The messages after the last thing said here, up to what another device said next. */
    fun of(messages: List<ChatMessage>): List<ChatMessage> {
        val said = messages.count(::saidHere)
        // The conversation was cleared, or begun anew.
        if (said < saidBefore) saidBefore = said
        if (said == saidBefore) return emptyList()
        return messages.drop(messages.indexOfLast(::saidHere) + 1).takeWhile { !it.isUser }
    }
}
