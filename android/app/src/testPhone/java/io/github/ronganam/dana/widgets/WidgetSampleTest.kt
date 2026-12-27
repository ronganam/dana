package io.github.ronganam.dana.widgets

import org.junit.Assert.assertEquals
import org.junit.Test

/** The widget picker's made-up day has to say something on every widget. */
class WidgetSampleTest {
    @Test fun theSampleFillsEachWidget() {
        val s = WidgetSample.state()
        assertEquals(listOf("home", "home"), WidgetDay.next(s.payload, s.now).map { it.title })
        assertEquals(3, WidgetDay.track(s.payload?.line, s.now)?.blocks?.size)
        assertEquals(2, WidgetDay.needs(s.payload).size)
    }
}
