package io.github.ronganam.dana.wake

import kotlin.math.abs
import kotlin.math.cos
import kotlin.math.exp
import kotlin.math.floor
import kotlin.math.sqrt

/**
 * Acoustic echo canceller: removes a known far-end signal (what the device itself
 * plays) from the microphone. A Kotlin port of the float build of Speex's MDF
 * canceller (libspeexdsp `mdf.c`, BSD licence, © Jean-Marc Valin): a
 * multidelay block frequency-domain adaptive filter with two paths (a background
 * filter that adapts, a foreground filter that only takes the background's
 * weights when they cancel better) and a learning rate from the estimated
 * echo leak, so speech over the echo (double talk) doesn't wreck the filter.
 *
 * One mic, one far end, mono. Samples are floats on the int16 scale. Not thread-safe.
 *
 * @param frame samples per call (256 = 16 ms at 16 kHz)
 * @param filterLength echo tail the filter models, in samples (2048 = 128 ms)
 */
class EchoCanceller(private val frame: Int = 256, filterLength: Int = 2048, sampleRate: Int = 16000) {
    private val n = 2 * frame
    private val m = (filterLength + frame - 1) / frame
    private val fft = RealFft(n)

    private val e = FloatArray(n)
    private val x = FloatArray(n)
    private val bigX = FloatArray(n * (m + 1))
    private val input = FloatArray(frame)
    private val y = FloatArray(n)
    private val bigY = FloatArray(n)
    private val bigE = FloatArray(n)
    private val phi = FloatArray(n)
    private val w = FloatArray(n * m)
    private val foreground = FloatArray(n * m)
    private val power = FloatArray(frame + 1)
    private val power1 = FloatArray(frame + 1)
    private val wtmp = FloatArray(n)
    private val rf = FloatArray(frame + 1)
    private val yf = FloatArray(frame + 1)
    private val xf = FloatArray(frame + 1)
    private val eh = FloatArray(frame + 1)
    private val yh = FloatArray(frame + 1)
    private val window = FloatArray(n) { (0.5 - 0.5 * cos(2 * Math.PI * it / n)).toFloat() }
    private val prop = FloatArray(m)
    private val notchMem = FloatArray(2)

    private val specAverage = frame.toFloat() / sampleRate
    private val beta0 = 2f * frame / sampleRate
    private val betaMax = 0.5f * frame / sampleRate
    private val notchRadius = if (sampleRate < 12000) 0.9f else if (sampleRate < 24000) 0.982f else 0.992f
    private val preemph = 0.9f

    private var cancelCount = 0
    private var adapted = false
    private var saturated = 0
    private var screwedUp = 0
    private var sumAdapt = 0f
    private var leakEstimate = 0f
    private var pey = 1f
    private var pyy = 1f
    private var davg1 = 0f
    private var davg2 = 0f
    private var dvar1 = 0f
    private var dvar2 = 0f
    private var memX = 0f
    private var memD = 0f
    private var memE = 0f

    /** Times the canceller diverged and reset itself (for the logs). */
    var resets = 0
        private set

    init {
        reset()
    }

    fun reset() {
        cancelCount = 0
        screwedUp = 0
        w.fill(0f); foreground.fill(0f); bigX.fill(0f)
        power.fill(0f); power1.fill(1f); eh.fill(0f); yh.fill(0f)
        bigE.fill(0f); x.fill(0f); e.fill(0f); y.fill(0f)
        notchMem.fill(0f)
        memD = 0f; memE = 0f; memX = 0f
        saturated = 0
        adapted = false
        sumAdapt = 0f
        pey = 1f; pyy = 1f
        davg1 = 0f; davg2 = 0f; dvar1 = 0f; dvar2 = 0f
        // Ratio of ~10 between the adaptation rate of the first and the last block.
        val decay = exp(-2.4 / m).toFloat()
        prop[0] = 0.7f
        var sum = prop[0]
        for (i in 1 until m) { prop[i] = prop[i - 1] * decay; sum += prop[i] }
        for (i in m - 1 downTo 0) prop[i] = 0.8f * prop[i] / sum
    }

