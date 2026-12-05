package io.github.ronganam.dana.car

import android.content.Context
import android.media.AudioAttributes
import android.media.AudioFocusRequest
import android.media.AudioManager
import android.speech.tts.TextToSpeech
import android.speech.tts.UtteranceProgressListener
import android.util.Log
import java.util.Locale

/**
 * Dana's answer read aloud in the car: TextToSpeech as the assistant (`USAGE_ASSISTANT`), with
 * transient audio focus (music ducks, then comes back). One per Ask screen; [shutdown] with it.
 */
class CarSpeaker(context: Context) {
    private val audio = context.getSystemService(AudioManager::class.java)
    private val attributes = AudioAttributes.Builder()
        .setUsage(AudioAttributes.USAGE_ASSISTANT)
        .setContentType(AudioAttributes.CONTENT_TYPE_SPEECH)
        .build()
    private val focus = AudioFocusRequest.Builder(AudioManager.AUDIOFOCUS_GAIN_TRANSIENT_MAY_DUCK)
        .setAudioAttributes(attributes)
        .build()
    @Volatile private var ready = false
    @Volatile private var waiting: String? = null
    private val tts: TextToSpeech = TextToSpeech(context.applicationContext) { status ->
        ready = status == TextToSpeech.SUCCESS
        if (!ready) Log.w(TAG, "No text-to-speech engine ($status)")
        waiting?.let { waiting = null; speak(it) }
    }

    init {
        tts.setAudioAttributes(attributes)
        tts.setOnUtteranceProgressListener(object : UtteranceProgressListener() {
            override fun onStart(utteranceId: String?) {}
            override fun onDone(utteranceId: String?) { release() }
            @Deprecated("Deprecated in Java")
            override fun onError(utteranceId: String?) { release() }
            override fun onError(utteranceId: String?, errorCode: Int) { release() }
        })
    }

    fun speak(text: String) {
        val said = spoken(text).ifBlank { return }
        if (!ready) { waiting = said; return }
        tts.language = if (said.any { it in '֐'..'׿' }) Locale.forLanguageTag("he-IL") else Locale.getDefault()
        audio.requestAudioFocus(focus)
        tts.speak(said, TextToSpeech.QUEUE_FLUSH, null, UTTERANCE)
    }

    fun stop() {
        waiting = null
        tts.stop()
        release()
    }

    fun shutdown() {
        stop()
        tts.shutdown()
    }

    private fun release() {
        audio.abandonAudioFocusRequest(focus)
    }

    companion object {
        private const val TAG = "CarSpeaker"
        private const val UTTERANCE = "dana_car"

        /** [text] as it should sound: Markdown marks and link targets dropped. */
        fun spoken(text: String): String = text
            .replace(Regex("\\[([^\\]]*)]\\([^)]*\\)"), "$1")
            .replace(Regex("https?://\\S+"), "")
            .replace(Regex("[*_#`>]+"), "")
            .replace(Regex("\\s+"), " ")
            .trim()
    }
}
