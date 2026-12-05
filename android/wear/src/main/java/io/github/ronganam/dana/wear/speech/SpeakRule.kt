package io.github.ronganam.dana.wear.speech

/**
 * When the watch reads a reply aloud and when it offers the phone instead
 * (tested by `SpeakRuleTest`). Spoken: the owner spoke the request, the
 * setting is on, the watch isn't silenced (ringer not normal, Do Not
 * Disturb, no speaker) and the reply is short ([MAX_WORDS]). Longer replies
 * get "Open on phone".
 */
object SpeakRule {
    const val MAX_WORDS = 25

    /** The reply as words to say: Markdown marks, links' targets and code fences dropped. */
    fun plain(text: String): String = text
        .replace(Regex("```[\\s\\S]*?```"), " ")
        .replace(Regex("!?\\[([^\\]]*)]\\([^)]*\\)"), "$1")
        .replace(Regex("(?m)^\\s{0,3}(#{1,6}|>|[-*+]|\\d+[.)])\\s+"), "")
        .replace(Regex("[*_`~|]"), "")
        .replace(Regex("\\s+"), " ")
        .trim()

    fun words(text: String): Int = plain(text).split(' ').count { it.isNotBlank() }

    /** Whether to read [reply] aloud. */
    fun shouldSpeak(enabled: Boolean, spoken: Boolean, silenced: Boolean, reply: String): Boolean =
        enabled && spoken && !silenced && words(reply) in 1..MAX_WORDS

    /** Whether [reply] is better read on the phone: longer than a spoken reply, or cut to fit the watch. */
    fun isLong(reply: String): Boolean = words(reply) > MAX_WORDS || reply.trimEnd().endsWith("…")

    /** The language to speak [text] in: `he` when it is mostly Hebrew, else null (the watch's own). */
    fun languageOf(text: String): String? {
        var hebrew = 0
        var latin = 0
        for (c in text) {
            when {
                c in '֐'..'׿' -> hebrew++
                c.isLetter() && c.code < 0x250 -> latin++
            }
        }
        return if (hebrew > latin) "he" else null
    }
}
