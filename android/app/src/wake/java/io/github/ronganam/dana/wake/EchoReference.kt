package io.github.ronganam.dana.wake

import android.annotation.SuppressLint
import android.app.AppOpsManager
import android.content.Context
import android.content.Intent
import android.media.AudioAttributes
import android.media.AudioFormat
import android.media.AudioPlaybackCaptureConfiguration
import android.media.AudioRecord
import android.media.projection.MediaProjection
import android.os.Build
import android.os.Handler
import android.os.Looper
import android.os.Process
import android.util.Log
import androidx.annotation.RequiresApi
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlin.math.abs
import kotlin.math.log10
import kotlin.math.sqrt

/**
 * Takes the device's own sound out of the always-open mic (the TV), so "Hey Dana"
 * and the words after it are heard over a film. The reference is what apps play,
 * captured with Android's playback capture (a [MediaProjection] the TV grants
 * without asking once `PROJECT_MEDIA` is allowed for the app, `bin/deploy-tv.sh`).
 * [EchoCanceller] removes it from each mic frame.
 *
 * The two streams run on their own clocks: the reference's sample count minus
 * the mic's, taken once at the start, lines them up to within a few
 * milliseconds; the delay from what an app plays to what the mic hears (the TV's
 * output latency, a few hundred ms) is then measured by cross-correlating the two
 * (GCC-PHAT) whenever something plays, and checked again every few seconds.
 *
 * Audio that doesn't go through the app mix (HDMI inputs, live TV, apps that
 * forbid capture, passthrough Dolby audio) has no reference and isn't removed.
 */
object EchoReference {
    private const val TAG = "EchoReference"
    private const val RATE = MicHub.SAMPLE_RATE
    private const val RING = RATE * 4

    /** Margin the filter keeps before the measured delay (the echo starts a little early). */
    private const val MARGIN = 320
    /** Lag search range: the mic hears the TV between -100 ms and +800 ms after the reference. */
    private const val LAG_MIN = -1600
    private const val LAG_MAX = 12800
    private const val DECIMATE = 8
    private const val EST_WINDOW = RATE * 2
    private const val EST_EVERY = RATE * 2
    /** A reference quieter than this (RMS, int16 scale) counts as nothing playing. */
    private const val PLAYING_RMS = 30.0

    enum class State { OFF, NOT_ALLOWED, STARTING, READY, ACTIVE }

    /**
     * [READY]: capturing, nothing heard to line up with yet. [ACTIVE]: lined up
     * ([delayMs]) and removing; [reductionDb] the last measured echo reduction.
     */
    data class Status(val state: State, val delayMs: Int? = null, val reductionDb: Int? = null)

    private val _status = MutableStateFlow(Status(State.OFF))
    val status: StateFlow<Status> = _status.asStateFlow()

    /** Set by the flavor that wants it (the TV). */
    @Volatile var enabled = false

    // Reference side (the capture thread writes, the mic thread reads).
    private val ring = FloatArray(RING)
    @Volatile private var refCount = 0L
    @Volatile private var capturing = false
    private var projection: MediaProjection? = null
    private var captureThread: Thread? = null

    private val main = Handler(Looper.getMainLooper())
    private var retryMs = 30_000L

    /** True when the app may take a media projection without the consent dialog. */
    fun allowed(context: Context): Boolean = runCatching {
        val ops = context.getSystemService(AppOpsManager::class.java)
        @Suppress("DEPRECATION")
        val mode = if (Build.VERSION.SDK_INT >= 29) {
            ops.unsafeCheckOpNoThrow("android:project_media", Process.myUid(), context.packageName)
        } else {
            ops.checkOpNoThrow("android:project_media", Process.myUid(), context.packageName)
        }
        mode == AppOpsManager.MODE_ALLOWED
    }.getOrDefault(false)

