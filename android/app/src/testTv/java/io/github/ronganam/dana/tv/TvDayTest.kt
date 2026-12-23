package io.github.ronganam.dana.tv

import io.github.ronganam.dana.data.network.NowApi
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test
import java.time.LocalTime

/** The TV's day column, from the server's day fixture: anyone in the room can read it. */
class TvDayTest {
    @Test
    fun titlesAndTimesAndOnlyACountOfWhatAsks() {
        val fixture = javaClass.classLoader!!.getResource("day_web.json")!!.readText().trimEnd().dropLast(1)
        val p = NowApi.parse(fixture + """,
            "items":[{"id":"notif:n-gal","kind":"notification","title":"Are you coming?","primary":{"action":"reply","label":"Reply","client":true}},
                     {"id":"task:t-fired","kind":"reminder","title":"Send the form","primary":{"action":"done","label":"Done"}}]}""")
        val day = TvDay.of(p, LocalTime.of(17, 5))
        assertEquals(2, day.asks)
        assertEquals("Planning", day.now.first().title)
        assertEquals(listOf("Gal's birthday", "Pay the building fee", "1:1 with Noa", "Call the garage"), day.ahead.map { it.title })
        assertEquals(6, day.more)
        assertTrue(day.tomorrow.isNotEmpty())
        assertFalse(day.toString().contains("Are you coming?"))
    }
}
