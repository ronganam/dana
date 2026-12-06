package io.github.ronganam.dana.now

import io.github.ronganam.dana.data.models.HaEntity
import io.github.ronganam.dana.data.models.HomeTile
import io.github.ronganam.dana.data.network.ApiJson
import io.github.ronganam.dana.data.network.HomeApi
import io.github.ronganam.dana.data.network.HttpResult
import io.github.ronganam.dana.data.network.NowApi
import io.github.ronganam.dana.ui.screens.now.HomeGlyph
import io.github.ronganam.dana.ui.screens.now.HomeModel
import kotlinx.serialization.json.JsonObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

/** Now's Home section against `server/tests/fixtures/ha_pinned_web.json`, and its pure rules. */
class HomeModelTest {

    private val fixture: JsonObject by lazy {
        ApiJson.parseToJsonElement(javaClass.classLoader!!.getResource("ha_pinned_web.json")!!.readText()) as JsonObject
    }

    @Test
    fun parsesThePinnedPayload() {
        val home = HomeApi.parse(fixture.getValue("pinned").toString())
        assertTrue(home.reachable)
        assertFalse(home.custom)
        assertEquals(listOf("cover.blinds", "climate.ac", "light.hall", "light.kitchen", "switch.kettle", "media_player.living_tv"), home.pinned.map { it.entityId })
        val ac = home.pinned[1]
        assertEquals("AC", ac.name)
        assertEquals(false, ac.canToggle)
        assertEquals(25.5, ac.currentTemperature!!, 0.0)
        assertEquals("mdi:kettle", home.pinned[4].icon)
        assertEquals(false, home.pinned[2].isOn)
    }

    @Test
    fun parsesTheToggleAnswer() {
        val tile = HomeApi.parseToggle(fixture.getValue("toggle").toString())!!
        assertEquals("light.hall", tile.entityId)
        assertEquals(true, tile.isOn)
        assertEquals("on", tile.state)
    }

    @Test
    fun nowCarriesHomeWithReadingsAndUnknownIds() {
        val payload = NowApi.parse("""{"items": [], "home": ${fixture.getValue("now_home")}}""")
        val home = payload.home!!
        assertTrue(home.custom)
        val (temp, kitchen, gone) = home.pinned
        assertNull(temp.isOn)
        assertEquals("°C", temp.unit)
        assertEquals("21.5 °C", HomeModel.stateWords(temp))
        assertEquals("On", HomeModel.stateWords(kitchen))
        assertTrue(gone.unavailable)
        assertEquals("Not available", HomeModel.stateWords(gone))
        // Without the addon there is no `home` key.
        assertNull(NowApi.parse("""{"items": []}""").home)
    }

    @Test
    fun nowCarriesTodayWithoutATime() {
        val payload = NowApi.parse(
            """{"day": {"slots": [], "today": [{"title": "Robin's birthday", "kind": "event", "all_day": true, "event_id": "e1"},
               {"title": "Pay the electricity", "kind": "reminder", "task_id": "t1"}]}}"""
        )
        assertEquals(listOf("Robin's birthday", "Pay the electricity"), payload.dayToday.map { it.title })
        assertTrue(payload.dayToday[0].allDay)
        assertEquals("t1", payload.dayToday[1].taskId)
    }

    private fun tile(domain: String, state: String, isOn: Boolean?, canToggle: Boolean = true, temp: Double? = null) =
        HomeTile("$domain.x", "Hall", domain, state, isOn, canToggle, currentTemperature = temp)

    @Test
    fun stateInWords() {
        assertEquals("Open", HomeModel.stateWords(tile("cover", "open", true)))
        assertEquals("Playing", HomeModel.stateWords(tile("media_player", "playing", true)))
        assertEquals("Cool · 25.5°", HomeModel.stateWords(tile("climate", "cool", true, false, 25.5)))
        assertEquals("Off", HomeModel.stateWords(tile("climate", "off", false, false)))
        assertEquals("Heat cool", HomeModel.stateWords(tile("climate", "heat_cool", true, false)))
    }

    @Test
    fun aTapFlipsTheTileAndLeavesAReceipt() {
        val off = tile("light", "off", false)
        val on = HomeModel.toggled(off)
        assertEquals(true, on.isOn)
        assertEquals("on", on.state)
        assertEquals("Turned on ⁨Hall⁩", HomeModel.receipt(on))
        val closed = HomeModel.toggled(tile("cover", "open", true))
        assertEquals("closed", closed.state)
        assertEquals("Closed ⁨Hall⁩", HomeModel.receipt(closed))
        assertEquals("paused", HomeModel.toggled(tile("media_player", "playing", true)).state)
        assertEquals("Couldn't switch ⁨Hall⁩: Home Assistant didn't answer.", HomeModel.failure(off, HomeApi.HA_DOWN))
    }

    @Test
    fun aRefusedToggleSaysItPlainly() {
        assertEquals("Home Assistant didn't answer.", HomeApi.failure(HttpResult(502, """{"error": "unreachable", "detail": "Home Assistant didn't answer."}""")))
        assertEquals(HomeApi.HA_DOWN, HomeApi.failure(HttpResult(502, """{"error": "unreachable", "detail": "httpx.ConnectError: Traceback Exception"}""")))
        assertEquals("That can't be switched from here.", HomeApi.failure(HttpResult(400, """{"error": "climate has no toggle"}""")))
    }

    @Test
    fun overridesLayOverThePayload() {
        val home = HomeApi.parse(fixture.getValue("pinned").toString())
        val hall = home.pinned.first { it.entityId == "light.hall" }
        val merged = HomeModel.merged(home, mapOf("light.hall" to HomeModel.toggled(hall)))!!
        assertEquals(true, merged.pinned.first { it.entityId == "light.hall" }.isOn)
        assertEquals(home.pinned.size, merged.pinned.size)
    }

    @Test
    fun columnsByWidth() {
        assertEquals(2, HomeModel.columns(523f))  // a foldable's cover
        assertEquals(2, HomeModel.columns(360f))  // a small phone
        assertEquals(3, HomeModel.columns(690f))  // unfolded beside the thread
        assertEquals(5, HomeModel.columns(1000f))
    }

    @Test
    fun editSheetLists() {
        val all = listOf(
            HaEntity("switch.kettle", "Kettle", "switch", "off"),
            HaEntity("light.b", "Bedroom", "light", "off"),
            HaEntity("light.a", "attic", "light", "on"),
            HaEntity("light.gone", "Gone", "light", "unavailable"),
            HaEntity("sensor.t", "Temp", "sensor", "20")
        )
        assertEquals(listOf("light.a", "light.b"), HomeModel.addable(all, listOf("switch.kettle")).map { it.entityId })
        assertEquals(listOf("b", "a", "c"), HomeModel.moved(listOf("a", "b", "c"), 1, -1))
        assertEquals(listOf("a", "b", "c"), HomeModel.moved(listOf("a", "b", "c"), 0, -1))
        assertEquals(HomeGlyph.COVER, HomeModel.glyph("cover"))
        assertEquals(60, HomeModel.brightnessPercent(HaEntity("light.a", "A", "light", "on", brightness = 153)))
    }
}
