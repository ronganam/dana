package io.github.ronganam.dana.car

import android.content.Context
import android.media.AudioAttributes
import android.media.AudioFocusRequest
import android.media.AudioManager
import android.os.Handler
import android.os.Looper
import android.speech.tts.TextToSpeech
import android.speech.tts.UtteranceProgressListener
import android.util.Log
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.first
import kotlinx.coroutines.flow.update
import kotlinx.coroutines.withTimeoutOrNull
import java.util.Locale

/**
 * Dana's voice in the car: TextToSpeech as the assistant (`USAGE_ASSISTANT`), sentences queued one after
 * another ([say]), each in the language it is written in ([CarWords.segments]). [drain] waits until all
 * of it was heard. Whoever speaks holds the audio focus ([CarTalk] for its whole turn). [shutdown] when done.
 */
class CarSpeaker(context: Context) {
    private sealed interface Voice {
        data object Starting : Voice
        data object Ready : Voice
        data object None : Voice
    }

    private val voice = MutableStateFlow<Voice>(Voice.Starting)
    /** Utterances queued and not heard yet, by id; [stop] forgets them. */
    private val pending = MutableStateFlow<Map<String, Int>>(emptyMap())
    /** Something queued was not said: whoever waits for it all to be heard must not take it as heard. */
    @Volatile private var failed = false
    private val early = mutableListOf<CarWords.Segment>()
    private var count = 0
    private var tts: TextToSpeech? = null

    init {
        tts = TextToSpeech(context.applicationContext) { status ->
            // Called on the main thread, like everything here.
            if (status != TextToSpeech.SUCCESS) {
                Log.w(TAG, "No text-to-speech engine ($status)")
                voice.value = Voice.None
                early.clear()
                pending.value = emptyMap()
            } else {
                tts?.setAudioAttributes(ATTRIBUTES)
                tts?.setOnUtteranceProgressListener(object : UtteranceProgressListener() {
                    override fun onStart(utteranceId: String?) {}
                    override fun onDone(utteranceId: String?) = over(utteranceId)
                    @Deprecated("Deprecated in Java")
                    override fun onError(utteranceId: String?) = lost(utteranceId)
                    override fun onError(utteranceId: String?, errorCode: Int) = lost(utteranceId)
                    override fun onStop(utteranceId: String?, interrupted: Boolean) = over(utteranceId)
                })
                voice.value = Voice.Ready
                pending.update { it - EARLY }
                early.toList().also { early.clear() }.forEach(::queue)
            }
        }
    }

    /** Queue [text] after what is being said. */
    fun say(text: String, exact: Boolean = false) {
        val segments = CarWords.segments(text, exact)
        if (segments.isEmpty()) return
        if (pending.value.isEmpty()) failed = false
        when (voice.value) {
            Voice.None -> Unit
            Voice.Starting -> { early += segments; pending.update { it + (EARLY to segments.sumOf { s -> s.text.length }) } }
            Voice.Ready -> segments.forEach(::queue)
        }
    }

    /** True once everything queued was said; false when there is no voice, or it was stopped or got stuck. */
    suspend fun drain(): Boolean {
        val limit = 15_000L + pending.value.values.sum() * 150L
        val done = withTimeoutOrNull(limit) { pending.first { it.isEmpty() } } != null
        return done && !failed && voice.value == Voice.Ready
    }

    fun stop() {
        early.clear()
        pending.value = emptyMap()
        tts?.stop()
    }

    fun shutdown() {
        stop()
        tts?.shutdown()
        tts = null
        voice.value = Voice.None
    }

    private fun queue(s: CarWords.Segment) {
        val engine = tts ?: return
        val wanted = if (s.tag.isEmpty()) Locale.getDefault() else Locale.forLanguageTag(s.tag)
        if (engine.setLanguage(wanted) < TextToSpeech.LANG_AVAILABLE) engine.setLanguage(Locale.getDefault())
        // One utterance has a length limit, far above a car sentence but not above everything.
        s.text.chunked(TextToSpeech.getMaxSpeechInputLength() - 1).forEach { part ->
            val id = "dana_car_${count++}"
            pending.update { it + (id to part.length) }
            if (engine.speak(part, TextToSpeech.QUEUE_ADD, null, id) != TextToSpeech.SUCCESS) lost(id)
        }
    }

    private fun over(id: String?) { if (id != null) pending.update { it - id } }

    private fun lost(id: String?) {
        Log.w(TAG, "Not said: $id")
        failed = true
        over(id)
    }

    companion object {
        private const val TAG = "CarSpeaker"
        private const val EARLY = "early"

        val ATTRIBUTES: AudioAttributes = AudioAttributes.Builder()
            .setUsage(AudioAttributes.USAGE_ASSISTANT)
            .setContentType(AudioAttributes.CONTENT_TYPE_SPEECH)
            .build()

        /** Say [text] once over lowered music; not over a talk with Dana or a phone call. True when all of it was heard. */
        suspend fun once(context: Context, text: String): Boolean {
            if (CarPresence.talking) return false
            val audio = context.getSystemService(AudioManager::class.java)
            val speaker = CarSpeaker(context)
            // The user starts talking to Dana, or a call comes in: the card is enough.
            val focus = AudioFocusRequest.Builder(AudioManager.AUDIOFOCUS_GAIN_TRANSIENT_MAY_DUCK).setAudioAttributes(ATTRIBUTES)
                .setOnAudioFocusChangeListener({ change -> if (change < 0) speaker.stop() }, Handler(Looper.getMainLooper())).build()
            if (audio.requestAudioFocus(focus) != AudioManager.AUDIOFOCUS_REQUEST_GRANTED) { speaker.shutdown(); return false }
            return try {
                speaker.say(text)
                speaker.drain()
            } finally {
                speaker.shutdown()
                audio.abandonAudioFocusRequest(focus)
            }
        }
    }
}
