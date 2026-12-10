package io.github.ronganam.dana.wake

import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test
import kotlin.math.exp
import kotlin.math.log10
import kotlin.math.sin
import kotlin.random.Random

/** The mic side of [EchoReference]: finds how far behind the mic hears the TV, then removes it. */
class EchoReferenceTest {
    private val rate = 16000
    private val frame = MicHub.FRAME

    @After
    fun reset() = EchoReference.resetForTest()

    @Test
    fun `lines up with the TV's delay and removes its sound`() = linesUp(micLead = 0)

    @Test
    fun `lines up when the mic ran before the capture started`() = linesUp(micLead = 30)

    private fun linesUp(micLead: Int) {
        // The mic has been open for a while (micLead frames) when the reference starts.
        EchoReference.feedForTest(FloatArray(0))
        for (k in 0 until micLead) EchoReference.process(FloatArray(frame), k.toLong() * frame)
        val seconds = 14
        val r = Random(7)
        var lp = 0f
        val far = FloatArray(rate * seconds) { i ->
            lp = 0.6f * lp + 0.4f * (r.nextFloat() * 2 - 1)
            lp * 5000f * (0.7f + 0.3f * sin(2 * Math.PI * i / (rate * 2.3)).toFloat())
        }
        // The room: the TV heard 150 ms later, with a short decaying tail.
        val delay = 2400
        val taps = FloatArray(600) { k -> (r.nextFloat() * 2 - 1) * exp(-k / 120.0).toFloat() * 0.2f }
        val noise = Random(8)
        val mic = FloatArray(far.size) { i ->
            var s = 0f
            for (k in taps.indices) { val j = i - delay - k; if (j >= 0) s += taps[k] * far[j] }
            s + (noise.nextFloat() * 2 - 1) * 3f
        }
        val before = mic.copyOf()
        var pos = 0
        while (pos + frame <= mic.size) {
            // The reference arrives as it plays, frame by frame alongside the mic.
            EchoReference.feedForTest(far.copyOfRange(pos, pos + frame))
            val f = mic.copyOfRange(pos, pos + frame)
            EchoReference.process(f, (micLead * frame + pos).toLong())
            System.arraycopy(f, 0, mic, pos, frame)
            pos += frame
        }
        val status = EchoReference.status.value
        assertEquals(EchoReference.State.ACTIVE, status.state)
        assertEquals(150.0, status.delayMs!!.toDouble(), 2.0)
        fun energy(a: FloatArray) = (rate * 10 until rate * seconds).sumOf { a[it].toDouble() * a[it] }
        val reduction = 10 * log10(energy(before) / energy(mic))
        assertTrue("removed $reduction dB", reduction > 15)
    }

    @Test
    fun `leaves the mic alone until something plays`() {
        val mic = FloatArray(frame) { (800 * sin(2 * Math.PI * 300 * it / rate)).toFloat() }
        val copy = mic.copyOf()
        for (k in 0 until 50) {
            EchoReference.feedForTest(FloatArray(frame))
            val f = copy.copyOf()
            EchoReference.process(f, k.toLong() * frame)
            if (k == 49) for (i in f.indices) assertEquals(mic[i], f[i], 0f)
        }
    }
}