    /** Cancels one [frame] of [mic] (from [micOff]) against [far] (from [farOff]) into [out] (from [outOff]). */
    fun process(mic: FloatArray, micOff: Int, far: FloatArray, farOff: Int, out: FloatArray, outOff: Int) {
        cancelCount++
        val ss = 0.35f / m
        val ss1 = 1 - ss

        // DC notch, then pre-emphasis.
        dcNotch(mic, micOff)
        for (i in 0 until frame) {
            val v = input[i]
            input[i] = v - preemph * memD
            memD = v
        }
        for (i in 0 until frame) {
            x[i] = x[i + frame]
            val f = far[farOff + i]
            x[i + frame] = f - preemph * memX
            memX = f
        }
        // Shift the far end's spectra (newest first) and add this block's.
        System.arraycopy(bigX, 0, bigX, n, n * m)
        fft.forward(x, 0, bigX, 0)

        var sxx = innerProd(x, frame, x, frame, frame)
        powerSpectrumAccum(bigX, 0, xf)

        // Foreground filter's echo and error.
        spectralMulAccum(bigX, foreground, bigY)
        fft.inverse(bigY, 0, e, 0)
        for (i in 0 until frame) e[i] = input[i] - e[i + frame]
        val sff = innerProd(e, 0, e, 0, frame)

        if (adapted) adjustProp()

        // Adapt the background filter with last block's error.
        if (saturated == 0) {
            for (j in m - 1 downTo 0) {
                weightedSpectralMulConj(prop[j], (j + 1) * n)
                val base = j * n
                for (i in 0 until n) w[base + i] += phi[i]
            }
        } else {
            saturated--
        }
        // Keep the weights causal (one block per call, plus the first).
        for (j in 0 until m) {
            if (j == 0 || (m > 1 && cancelCount % (m - 1) == j - 1)) {
                fft.inverse(w, j * n, wtmp, 0)
                for (i in frame until n) wtmp[i] = 0f
                fft.forward(wtmp, 0, w, j * n)
            }
        }

        rf.fill(0f); yf.fill(0f); xf.fill(0f)

        // Background filter's echo; how much better or worse it does than the foreground.
        spectralMulAccum(bigX, w, bigY)
        fft.inverse(bigY, 0, y, 0)
        for (i in 0 until frame) e[i] = e[i + frame] - y[i + frame]
        val dbf = 10 + innerProd(e, 0, e, 0, frame)
        for (i in 0 until frame) e[i] = input[i] - y[i + frame]
        var see = innerProd(e, 0, e, 0, frame)

        val diff = sff - see
        davg1 = 0.6f * davg1 + 0.4f * diff
        davg2 = 0.85f * davg2 + 0.15f * diff
        dvar1 = VAR1_SMOOTH * dvar1 + (0.4f * sff) * (0.4f * dbf)
        dvar2 = VAR2_SMOOTH * dvar2 + (0.15f * sff) * (0.15f * dbf)

        val updateForeground = diff * abs(diff) > sff * dbf ||
            davg1 * abs(davg1) > VAR1_UPDATE * dvar1 ||
            davg2 * abs(davg2) > VAR2_UPDATE * dvar2
        if (updateForeground) {
            davg1 = 0f; davg2 = 0f; dvar1 = 0f; dvar2 = 0f
            System.arraycopy(w, 0, foreground, 0, n * m)
            // Smooth hand-over between the two filters' echo estimates.
            for (i in 0 until frame) {
                e[i + frame] = window[i + frame] * e[i + frame] + window[i] * y[i + frame]
            }
        } else {
            val resetBackground = -diff * abs(diff) > VAR_BACKTRACK * (sff * dbf) ||
                -davg1 * abs(davg1) > VAR_BACKTRACK * dvar1 ||
                -davg2 * abs(davg2) > VAR_BACKTRACK * dvar2
            if (resetBackground) {
                System.arraycopy(foreground, 0, w, 0, n * m)
                for (i in 0 until frame) y[i + frame] = e[i + frame]
                for (i in 0 until frame) e[i] = input[i] - y[i + frame]
                see = sff
                davg1 = 0f; davg2 = 0f; dvar1 = 0f; dvar2 = 0f
            }
        }

        // Output: the mic minus the echo estimate, de-emphasised.
        for (i in 0 until frame) {
            var t = input[i] - e[i + frame]
            t += preemph * memE
            val raw = mic[micOff + i]
            if ((raw <= -32000f || raw >= 32000f) && saturated == 0) saturated = 1
            out[outOff + i] = word2int(t)
            memE = t
        }

        for (i in 0 until frame) {
            e[i + frame] = e[i]
            e[i] = 0f
        }
        val sey = innerProd(e, frame, y, frame, frame)
        val syy = innerProd(y, frame, y, frame, frame)
        val sdd = innerProd(input, 0, input, 0, frame)
        fft.forward(e, 0, bigE, 0)
        for (i in 0 until frame) y[i] = 0f
        fft.forward(y, 0, bigY, 0)
        powerSpectrumAccum(bigE, 0, rf)
        powerSpectrumAccum(bigY, 0, yf)

        // Sanity: a diverged filter resets rather than adding noise.
        if (!(syy >= 0 && sxx >= 0 && see >= 0) || !(sff < n * 1e9f && syy < n * 1e9f && sxx < n * 1e9f)) {
            screwedUp += 50
            for (i in 0 until frame) out[outOff + i] = 0f
        } else if (sff > sdd + n * 10000f) {
            screwedUp++
        } else {
            screwedUp = 0
        }
        if (screwedUp >= 50) {
            resets++
            reset()
            return
        }

        see = maxOf(see, n * 100f)
        sxx += innerProd(x, frame, x, frame, frame)
        powerSpectrumAccum(bigX, 0, xf)
        for (j in 0..frame) power[j] = ss1 * power[j] + 1 + ss * xf[j]

        var peyNow = 1f
        var pyyNow = 1f
        for (j in frame downTo 0) {
            val ehj = rf[j] - eh[j]
            val yhj = yf[j] - yh[j]
            peyNow += ehj * yhj
            pyyNow += yhj * yhj
            eh[j] = (1 - specAverage) * eh[j] + specAverage * rf[j]
            yh[j] = (1 - specAverage) * yh[j] + specAverage * yf[j]
        }
        pyyNow = sqrt(pyyNow)
        peyNow /= pyyNow

        var t32 = beta0 * syy
        if (t32 > betaMax * see) t32 = betaMax * see
        val alpha = t32 / see
        val alpha1 = 1f - alpha
        pey = alpha1 * pey + alpha * peyNow
        pyy = alpha1 * pyy + alpha * pyyNow
        if (pyy < 1f) pyy = 1f
        if (pey < MIN_LEAK * pyy) pey = MIN_LEAK * pyy
        if (pey > pyy) pey = pyy
        leakEstimate = pey / pyy

        // Residual to error ratio.
        var rer = (0.0001f * sxx + 3f * leakEstimate * syy) / see
        val lower = sey * sey / (1 + see * syy)
        if (rer < lower) rer = lower
        if (rer > 0.5f) rer = 0.5f

        if (!adapted && sumAdapt > m && leakEstimate * syy > 0.03f * syy) adapted = true

        if (adapted) {
            for (i in 0..frame) {
                var r = leakEstimate * yf[i]
                val ee = rf[i] + 1
                if (r > 0.5f * ee) r = 0.5f * ee
                r = 0.7f * r + 0.3f * (rer * ee)
                power1[i] = r / (ee * (power[i] + 10))
            }
        } else {
            var adaptRate = 0f
            if (sxx > n * 1000f) {
                var t = 0.25f * sxx
                if (t > 0.25f * see) t = 0.25f * see
                adaptRate = t / see
            }
            for (i in 0..frame) power1[i] = adaptRate / (power[i] + 10)
            sumAdapt += adaptRate
        }
    }

