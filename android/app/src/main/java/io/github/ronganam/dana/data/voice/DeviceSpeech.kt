package io.github.ronganam.dana.data.voice

import io.github.ronganam.dana.data.network.Me
import io.github.ronganam.dana.data.network.ServerConfig
import android.content.Context
import android.content.Intent
import android.os.Build
import android.os.Bundle
import android.os.Handler
import android.os.Looper
import android.os.SystemClock
import android.speech.RecognitionListener
import android.speech.RecognizerIntent
import android.speech.SpeechRecognizer
import android.util.Log
import java.util.Locale

/**
 * Push-to-talk transcription with the phone's own speech recognizer (often
 * "Speech Services by Google"), for a server that gives no live words or when
 * the user chose it ([isEnabled]). Words stream back while the user
 * is still talking and the recognizer detects the end of speech itself, so the
 * reply can start without the server-side transcription round trip.
 *
 * It listens in the user's languages (`/api/me`, the first one the main
 * language; the phone's locale when they have none: [SpeechLocales]) and
 * recognises online (Google has no offline model for many languages, Hebrew
 * among them), switching between them so mixed sentences come out right.
 *
 * Must be created and driven on the main thread. One instance per utterance.
 */
class DeviceSpeech(
    private val context: Context,
    private val listener: Listener
) {
    interface Listener {
        /** The recognizer has the mic: words from now on are heard. */
        fun onReady() {}
        /** The mic's loudness, 0..1, a few times a second (for the level shown while listening). */
        fun onLevel(level: Float) {}
        fun onPartial(text: String)
        /** The utterance ended; [text] may be empty when nothing was understood. */
        fun onFinal(text: String)
        /**
         * Recognition failed. [heardSomething] is false when the failure came
         * before any words, so the caller can retry another way without the
         * user having to repeat themselves.
         */
        fun onError(code: Int, heardSomething: Boolean)
    }

    private var recognizer: SpeechRecognizer? = null
    private var lastPartial = ""
    private var heardSpeech = false
    private var done = false
    /** The user holds the button: none of Dana's own ends apply (the recognizer may still end it itself). */
    var held = false

    /**
     * Dana's own end of the utterance, on top of the recognizer's: Google's
     * endpointing keeps listening in a noisy room or with media playing, and
     * sometimes never sends its result after the end of speech. All on the
     * main thread ([handler]); times from [SystemClock.uptimeMillis].
     */
    private val handler = Handler(Looper.getMainLooper())
    private var startedAt = 0L
    private var lastWordsAt = 0L
    private var stopAskedAt = 0L
    private val watchdog = object : Runnable {
        override fun run() {
            if (done) return
            val now = SystemClock.uptimeMillis()
            when {
                // Asked to stop (by the user, the end of speech or a timer) and no result yet: keep the words shown.
                stopAskedAt > 0 && now - stopAskedAt > FINAL_WAIT_MS -> {
                    finish { listener.onFinal(lastPartial) }
                    return
                }
                stopAskedAt > 0 || held -> Unit
                // Words came, then nothing new for a while: the sentence is over.
                lastPartial.isNotBlank() && now - lastWordsAt > WORDS_SILENCE_MS -> requestStop()
                // Nothing said at all.
                lastPartial.isBlank() && !heardSpeech && now - startedAt > NO_SPEECH_MS -> {
                    finish { listener.onFinal("") }
                    return
                }
                // Sound but no words for long (noise, another voice): end it.
                lastPartial.isBlank() && now - startedAt > NO_WORDS_MS -> requestStop()
                now - startedAt > MAX_UTTERANCE_MS -> requestStop()
            }
            handler.postDelayed(this, TICK_MS)
        }
    }

    private fun requestStop() {
        if (done || stopAskedAt > 0) return
        stopAskedAt = SystemClock.uptimeMillis()
        try {
            recognizer?.stopListening()
        } catch (e: Exception) {
            Log.w(TAG, "stopListening failed", e)
        }
    }

    fun start() {
        val r = SpeechRecognizer.createSpeechRecognizer(context)
        recognizer = r
        startedAt = SystemClock.uptimeMillis()
        r.setRecognitionListener(object : RecognitionListener {
            override fun onReadyForSpeech(params: Bundle?) {
                // The no-speech clock starts when words can be heard.
                startedAt = SystemClock.uptimeMillis()
                listener.onReady()
            }
            override fun onBeginningOfSpeech() { heardSpeech = true }
            // Google reports roughly -2 (silence) to 10 (loud speech) dB.
            override fun onRmsChanged(rmsdB: Float) = listener.onLevel(((rmsdB + 2f) / 12f).coerceIn(0f, 1f))
            override fun onBufferReceived(buffer: ByteArray?) {}
            // The result should follow; the watchdog keeps the words if it doesn't.
            override fun onEndOfSpeech() {
                if (stopAskedAt == 0L) stopAskedAt = SystemClock.uptimeMillis()
            }
            override fun onEvent(eventType: Int, params: Bundle?) {}

            override fun onPartialResults(partialResults: Bundle?) {
                val text = partialResults.firstResult()
                if (text.isNotBlank() && text != lastPartial) {
                    lastPartial = text
                    lastWordsAt = SystemClock.uptimeMillis()
                    listener.onPartial(text)
                }
            }

            override fun onResults(results: Bundle?) {
                finish { listener.onFinal(results.firstResult().ifBlank { lastPartial }) }
            }

            override fun onError(error: Int) {
                Log.w(TAG, "Recognizer error $error (heard=${lastPartial.isNotEmpty()})")
                finish {
                    when {
                        // Words already reached the screen: keep them rather than fail.
                        lastPartial.isNotBlank() -> listener.onFinal(lastPartial)
                        error == SpeechRecognizer.ERROR_NO_MATCH ||
                            error == SpeechRecognizer.ERROR_SPEECH_TIMEOUT -> listener.onFinal("")
                        else -> listener.onError(error, heardSpeech)
                    }
                }
            }
        })
        r.startListening(buildIntent())
        handler.postDelayed(watchdog, TICK_MS)
    }

    /** The user tapped stop: end the utterance now; the final result follows (or the words so far, [FINAL_WAIT_MS] later). */
    fun stop() = requestStop()

    /** The recognizer heard someone start speaking (words or not). */
    val heardSound: Boolean get() = heardSpeech

    /** Words recognised so far (used if the final result never arrives). */
    val partialText: String get() = lastPartial

    /** Drop the utterance without delivering anything. */
    fun cancel() {
        done = true
        release()
    }

    private inline fun finish(deliver: () -> Unit) {
        if (done) return
        done = true
        release()
        deliver()
    }

    private fun release() {
        handler.removeCallbacks(watchdog)
        val r = recognizer ?: return
        recognizer = null
        try {
            r.cancel()
            r.destroy()
        } catch (e: Exception) {
            Log.w(TAG, "Error releasing recognizer", e)
        }
    }

    private fun buildIntent() = Intent(RecognizerIntent.ACTION_RECOGNIZE_SPEECH).apply {
        val languages = ArrayList(SpeechLocales.forRecognizer(Me.cached(context)?.languages.orEmpty(), Locale.getDefault()))
        putExtra(RecognizerIntent.EXTRA_LANGUAGE_MODEL, RecognizerIntent.LANGUAGE_MODEL_FREE_FORM)
        putExtra(RecognizerIntent.EXTRA_LANGUAGE, languages.first())
        putExtra(RecognizerIntent.EXTRA_PARTIAL_RESULTS, true)
        putExtra(RecognizerIntent.EXTRA_PREFER_OFFLINE, false)
        putExtra(RecognizerIntent.EXTRA_MAX_RESULTS, 1)
        putExtra(RecognizerIntent.EXTRA_CALLING_PACKAGE, context.packageName)
        // Hints only (many recognizers ignore them); the watchdog enforces its own limits.
        putExtra(RecognizerIntent.EXTRA_SPEECH_INPUT_COMPLETE_SILENCE_LENGTH_MILLIS, 1_500L)
        putExtra(RecognizerIntent.EXTRA_SPEECH_INPUT_POSSIBLY_COMPLETE_SILENCE_LENGTH_MILLIS, 1_200L)
        if (languages.size > 1 && Build.VERSION.SDK_INT >= Build.VERSION_CODES.UPSIDE_DOWN_CAKE) {
            putExtra(RecognizerIntent.EXTRA_ENABLE_LANGUAGE_DETECTION, true)
            putExtra(RecognizerIntent.EXTRA_LANGUAGE_DETECTION_ALLOWED_LANGUAGES, languages)
            putExtra(RecognizerIntent.EXTRA_ENABLE_LANGUAGE_SWITCH, RecognizerIntent.LANGUAGE_SWITCH_BALANCED)
            putExtra(RecognizerIntent.EXTRA_LANGUAGE_SWITCH_ALLOWED_LANGUAGES, languages)
        }
    }

    companion object {
        private const val TAG = "DeviceSpeech"
        /** The user's own choice (Settings, Assistant & voice); unset, [byDefault] decides. */
        const val PREF_KEY = "speech_on_phone"
        /** The switch before it: off meant "the server transcribes". */
        private const val OLD_PREF_KEY = "live_transcription"

        private const val TICK_MS = 200L
        /** No new words this long after the last ones: the utterance is over. */
        private const val WORDS_SILENCE_MS = 1_800L
        /** Nothing heard this long after the mic opened: give up quietly. */
        private const val NO_SPEECH_MS = 6_000L
        /** Sound but no words this long: stop and take what the recognizer has. */
        private const val NO_WORDS_MS = 12_000L
        private const val MAX_UTTERANCE_MS = 45_000L
        /** After asking to stop, how long the result may take before the words so far are used. */
        private const val FINAL_WAIT_MS = 2_000L

        /** Errors worth one retry with a fresh recognizer before falling back (the last one was still releasing). */
        val RETRY_ERRORS = setOf(SpeechRecognizer.ERROR_RECOGNIZER_BUSY, SpeechRecognizer.ERROR_CLIENT)

        /**
         * Errors that mean "this recognizer can't serve us right now" (no
         * network, service busy, language missing). When they happen before any
         * words, the caller falls back to server-side transcription.
         */
        val FALLBACK_ERRORS = setOf(
            SpeechRecognizer.ERROR_NETWORK_TIMEOUT,
            SpeechRecognizer.ERROR_NETWORK,
            SpeechRecognizer.ERROR_AUDIO,
            SpeechRecognizer.ERROR_SERVER,
            SpeechRecognizer.ERROR_CLIENT,
            SpeechRecognizer.ERROR_RECOGNIZER_BUSY,
            SpeechRecognizer.ERROR_TOO_MANY_REQUESTS,
            SpeechRecognizer.ERROR_SERVER_DISCONNECTED,
            SpeechRecognizer.ERROR_LANGUAGE_NOT_SUPPORTED,
            SpeechRecognizer.ERROR_LANGUAGE_UNAVAILABLE,
        )

        /**
         * Whether speech is recognised here instead of by the server. The kiosk and TV always
         * stream to the server, which transcribes far-field speech in the user's languages.
         */
        fun isEnabled(context: Context): Boolean {
            if (io.github.ronganam.dana.BuildConfig.KIOSK || io.github.ronganam.dana.BuildConfig.TV) return false
            val prefs = ServerConfig.prefs(context)
            return if (prefs.contains(PREF_KEY)) prefs.getBoolean(PREF_KEY, false)
            else byDefault(prefs.getBoolean(OLD_PREF_KEY, true), Me.cached(context)?.liveSpeech == true)
        }

        /**
         * The server's speech model is the better one (mixed languages, the user's own names), so it is
         * used as soon as it also shows the words live ([serverIsLive]); until then the phone's recognizer.
         */
        internal fun byDefault(oldSwitch: Boolean, serverIsLive: Boolean): Boolean = oldSwitch && !serverIsLive

        fun isAvailable(context: Context): Boolean = SpeechRecognizer.isRecognitionAvailable(context)

        private fun Bundle?.firstResult(): String =
            this?.getStringArrayList(SpeechRecognizer.RESULTS_RECOGNITION)?.firstOrNull()?.trim().orEmpty()
    }
}
