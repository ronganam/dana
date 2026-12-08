package io.github.ronganam.dana.browser

import android.view.KeyEvent
import io.github.ronganam.dana.data.browser.BrowserGeometry
import io.github.ronganam.dana.data.browser.BrowserInput
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Test

/** The live view's mapping (view pixels ↔ the page's CSS pixels) and the keys it sends. */
class BrowserGeometryTest {

    private val eps = 0.01f

    /** A 1280 × 800 page in a 640 × 1000 view: half size, 400 px tall, at the top. */
    private val desktop = BrowserGeometry(640f, 1000f, 1280f, 800f).clamped()

    @Test
    fun fitsTheWidthAtTheTop() {
        assertEquals(0.5f, desktop.scale, eps)
        assertEquals(0f, desktop.x, eps)
        assertEquals(0f, desktop.y, eps)
        assertEquals(640f to 400f, desktop.toPage(320f, 200f))
        assertEquals(320f to 200f, desktop.toView(640f, 400f))
    }

    @Test
    fun outsideThePageIsNothing() {
        assertNull(desktop.toPage(320f, 500f))
        assertNull(BrowserGeometry(0f, 0f, 0f, 0f).toPage(1f, 1f))
    }

    @Test
    fun zoomKeepsThePointUnderTheFingers() {
        // A 640 × 300 view: the half-size page (400 px tall) already scrolls.
        val short = BrowserGeometry(640f, 300f, 1280f, 800f).clamped()
        assertEquals(640f to 300f, short.toPage(320f, 150f))
        val z = short.zoomBy(2f, 320f, 150f)
        assertEquals(2f, z.zoom, eps)
        assertEquals(1f, z.scale, eps)
        // The page point under (320, 150) is still 640, 300.
        val (cx, cy) = z.toPage(320f, 150f)!!
        assertEquals(640f, cx, eps)
        assertEquals(300f, cy, eps)
        // A page shorter than the view stays at the top while zooming.
        assertEquals(0f, desktop.zoomBy(2f, 320f, 200f).y, eps)
    }

    @Test
    fun zoomStaysWithinItsLimits() {
        assertEquals(1f, desktop.zoomBy(0.2f, 0f, 0f).zoom, eps)
        assertEquals(BrowserGeometry.MAX_ZOOM, desktop.zoomBy(50f, 0f, 0f).zoom, eps)
    }

    @Test
    fun panStaysWithinTheEdges() {
        val z = desktop.zoomBy(2f, 0f, 0f)   // 1280 × 800 shown in a 640 × 1000 view
        val right = z.panBy(-10_000f, 0f)
        assertEquals(-640f, right.x, eps)
        assertEquals(1280f to 0f, right.toPage(640f, 0f))
        // Shorter than the view: it stays at the top.
        assertEquals(0f, z.panBy(0f, -300f).y, eps)
        assertEquals(0f, z.panBy(5_000f, 0f).x, eps)
    }

    @Test
    fun aNarrowPageIsCentredAndATallOneScrolls() {
        // A 412 × 2000 page in a 412 × 800 view: full width, panning down to its end.
        val tall = BrowserGeometry(412f, 800f, 412f, 2000f).clamped()
        assertEquals(1f, tall.scale, eps)
        assertEquals(-1200f, tall.panBy(0f, -5_000f).y, eps)
        // Fit width wider than the page, the zoomed-out view is centred once the view is wider than the page shown.
        val wide = BrowserGeometry(1000f, 400f, 1280f, 800f).clamped()
        assertEquals(0f, wide.x, eps)
        assertEquals(0f, wide.y, eps)
    }

    @Test
    fun aDragScrollsTheOtherWayInCssPixels() {
        // Dragging up 100 view px at half size scrolls down 200 CSS px.
        assertEquals(0f to 200f, desktop.scrollBy(0f, -100f))
        assertEquals(-40f to 0f, desktop.zoomBy(2f, 0f, 0f).scrollBy(40f, 0f))
    }

    @Test
    fun fitToScreenIsTheViewInDp() {
        assertEquals(412 to 700, BrowserGeometry.fitSize(1082f, 1838f, 2.625f))
    }

    @Test
    fun resizingKeepsItInside() {
        val z = desktop.zoomBy(3f, 600f, 300f)
        val r = z.resized(640f, 1000f, 412f, 800f)
        assertEquals(r, r.clamped())
        assertEquals(1f, r.fit().zoom, eps)
    }

    @Test
    fun mapsTheKeysThatTypeNoText() {
        assertEquals(BrowserInput.Key("Backspace", "Backspace"), BrowserInput.keyFor(KeyEvent.KEYCODE_DEL))
        assertEquals(BrowserInput.Key("Enter", "Enter", "\r"), BrowserInput.keyFor(KeyEvent.KEYCODE_ENTER))
        assertEquals("Tab", BrowserInput.keyFor(KeyEvent.KEYCODE_TAB)!!.key)
        assertEquals("ArrowLeft", BrowserInput.keyFor(KeyEvent.KEYCODE_DPAD_LEFT)!!.code)
        assertEquals("ArrowDown", BrowserInput.keyFor(KeyEvent.KEYCODE_DPAD_DOWN)!!.key)
        assertEquals("Delete", BrowserInput.keyFor(KeyEvent.KEYCODE_FORWARD_DEL)!!.key)
        assertNull(BrowserInput.keyFor(KeyEvent.KEYCODE_A))
    }

    @Test
    fun aKeyIsDownThenUpWithItsTextOnlyGoingDown() {
        val (down, up) = BrowserInput.press(BrowserInput.ENTER)
        assertEquals("\"\\r\"", down["text"].toString())
        assertEquals("\"\"", up["text"].toString())
        assertEquals("\"up\"", up["action"].toString())
    }

    @Test
    fun modifiersAreCdpBits() {
        assertEquals(BrowserInput.CTRL or BrowserInput.SHIFT, BrowserInput.modifiers(KeyEvent.META_CTRL_ON or KeyEvent.META_SHIFT_ON))
        assertEquals(0, BrowserInput.modifiers(0))
    }

    @Test
    fun anAddressBecomesAUrl() {
        assertEquals("https://shop.example", BrowserInput.address(" shop.example "))
        assertEquals("http://192.168.1.10/", BrowserInput.address("http://192.168.1.10/"))
        assertEquals("https://duckduckgo.com/?q=aa+batteries", BrowserInput.address("aa batteries"))
    }

    @Test
    fun resizeStaysWithinWhatTheServerTakes() {
        val r = BrowserInput.resize(200, 5000)
        assertEquals("320", r["width"].toString())
        assertEquals("1600", r["height"].toString())
    }
}
