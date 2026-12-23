package io.github.ronganam.dana.ui.viewmodels

import android.content.Context
import android.media.AudioAttributes
import android.media.AudioFocusRequest
import android.media.AudioManager
import io.github.ronganam.dana.data.voice.VoiceInput

/**
 * Music and videos on this device pause while the mic is open for a request,
 * and go on after it. Not with a [VoiceInput.source]: the wall tablet and the
 * TV hold the audio focus for their whole conversation.
 */
internal class QuietWhileListening(private val context: Context) {
    private var request: AudioFocusRequest? = null
    private val audio: AudioManager? get() = context.getSystemService(Context.AUDIO_SERVICE) as? AudioManager

    @Synchronized
    fun begin() {
        if (request != null || VoiceInput.source != null) return
        val manager = audio ?: return
        val asked = AudioFocusRequest.Builder(AudioManager.AUDIOFOCUS_GAIN_TRANSIENT_EXCLUSIVE)
            .setAudioAttributes(
                AudioAttributes.Builder().setUsage(AudioAttributes.USAGE_ASSISTANT)
                    .setContentType(AudioAttributes.CONTENT_TYPE_SPEECH).build()
            )
            .setOnAudioFocusChangeListener { }
            .build()
        manager.requestAudioFocus(asked)
        request = asked
    }

    @Synchronized
    fun end() {
        request?.let { audio?.abandonAudioFocusRequest(it) }
        request = null
    }
}
