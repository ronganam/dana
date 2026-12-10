package io.github.ronganam.dana.wake

import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test
import kotlin.math.exp
import kotlin.math.log10
import kotlin.math.sin
import kotlin.random.Random

class EchoCancellerTest {
    private val rate = 16000

    /** Far end: noise shaped like programme audio (low-passed, level changing). */
    private fun programme(seconds: Int, seed: Int): FloatArray {
        val r = Random(seed)
        var lp = 0f
        return FloatArray(rate * seconds) { i ->
            lp = 0.7f * lp + 0.3f * (r.nextFloat() * 2 - 1)
            val envelope = 0.6f + 0.4f * sin(2 * Math.PI * i / (rate * 1.7)).toFloat()
            lp * 6000f * envelope
        }
    }

    /** A room: the speaker's sound arrives after [delay] samples with a decaying tail. */
    private fun room(far: FloatArray, delay: Int, seed: Int): FloatArray {
        val r = Random(seed)
        val taps = FloatArray(900) { k -> (r.nextFloat() * 2 - 1) * exp(-k / 180.0).toFloat() * 0.25f }
        val out = FloatArray(far.size)
        for (i in far.indices) {
            var s = 0f
            for (k in taps.indices) {
                val j = i - delay - k
                if (j >= 0) s += taps[k] * far[j]
            }
            out[i] = s
        }
        return out
    }

    private fun run(aec: EchoCanceller, mic: FloatArray, far: FloatArray): FloatArray {
        val out = FloatArray(mic.size)
        var i = 0
        while (i + 256 <= mic.size) {
            aec.process(mic, i, far, i, out, i)
            i += 256
        }
        return out
    }

    private fun energy(a: FloatArray, from: Int, to: Int): Double {
        var s = 0.0
        for (i in from until to) s += a[i].toDouble() * a[i]
        return s / (to - from)
    }

    @Test
    fun `removes the device's own sound once converged`() {
        val far = programme(8, 1)
        val echo = room(far, delay = 320, seed = 2)
        val noise = Random(3)
        val mic = FloatArray(far.size) { echo[it] + (noise.nextFloat() * 2 - 1) * 5f }
        val out = run(EchoCanceller(), mic, far)
        val erle = 10 * log10(energy(mic, rate * 4, rate * 8) / energy(out, rate * 4, rate * 8))
        assertTrue("echo return loss enhancement $erle dB", erle > 20)
    }

    @Test
    fun `keeps a voice spoken over the echo`() {
        val far = programme(8, 4)
        val echo = room(far, delay = 200, seed = 5)
        // A "voice": a 300 Hz tone burst from 5 s to 6.5 s, quieter than the echo.
        val voice = FloatArray(far.size) { i ->
            if (i in rate * 5 until rate * 13 / 2) (1200 * sin(2 * Math.PI * 300 * i / rate)).toFloat() else 0f
        }
        val mic = FloatArray(far.size) { echo[it] + voice[it] }
        val out = run(EchoCanceller(), mic, far)
        val from = rate * 5 + 1600
        val to = rate * 13 / 2
        // What's left over the voice is mostly the voice: within 2 dB of its level.
        val kept = 10 * log10(energy(out, from, to) / energy(voice, from, to))
        assertEquals(0.0, kept, 2.0)
    }

    @Test
    fun `passes the mic through when the device plays nothing`() {
        val silent = FloatArray(rate * 2)
        val r = Random(6)
        val mic = FloatArray(rate * 2) { (1500 * sin(2 * Math.PI * 440 * it / rate)).toFloat() + (r.nextFloat() - 0.5f) * 20 }
        val out = run(EchoCanceller(), mic, silent)
        val ratio = 10 * log10(energy(out, rate, rate * 2) / energy(mic, rate, rate * 2))
        assertEquals(0.0, ratio, 1.0)
    }

    @Test
    fun `fft round trip`() {
        val f = RealFft(512)
        val src = FloatArray(512) { sin(it * 0.37f) * 100 + it % 7 }
        val spec = FloatArray(512)
        val back = FloatArray(512)
        f.forward(src, 0, spec, 0)
        f.inverse(spec, 0, back, 0)
        for (i in src.indices) assertEquals(src[i], back[i], 0.01f)
    }
}
