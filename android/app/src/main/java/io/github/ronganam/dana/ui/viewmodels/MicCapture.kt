package io.github.ronganam.dana.ui.viewmodels

import android.annotation.SuppressLint
import android.media.AudioFormat
import android.media.AudioRecord
import android.media.MediaRecorder
import android.util.Log
import io.github.ronganam.dana.data.voice.PcmStream
import io.github.ronganam.dana.data.voice.VoiceInput
import kotlinx.coroutines.currentCoroutineContext
import kotlinx.coroutines.isActive
import java.util.concurrent.atomic.AtomicBoolean

/**
 * The microphone for push-to-talk: 16 kHz mono PCM16 in 80 ms chunks (from
 * [VoiceInput.source] when set, else [AudioRecord]), with the end of speech
 * found by loudness ([VoiceInput] settings).
 */
internal class MicCapture(
    /** The phone's own microphone; tests pass a fake. */
    private val openMic: (() -> PcmStream)? = null,
    private val clock: () -> Long = System::currentTimeMillis
) {
    @Volatile private var pcmStream: PcmStream? = null

    /** Something louder than the room was said in this utterance. */
    @Volatile var heardSpeech = false
        private set

    /** Chunks loud enough to be a voice, whatever the room: a word said at once leaves no quiet to measure it against. */
    @Volatile private var loudChunks = 0
    val heardSound: Boolean get() = loudChunks >= 2

    fun reset() {
        heardSpeech = false
        loudChunks = 0
    }

    /**
     * Read chunks into [onChunk] while [keepGoing]; returns true when the
     * utterance ended by itself (silence after speech, nothing said, or
     * [VoiceInput.maxUtteranceMs]) and the caller stops it, false when stopped
     * otherwise. [onLevel] gets the loudness of each chunk as shown ([shownLevel]).
     *
     * With the phone's own microphone (no [VoiceInput.source]) the speech
     * threshold follows the room: a few times its noise floor, so a quiet
     * voice in a quiet room counts as speech and a noisy room still ends the
     * turn (a fixed threshold heard nothing at arm's length, or never stopped
     * over a running TV). A [VoiceInput.source] (the kiosk's wake-word mic)
     * sets its own [VoiceInput.silenceRms].
     *
     * [talking]: words are being understood right now. It keeps the turn open for a voice too quiet
     * for the phone's own microphone to count as speech; once the voice was loud enough its loudness
     * decides, so a TV or people talking behind the user don't hold the turn open.
     *
     * [held]: the user holds the button. Only letting go ends it: no pause does, nor [VoiceInput.maxUtteranceMs]
     * ([HELD_MAX_MS] stands for it).
     */
    @SuppressLint("MissingPermission")
    suspend fun capture(keepGoing: () -> Boolean, onChunk: (ByteArray) -> Unit, onLevel: (Float) -> Unit = {},
                        talking: () -> Boolean = { false }, held: () -> Boolean = { false }): Boolean {
        val custom = VoiceInput.source
        val stream = custom?.invoke() ?: openMic?.invoke() ?: openAudioRecordStream()
        val adaptive = custom == null
        pcmStream = stream
        try {
            val buffer = ByteArray(CHUNK_BYTES)
            val startedAt = clock()
            var lastSpokenTime = startedAt
            val maxSilenceDuration = VoiceInput.endOfSpeechMs
            // Speech starts after a run of loud frames, not one: a single loud frame
            // (a click, the chime's tail, boosted room noise on the TV) sent near-silence
            // to the server, and the transcriber made up a sentence from it.
            var loudRun = 0
            val floor = NoiseFloor()
            // The room-following threshold sits lower: one click must not count as speech.
            val startFrames = if (adaptive) maxOf(2, VoiceInput.speechStartFrames) else VoiceInput.speechStartFrames
            // Loudness of what was said so far: after speech, what is far quieter than the
            // voice (people talking across the room, a fan) no longer keeps the turn open.
            val speechLevels = ArrayList<Double>()

            while (currentCoroutineContext().isActive && keepGoing()) {
                val read = stream.read(buffer)
                if (read <= 0) {
                    if (pcmStream !== stream) break
                    continue
                }
                onChunk(buffer.copyOfRange(0, read))

                val rms = rms(buffer, read)
                val silenceThreshold = if (adaptive) floor.threshold() else VoiceInput.silenceRms
                floor.observe(rms, rms <= silenceThreshold)
                onLevel(shownLevel(rms, silenceThreshold))
                val now = clock()
                if (rms > MIN_THRESHOLD) loudChunks++
                val holding = held()
                if (now - startedAt > if (holding) HELD_MAX_MS else VoiceInput.maxUtteranceMs) {
                    Log.d(TAG, "Longest utterance reached, auto-stopping voice recording.")
                    return true
                }
                val endThreshold = if (heardSpeech && speechLevels.size >= 3) {
                    maxOf(silenceThreshold, median(speechLevels) * SPEECH_RELATIVE_END)
                } else silenceThreshold
                if (now < VoiceInput.speechGateUntil) {
                    lastSpokenTime = now
                } else if (rms > endThreshold) {
                    loudRun++
                    if (heardSpeech || loudRun >= startFrames) {
                        lastSpokenTime = now
                        heardSpeech = true
                        speechLevels += rms
                    }
                } else if (adaptive && speechLevels.size < 3 && talking()) {
                    loudRun = 0
                    lastSpokenTime = now
                    heardSpeech = true
                } else {
                    loudRun = 0
                    if (holding) lastSpokenTime = now
                    val limit = if (heardSpeech) maxSilenceDuration else VoiceInput.noSpeechTimeoutMs
                    if (now - lastSpokenTime > limit) {
                        Log.d(TAG, "Silence detected, auto-stopping voice recording (threshold ${silenceThreshold.toInt()}, end ${endThreshold.toInt()}).")
                        return true
                    }
                }
            }
            return false
        } finally {
            // Also covers a stop that raced ahead of `pcmStream = stream`.
            if (pcmStream === stream) pcmStream = null
            runCatching { stream.close() }
        }
    }

    /**
     * The room's noise floor: the quietest of the first chunks, then it follows
     * the quiet chunks (and drops at once to anything quieter). Speech is
     * [FLOOR_FACTOR] times louder, within [MIN_THRESHOLD]..[MAX_THRESHOLD];
     * until the first chunk it is the configured [VoiceInput.silenceRms].
     */
    internal class NoiseFloor {
        private var floor = -1.0
        private var seen = 0

        fun observe(rms: Double, quiet: Boolean) {
            seen++
            floor = when {
                floor < 0 -> rms
                seen <= WARMUP_CHUNKS -> minOf(floor, rms)
                rms < floor -> (floor + rms) / 2
                quiet -> floor * 0.9 + rms * 0.1
                else -> floor
            }
        }

        fun threshold(): Double =
            if (floor < 0) VoiceInput.silenceRms
            else (floor * FLOOR_FACTOR).coerceIn(MIN_THRESHOLD, MAX_THRESHOLD)

        private companion object {
            /** 240 ms. */
            const val WARMUP_CHUNKS = 3
        }
    }

    private fun median(values: List<Double>): Double {
        val sorted = values.sorted()
        return sorted[sorted.size / 2]
    }

    private fun rms(buffer: ByteArray, read: Int): Double {
        var sum = 0.0
        val shortsCount = read / 2
        for (i in 0 until shortsCount) {
            val low = buffer[i * 2].toInt() and 0xFF
            val high = buffer[i * 2 + 1].toInt()
            val sample = ((high shl 8) or low).toShort()
            sum += sample * sample
        }
        return if (shortsCount > 0) Math.sqrt(sum / shortsCount) else 0.0
    }

    @SuppressLint("MissingPermission")
    private fun openAudioRecordStream(): PcmStream {
        val channelConfig = AudioFormat.CHANNEL_IN_MONO
        val audioFormat = AudioFormat.ENCODING_PCM_16BIT
        val minBufferSize = AudioRecord.getMinBufferSize(SAMPLE_RATE, channelConfig, audioFormat)
        val recorder = AudioRecord(MediaRecorder.AudioSource.MIC, SAMPLE_RATE, channelConfig, audioFormat, maxOf(minBufferSize, MIC_BUFFER_BYTES))
        val stream = MicStream(read = { recorder.read(it, 0, it.size) }, stop = recorder::stop, free = recorder::release)
        try {
            recorder.startRecording()
        } catch (e: Exception) {
            stream.close()
            throw e
        }
        return stream
    }

    /** A microphone of its own: whoever closes it first, the turn that read it or [release], frees it, once. */
    internal class MicStream(private val read: (ByteArray) -> Int, private val stop: () -> Unit, private val free: () -> Unit) : PcmStream {
        private val closed = AtomicBoolean()
        override fun read(buffer: ByteArray): Int = read.invoke(buffer)
        override fun close() {
            if (!closed.compareAndSet(false, true)) return
            runCatching(stop).onFailure { Log.w(TAG, "Couldn't stop the microphone", it) }
            runCatching(free).onFailure { Log.e(TAG, "Couldn't free the microphone", it) }
        }
    }

    /** Stop and free the microphone (any thread). */
    fun release() {
        pcmStream?.let { stream ->
            pcmStream = null
            try { stream.close() } catch (e: Exception) { Log.w(TAG, "Error closing PCM stream", e) }
        }
    }

    companion object {
        private const val TAG = "MicCapture"
        const val SAMPLE_RATE = 16000
        /** 80 ms at 16 kHz PCM16. */
        private const val CHUNK_BYTES = 2560
        /** One second: a busy moment of the phone loses no words. */
        private const val MIC_BUFFER_BYTES = SAMPLE_RATE * 2
        /** The longest a held button records. */
        internal const val HELD_MAX_MS = 5 * 60_000L
        /**
         * Loudness to show, 0..1, by ear (decibels): 0 at half the speech threshold, so the room alone
         * stays flat, 1 at twelve times it, so a loud voice still looks louder than a normal one.
         */
        internal fun shownLevel(rms: Double, threshold: Double): Float =
            if (rms <= 0 || threshold <= 0) 0f
            else (Math.log(rms / (threshold * 0.5)) / Math.log(24.0)).toFloat().coerceIn(0f, 1f)
        internal const val FLOOR_FACTOR = 3.0
        internal const val MIN_THRESHOLD = 250.0
        internal const val MAX_THRESHOLD = 3000.0
        /** After speech, quieter than this share of the voice's median loudness (−16 dB) is silence. */
        internal const val SPEECH_RELATIVE_END = 0.15
    }
}