    /** Asks for the projection (no dialog when allowed); the result goes to [EchoCaptureService]. */
    fun request(context: Context) {
        if (!enabled || capturing || Build.VERSION.SDK_INT < 29) return
        if (!allowed(context)) {
            _status.value = Status(State.NOT_ALLOWED)
            Log.i(TAG, "PROJECT_MEDIA not allowed: the TV's own sound stays in the mic")
            return
        }
        _status.value = Status(State.STARTING)
        try {
            context.startActivity(
                Intent(context, ProjectionActivity::class.java)
                    .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_NO_ANIMATION or Intent.FLAG_ACTIVITY_EXCLUDE_FROM_RECENTS)
            )
        } catch (e: Exception) {
            Log.w(TAG, "Couldn't ask for playback capture", e)
            _status.value = Status(State.OFF)
        }
    }

    @SuppressLint("MissingPermission")
    @RequiresApi(Build.VERSION_CODES.Q)
    fun attach(context: Context, mp: MediaProjection, onStopped: () -> Unit) {
        detach()
        projection = mp
        mp.registerCallback(object : MediaProjection.Callback() {
            override fun onStop() {
                Log.i(TAG, "Projection stopped")
                if (projection === mp) {
                    stopCapture()
                    projection = null
                    // Ask again later (another app may have taken it; the TV may have stopped it).
                    failed(context)
                    onStopped()
                }
            }
        }, main)
        val record = try {
            val cfg = AudioPlaybackCaptureConfiguration.Builder(mp)
                .addMatchingUsage(AudioAttributes.USAGE_MEDIA)
                .addMatchingUsage(AudioAttributes.USAGE_GAME)
                .addMatchingUsage(AudioAttributes.USAGE_UNKNOWN)
                .build()
            AudioRecord.Builder()
                .setAudioPlaybackCaptureConfig(cfg)
                .setAudioFormat(
                    AudioFormat.Builder().setSampleRate(RATE).setEncoding(AudioFormat.ENCODING_PCM_16BIT)
                        .setChannelMask(AudioFormat.CHANNEL_IN_MONO).build()
                )
                .setBufferSizeInBytes(RATE * 2)
                .build()
        } catch (e: Exception) {
            Log.w(TAG, "Playback capture unavailable", e)
            null
        }
        if (record == null || record.state != AudioRecord.STATE_INITIALIZED) {
            record?.release()
            failed(context)
            onStopped()
            return
        }
        capturing = true
        retryMs = 30_000L
        _status.value = Status(State.READY)
        captureThread = Thread({ captureLoop(record) }, "dana-echo-ref").apply {
            priority = Thread.MAX_PRIORITY
            start()
        }
        Log.i(TAG, "Capturing what the TV plays")
    }

    /** No capture after all: off, and asked for again later (30 s, doubling to 30 min). */
    fun failed(context: Context) {
        _status.value = Status(State.OFF)
        val app = context.applicationContext
        main.postDelayed({ if (enabled && projection == null && !capturing) request(app) }, retryMs)
        retryMs = (retryMs * 2).coerceAtMost(30 * 60_000L)
    }

    fun detach() {
        stopCapture()
        projection?.let { p -> projection = null; runCatching { p.stop() } }
        _status.value = Status(State.OFF)
    }

    private fun stopCapture() {
        capturing = false
        captureThread?.interrupt()
        captureThread = null
    }

    private fun captureLoop(record: AudioRecord) {
        val buf = ShortArray(256)
        try {
            record.startRecording()
            while (capturing) {
                val n = record.read(buf, 0, buf.size)
                if (n < 0) { Log.w(TAG, "Reference read=$n"); break }
                write(n) { buf[it].toFloat() }
            }
        } catch (e: Exception) {
            Log.w(TAG, "Reference capture stopped", e)
        } finally {
            runCatching { record.stop() }
            record.release()
            capturing = false
        }
    }

    private inline fun write(n: Int, sample: (Int) -> Float) {
        var c = refCount
        for (i in 0 until n) { ring[(c % RING).toInt()] = sample(i); c++ }
        refCount = c
    }

    /** Tests: reference samples as if captured, without a projection. */
    internal fun feedForTest(samples: FloatArray) {
        capturing = true
        write(samples.size) { samples[it] }
    }

    internal fun resetForTest() {
        capturing = false
        refCount = 0
        ring.fill(0f)
        micRestarted()
        _status.value = Status(State.OFF)
    }

    // ---- Mic side: only the mic thread (MicHub) calls below. ----

    private var aec: EchoCanceller? = null
    private var offset: Long? = null
    private val offsetSeen = LongArray(25)
    private var offsetCount = 0
    /** Measured delay (mic after reference), samples; null until found. */
    private var lag: Int? = null
    private var candidate: Int? = null
    private var misses = 0
    private val micHistory = FloatArray(RING)
    private var nextEstimateAt = 0L
    private var silentSince = 0L
    private val far = FloatArray(MicHub.FRAME)
    private val out = FloatArray(MicHub.FRAME)
    private var micEnergy = 0.0
    private var outEnergy = 0.0
    private var measuredFrames = 0
    private var gcc: Gcc? = null

    /** Called when the mic (re)opens: the streams must be lined up again. */
    fun micRestarted() {
        offset = null
        offsetCount = 0
        lag = null
        candidate = null
        aec = null
        nextEstimateAt = 0L
    }

    /**
     * Removes the reference from one mic frame in place. [micStart] is the
     * frame's first sample (counted since the mic opened).
     */
    fun process(frame: FloatArray, micStart: Long) {
        val end = micStart + frame.size
        for (i in frame.indices) micHistory[((micStart + i) % RING).toInt()] = frame[i]
        if (!capturing) return

        val c = offset ?: run {
            // From half a second into the capture: it delivers nothing for a moment after it starts.
            if (refCount < RATE / 2) return
            offsetSeen[offsetCount++] = refCount - end
            if (offsetCount < offsetSeen.size) return
            offsetSeen.sort()
            offsetSeen[offsetSeen.size / 2].also { offset = it; Log.i(TAG, "Streams lined up (offset $it)") }
        }

        if (end >= nextEstimateAt) {
            // Every second until it has lined up, then every few seconds.
            nextEstimateAt = end + if (lag == null) RATE else EST_EVERY
            estimateLag(end, c)
        }
        val l = lag ?: return

        // Reference for this frame, the filter's margin ahead of the measured delay.
        val first = micStart + c - l + MARGIN
        val have = refCount
        val oldest = maxOf(0L, have - RING + 1)
        var energy = 0.0
        for (i in frame.indices) {
            val idx = first + i
            val v = if (idx >= oldest && idx < have) ring[(idx % RING).toInt()] else 0f
            far[i] = v
            energy += v.toDouble() * v
        }
        val playing = sqrt(energy / frame.size) > PLAYING_RMS
        if (!playing) {
            if (silentSince == 0L) silentSince = end
            // Nothing playing for a while: leave the mic as it is (and save the work).
            if (end - silentSince > RATE) return
        } else {
            silentSince = 0L
        }
        val canceller = aec ?: EchoCanceller().also { aec = it }
        var i = 0
        while (i < frame.size) {
            canceller.process(frame, i, far, i, out, i)
            i += 256
        }
        if (playing) {
            for (k in frame.indices) {
                micEnergy += frame[k].toDouble() * frame[k]
                outEnergy += out[k].toDouble() * out[k]
            }
            if (++measuredFrames >= 60) { // ~5 s of playback
                val db = (10 * log10((micEnergy + 1) / (outEnergy + 1))).toInt()
                Log.i(TAG, "Removed $db dB of the TV's sound (delay ${l * 1000 / RATE} ms, resets ${canceller.resets})")
                _status.value = Status(State.ACTIVE, delayMs = l * 1000 / RATE, reductionDb = db)
                micEnergy = 0.0; outEnergy = 0.0; measuredFrames = 0
            }
        }
        System.arraycopy(out, 0, frame, 0, frame.size)
    }

    /** GCC-PHAT between the last two seconds of mic and reference; updates [lag] when sure. */
    private fun estimateLag(end: Long, c: Long) {
        // Ends a little back: the search reaches past the mic window into the reference.
        val micFrom = end - EST_WINDOW + LAG_MIN - 1600
        if (micFrom < 0) return
        val refFrom = micFrom + c - LAG_MAX
        val refLen = EST_WINDOW + LAG_MAX - LAG_MIN
        val have = refCount
        if (refFrom < maxOf(0L, have - RING + 1) || refFrom + refLen > have) return
        var refEnergy = 0.0
        for (i in 0 until refLen step 4) {
            val v = ring[((refFrom + i) % RING).toInt()]
            refEnergy += v.toDouble() * v
        }
        if (sqrt(refEnergy / (refLen / 4)) < PLAYING_RMS * 3) return

        val g = gcc ?: Gcc(EST_WINDOW / DECIMATE, refLen / DECIMATE).also { gcc = it }
        val (k, quality) = g.run(
            mic = { j -> avg(micHistory, micFrom + j * DECIMATE) },
            ref = { j -> avg(ring, refFrom + j * DECIMATE) },
        )
        val found = LAG_MAX - k * DECIMATE
        Log.i(TAG, "Delay estimate %d ms (quality %.1f), using %s".format(found * 1000 / RATE, quality, lag?.let { "${it * 1000 / RATE} ms" } ?: "none"))
        if (quality < 5f) {
            // Playing, yet nothing lines up for ~15 s: measure the streams' offset again.
            if (lag == null && ++misses >= 15) {
                Log.i(TAG, "Nothing lines up; measuring the streams again")
                misses = 0
                offset = null
                offsetCount = 0
                candidate = null
            }
            return
        }
        misses = 0
        val current = lag
        val agrees = candidate?.let { abs(it - found) <= 2 * DECIMATE } == true
        candidate = found
        if (current == null && (quality >= 9f || agrees)) {
            lag = found
            aec = null
            _status.value = Status(State.ACTIVE, delayMs = found * 1000 / RATE, reductionDb = _status.value.reductionDb)
        } else if (current != null && abs(current - found) > 160 && agrees) {
            Log.i(TAG, "Delay moved to ${found * 1000 / RATE} ms")
            lag = found
            aec = null
        }
    }

    private fun avg(src: FloatArray, from: Long): Float {
        var s = 0f
        for (i in 0 until DECIMATE) s += src[((from + i) % RING).toInt()]
        return s / DECIMATE
    }

    /** Phase-transform cross-correlation of a mic window against a longer reference window. */
    private class Gcc(private val micLen: Int, private val refLen: Int) {
        private val size = Integer.highestOneBit(micLen + refLen - 1) shl 1
        private val fft = ComplexFft(size)
        private val mr = FloatArray(size)
        private val mi = FloatArray(size)
        private val rr = FloatArray(size)
        private val ri = FloatArray(size)

        /** Returns the best index k (mic[n] ≈ ref[n + k]) and peak / mean. */
        fun run(mic: (Int) -> Float, ref: (Int) -> Float): Pair<Int, Float> {
            mr.fill(0f); mi.fill(0f); rr.fill(0f); ri.fill(0f)
            for (j in 0 until micLen) mr[j] = mic(j)
            for (j in 0 until refLen) rr[j] = ref(j)
            fft.transform(mr, mi, inverse = false)
            fft.transform(rr, ri, inverse = false)
            // conj(M) × R, whitened.
            for (j in 0 until size) {
                val a = mr[j]; val b = -mi[j]
                val re = a * rr[j] - b * ri[j]
                val im = a * ri[j] + b * rr[j]
                val mag = sqrt(re * re + im * im) + 1e-9f
                mr[j] = re / mag; mi[j] = im / mag
            }
            fft.transform(mr, mi, inverse = true)
            val span = refLen - micLen
            var best = 0
            var sum = 0f
            for (k in 0..span) {
                sum += abs(mr[k])
                if (mr[k] > mr[best]) best = k
            }
            val mean = sum / (span + 1)
            return best to (mr[best] / (mean + 1e-9f))
        }
    }
}
