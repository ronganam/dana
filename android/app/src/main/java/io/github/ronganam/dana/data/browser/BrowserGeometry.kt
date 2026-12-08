package io.github.ronganam.dana.data.browser

/**
 * Where the live view's page sits in the view, and back: the page (its CSS
 * size [pageW] × [pageH]) is drawn fit to the view's width ([viewW] × [viewH]
 * pixels) at zoom 1, times [zoom] (1–[MAX_ZOOM]) when pinched, its top-left
 * corner at ([x], [y]) view pixels. A page narrower than the view is
 * centred; one shorter than the view sits at the top; a bigger one pans
 * within its edges. Pure, so the mapping is unit-tested.
 */
data class BrowserGeometry(
    val viewW: Float,
    val viewH: Float,
    val pageW: Float,
    val pageH: Float,
    val zoom: Float = 1f,
    val x: Float = 0f,
    val y: Float = 0f
) {
    /** View pixels per CSS pixel. */
    val scale: Float get() = if (pageW > 0f && viewW > 0f) viewW / pageW * zoom else 0f

    val shownW: Float get() = pageW * scale
    val shownH: Float get() = pageH * scale

    val ready: Boolean get() = viewW > 0f && viewH > 0f && pageW > 0f && pageH > 0f

    /** The CSS point under view pixel ([px], [py]); null outside the page. */
    fun toPage(px: Float, py: Float): Pair<Float, Float>? {
        if (!ready) return null
        val cx = (px - x) / scale
        val cy = (py - y) / scale
        return if (cx < 0f || cy < 0f || cx > pageW || cy > pageH) null else cx to cy
    }

    /** The view pixel of CSS point ([cx], [cy]). */
    fun toView(cx: Float, cy: Float): Pair<Float, Float> = (x + cx * scale) to (y + cy * scale)

    /** A drag of ([dx], [dy]) view pixels as CSS pixels to scroll the page by (dragging up scrolls down). */
    fun scrollBy(dx: Float, dy: Float): Pair<Float, Float> =
        // + 0f: never a negative zero.
        if (scale <= 0f) 0f to 0f else (-dx / scale + 0f) to (-dy / scale + 0f)

    /** Moved by ([dx], [dy]) view pixels, kept within the edges. */
    fun panBy(dx: Float, dy: Float): BrowserGeometry = copy(x = x + dx, y = y + dy).clamped()

    /** Zoomed by [factor] about view pixel ([fx], [fy]) (the page point under it stays there), within 1–[MAX_ZOOM]. */
    fun zoomBy(factor: Float, fx: Float, fy: Float): BrowserGeometry {
        val z = (zoom * factor).coerceIn(1f, MAX_ZOOM)
        if (!ready) return copy(zoom = z)
        val ratio = z / zoom
        return copy(zoom = z, x = fx - (fx - x) * ratio, y = fy - (fy - y) * ratio).clamped()
    }

    /** The same place for a new view or page size (zoom and position kept as far as they fit). */
    fun resized(viewW: Float, viewH: Float, pageW: Float, pageH: Float): BrowserGeometry =
        copy(viewW = viewW, viewH = viewH, pageW = pageW, pageH = pageH).clamped()

    /** Back to fit width. */
    fun fit(): BrowserGeometry = copy(zoom = 1f, x = 0f, y = 0f).clamped()

    /** Centred when narrower than the view, at the top when shorter, else within its edges. */
    fun clamped(): BrowserGeometry {
        if (!ready) return this
        val w = shownW
        val h = shownH
        val cx = if (w <= viewW) (viewW - w) / 2f else x.coerceIn(viewW - w, 0f)
        val cy = if (h <= viewH) 0f else y.coerceIn(viewH - h, 0f)
        return copy(x = cx, y = cy)
    }

    companion object {
        const val MAX_ZOOM = 5f

        /**
         * The page size that fills a view of [viewW] × [viewH] pixels at
         * [density] (pixels per dp): one CSS pixel per dp, like a phone's
         * browser ("Fit to screen" → `resize`).
         */
        fun fitSize(viewW: Float, viewH: Float, density: Float): Pair<Int, Int> {
            val d = if (density > 0f) density else 1f
            return Math.round(viewW / d) to Math.round(viewH / d)
        }
    }
}
