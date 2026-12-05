package io.github.ronganam.dana.ui.adaptive

import android.app.Activity
import android.content.Context
import android.content.ContextWrapper
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.produceState
import androidx.compose.ui.platform.LocalContext
import androidx.window.layout.FoldingFeature
import androidx.window.layout.WindowInfoTracker
import androidx.window.layout.WindowMetricsCalculator
import io.github.ronganam.dana.BuildConfig

/**
 * Foldable tabletop posture: the inner screen folded half-open with a
 * horizontal hinge (`HALF_OPENED` + `Orientation.HORIZONTAL`), splitting the
 * window into an angled top viewing half and a flat bottom control half.
 */
data class TabletopPosture(
    val active: Boolean = false,
    val hingeTopPx: Int = 0,
    val hingeBottomPx: Int = 0,
    val windowHeightPx: Int = 0
) {
    /** Height of the hinge / crease band in pixels (0 on a seamless OLED crease). */
    val hingeHeightPx: Int get() = (hingeBottomPx - hingeTopPx).coerceAtLeast(0)

    /** Share of the window height above the hinge, clamped so neither half collapses. */
    fun topFraction(min: Float = 0.35f, max: Float = 0.65f): Float =
        if (windowHeightPx > 0 && hingeTopPx > 0) (hingeTopPx.toFloat() / windowHeightPx).coerceIn(min, max)
        else 0.5f
}

/**
 * Pure check for tabletop posture (unit-tested without Android): active only
 * when the hinge is half-open horizontally and sits inside the middle half of
 * the window (a zero-height crease at `topPx == bottomPx == 0` falls back to
 * an even split).
 */
fun evaluateTabletop(
    isHalfOpened: Boolean,
    isHorizontal: Boolean,
    topPx: Int,
    bottomPx: Int,
    windowHeightPx: Int
): TabletopPosture {
    if (!isHalfOpened || !isHorizontal || windowHeightPx <= 0) return TabletopPosture()
    if (topPx == 0 && bottomPx == 0) {
        val mid = windowHeightPx / 2
        return TabletopPosture(active = true, hingeTopPx = mid, hingeBottomPx = mid, windowHeightPx = windowHeightPx)
    }
    if (topPx <= 0 || bottomPx < topPx || bottomPx >= windowHeightPx) return TabletopPosture()
    if (topPx < windowHeightPx / 4 || bottomPx > (windowHeightPx * 3) / 4) return TabletopPosture()
    return TabletopPosture(active = true, hingeTopPx = topPx, hingeBottomPx = bottomPx, windowHeightPx = windowHeightPx)
}

private tailrec fun Context.findActivity(): Activity? = when (this) {
    is Activity -> this
    is ContextWrapper -> baseContext.findActivity()
    else -> null
}

/** Live tabletop posture from Jetpack WindowManager (`WindowInfoTracker`); always inactive on kiosk/TV. */
@Composable
fun rememberTabletopPosture(): TabletopPosture {
    val activity = if (BuildConfig.KIOSK || BuildConfig.TV) null else LocalContext.current.findActivity()
    val posture by produceState(initialValue = TabletopPosture(), key1 = activity) {
        if (activity == null) {
            value = TabletopPosture()
        } else {
            WindowInfoTracker.getOrCreate(activity)
                .windowLayoutInfo(activity)
                .collect { info ->
                    val fold = info.displayFeatures.filterIsInstance<FoldingFeature>().firstOrNull()
                    val windowHeight = WindowMetricsCalculator.getOrCreate()
                        .computeCurrentWindowMetrics(activity).bounds.height()
                    value = if (fold != null) {
                        evaluateTabletop(
                            isHalfOpened = fold.state == FoldingFeature.State.HALF_OPENED,
                            isHorizontal = fold.orientation == FoldingFeature.Orientation.HORIZONTAL,
                            topPx = fold.bounds.top,
                            bottomPx = fold.bounds.bottom,
                            windowHeightPx = windowHeight
                        )
                    } else {
                        TabletopPosture()
                    }
                }
        }
    }
    return posture
}