    private fun dcNotch(src: FloatArray, off: Int) {
        val r = notchRadius
        val den2 = r * r + 0.7f * (1 - r) * (1 - r)
        for (i in 0 until frame) {
            val vin = src[off + i]
            val vout = notchMem[0] + vin
            notchMem[0] = notchMem[1] + 2 * (-vin + r * vout)
            notchMem[1] = vin - den2 * vout
            input[i] = (r * vout).coerceIn(-32767f, 32767f)
        }
    }

    private fun adjustProp() {
        var maxSum = 1f
        var propSum = 1f
        for (i in 0 until m) {
            var t = 1f
            val base = i * n
            for (j in 0 until n) { val v = w[base + j]; t += v * v }
            prop[i] = sqrt(t)
            if (prop[i] > maxSum) maxSum = prop[i]
        }
        for (i in 0 until m) {
            prop[i] += 0.1f * maxSum
            propSum += prop[i]
        }
        for (i in 0 until m) prop[i] = 0.99f * prop[i] / propSum
    }

    /** [phi] = rate × conj(X block at [xOff]) × E, per bin (packed half-complex). */
    private fun weightedSpectralMulConj(p: Float, xOff: Int) {
        val xs = bigX
        val ys = bigE
        phi[0] = p * power1[0] * xs[xOff] * ys[0]
        var i = 1
        var j = 1
        while (i < n - 1) {
            val wt = p * power1[j]
            val xr = xs[xOff + i]; val xi = xs[xOff + i + 1]
            val yr = ys[i]; val yi = ys[i + 1]
            phi[i] = wt * (xr * yr + xi * yi)
            phi[i + 1] = wt * (-xi * yr + xr * yi)
            i += 2; j++
        }
        phi[i] = p * power1[j] * xs[xOff + i] * ys[i]
    }

