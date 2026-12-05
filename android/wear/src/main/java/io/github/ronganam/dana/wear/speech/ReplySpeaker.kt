package io.github.ronganam.dana.wear.speech

import android.app.NotificationManager
import android.content.Context
import android.content.pm.PackageManager
import android.media.AudioAttributes
import android.media.AudioManager
import android.speech.tts.TextToSpeech
import android.util.Log
import java.util.Locale

/**
 * Reads short replies aloud on the watch ([SpeakRule] decides when). The
 * engine starts on the first [prepare] (when a spoken turn is sent, so it is
 * ready by the reply) and stops with [shutdown]; a reply that arrives before
 * it is ready waits for it. Nothing is said in a language the engine lacks.
 */
class ReplySpeaker(context: Context) : TextToSpeech.OnInitListener {
    private val app = context.applicationContext
    private var tts: TextToSpeech? = null
    private var ready = false
    private var waiting: String? = null

    fun prepare() {
        if (tts == null) tts = runCatching { TextToSpeech(app, this) }.onFailure { Log.w(TAG, "No text-to-speech", it) }.getOrNull()
    }

    /** Say [reply] (Markdown dropped), cutting off anything still being said. */
    fun speak(reply: String) {
        val text = SpeakRule.plain(reply)
        if (text.isBlank()) return
        prepare()
        if (ready) say(text) else waiting = text
    }

    /** Stop talking (the owner speaks again, the screen goes away). */
    fun stop() {
        waiting = null
        tts?.stop()
    }

    fun shutdown() {
        waiting = null
        ready = false
        tts?.shutdown()
        tts = null
    }

    override fun onInit(status: Int) {
        ready = status == TextToSpeech.SUCCESS
        if (!ready) Log.w(TAG, "Text-to-speech didn't start: $status")
        val text = waiting
        waiting = null
        if (ready && text != null) say(text)
    }

    private fun say(text: String) {
        val engine = tts ?: return
        val locale = SpeakRule.languageOf(text)?.let(Locale::forLanguageTag) ?: Locale.getDefault()
        if (engine.isLanguageAvailable(locale) < TextToSpeech.LANG_AVAILABLE) {
            Log.d(TAG, "No voice for $locale")
            return
        }
        engine.language = locale
        engine.setAudioAttributes(
            AudioAttributes.Builder()
                .setUsage(AudioAttributes.USAGE_ASSISTANT)
                .setContentType(AudioAttributes.CONTENT_TYPE_SPEECH)
                .build()
        )
        engine.speak(text, TextToSpeech.QUEUE_FLUSH, null, UTTERANCE)
    }

    companion object {
        private const val TAG = "ReplySpeaker"
        private const val UTTERANCE = "dana-reply"

        /** The watch should stay quiet: no speaker, the ringer silenced or on vibrate, or Do Not Disturb (any filter). */
        fun silenced(context: Context): Boolean {
            if (!context.packageManager.hasSystemFeature(PackageManager.FEATURE_AUDIO_OUTPUT)) return true
            val audio = context.getSystemService(AudioManager::class.java)
            if (audio != null && audio.ringerMode != AudioManager.RINGER_MODE_NORMAL) return true
            val nm = context.getSystemService(NotificationManager::class.java)
            val filter = nm?.currentInterruptionFilter ?: NotificationManager.INTERRUPTION_FILTER_UNKNOWN
            return filter != NotificationManager.INTERRUPTION_FILTER_ALL && filter != NotificationManager.INTERRUPTION_FILTER_UNKNOWN
        }
    }
}