    /** acc = Σ over the m blocks of X_j × W_j (packed half-complex). */
    private fun spectralMulAccum(xs: FloatArray, ws: FloatArray, acc: FloatArray) {
        acc.fill(0f)
        for (j in 0 until m) {
            val xo = j * n
            val wo = j * n
            acc[0] += xs[xo] * ws[wo]
            var i = 1
            while (i < n - 1) {
                val xr = xs[xo + i]; val xi = xs[xo + i + 1]
                val wr = ws[wo + i]; val wi = ws[wo + i + 1]
                acc[i] += xr * wr - xi * wi
                acc[i + 1] += xi * wr + xr * wi
                i += 2
            }
            acc[n - 1] += xs[xo + n - 1] * ws[wo + n - 1]
        }
    }

    private fun powerSpectrumAccum(xs: FloatArray, off: Int, ps: FloatArray) {
        ps[0] += xs[off] * xs[off]
        var i = 1
        var j = 1
        while (i < n - 1) {
            ps[j] += xs[off + i] * xs[off + i] + xs[off + i + 1] * xs[off + i + 1]
            i += 2; j++
        }
        ps[j] += xs[off + i] * xs[off + i]
    }

    private fun innerProd(a: FloatArray, ao: Int, b: FloatArray, bo: Int, len: Int): Float {
        var s = 0f
        for (i in 0 until len) s += a[ao + i] * b[bo + i]
        return s
    }

    private fun word2int(v: Float): Float =
        if (v < -32767.5f) -32768f else if (v > 32766.5f) 32767f else floor(0.5f + v)

    private companion object {
        const val MIN_LEAK = 0.005f
        const val VAR1_SMOOTH = 0.36f
        const val VAR2_SMOOTH = 0.7225f
        const val VAR1_UPDATE = 0.5f
        const val VAR2_UPDATE = 0.25f
        const val VAR_BACKTRACK = 4f
    }
}

/**
 * Real FFT of a power-of-two size in Speex's packed half-complex layout:
 * `[DC, re1, im1, re2, im2, …, Nyquist]`. Forward is scaled by 1/n, inverse is not.
 */
class RealFft(private val n: Int) {
    private val c = ComplexFft(n)
    private val re = FloatArray(n)
    private val im = FloatArray(n)
    private val scale = 1f / n

    fun forward(src: FloatArray, srcOff: Int, dst: FloatArray, dstOff: Int) {
        for (i in 0 until n) { re[i] = src[srcOff + i] * scale; im[i] = 0f }
        c.transform(re, im, inverse = false)
        dst[dstOff] = re[0]
        for (k in 1 until n / 2) {
            dst[dstOff + 2 * k - 1] = re[k]
            dst[dstOff + 2 * k] = im[k]
        }
        dst[dstOff + n - 1] = re[n / 2]
    }

    fun inverse(src: FloatArray, srcOff: Int, dst: FloatArray, dstOff: Int) {
        re[0] = src[srcOff]; im[0] = 0f
        for (k in 1 until n / 2) {
            val r = src[srcOff + 2 * k - 1]
            val i = src[srcOff + 2 * k]
            re[k] = r; im[k] = i
            re[n - k] = r; im[n - k] = -i
        }
        re[n / 2] = src[srcOff + n - 1]; im[n / 2] = 0f
        c.transform(re, im, inverse = true)
        System.arraycopy(re, 0, dst, dstOff, n)
    }
}

/** In-place iterative radix-2 complex FFT (unscaled both ways). */
class ComplexFft(private val n: Int) {
    init {
        require(n >= 2 && n and (n - 1) == 0) { "FFT size must be a power of two" }
    }

    private val rev = IntArray(n).also { r ->
        val bits = Integer.numberOfTrailingZeros(n)
        for (i in 0 until n) r[i] = Integer.reverse(i) ushr (32 - bits)
    }
    private val cosT = FloatArray(n / 2) { cos(2 * Math.PI * it / n).toFloat() }
    private val sinT = FloatArray(n / 2) { kotlin.math.sin(2 * Math.PI * it / n).toFloat() }

    fun transform(re: FloatArray, im: FloatArray, inverse: Boolean) {
        for (i in 0 until n) {
            val j = rev[i]
            if (j > i) {
                val tr = re[i]; re[i] = re[j]; re[j] = tr
                val ti = im[i]; im[i] = im[j]; im[j] = ti
            }
        }
        val sign = if (inverse) 1f else -1f
        var size = 2
        while (size <= n) {
            val half = size / 2
            val step = n / size
            var start = 0
            while (start < n) {
                var k = 0
                for (j in start until start + half) {
                    val wr = cosT[k]
                    val wi = sign * sinT[k]
                    val l = j + half
                    val tr = wr * re[l] - wi * im[l]
                    val ti = wr * im[l] + wi * re[l]
                    re[l] = re[j] - tr; im[l] = im[j] - ti
                    re[j] += tr; im[j] += ti
                    k += step
                }
                start += size
            }
            size *= 2
        }
    }
}
