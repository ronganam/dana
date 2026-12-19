package io.github.ronganam.dana.connector

import io.github.ronganam.dana.data.connector.ConnectorApi
import io.github.ronganam.dana.data.connector.ConnectorState
import io.github.ronganam.dana.data.connector.ConnectorWords
import io.github.ronganam.dana.data.network.ApiJson
import io.github.ronganam.dana.data.network.ApiService
import kotlinx.coroutines.runBlocking
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.boolean
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
import okhttp3.mockwebserver.MockResponse
import okhttp3.mockwebserver.MockWebServer
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test
import java.time.ZoneId
import java.time.ZonedDateTime
import java.util.concurrent.TimeUnit

/**
 * Settings → Connected apps against the server's own captures (`connector_cloud_web.json`: the
 * apps, one of each kind, and the switch's `state`; `connector_web.json` `apps`), so a payload
 * change that breaks the page fails here.
 */
class ConnectedAppsContractTest {
    private fun fixture(name: String): JsonObject = ApiJson.parseToJsonElement(javaClass.classLoader!!.getResource(name)!!.readText()).jsonObject

    private val now = ZonedDateTime.of(2026, 12, 17, 12, 0, 0, 0, ZoneId.of("Asia/Jerusalem"))

    @Test fun theAppsOfEachKindDecode() {
        val root = fixture("connector_cloud_web.json")
        val apps = ConnectorApi.parseApps(root.getValue("apps").jsonObject)
        assertFalse(apps.paused)
        assertEquals(listOf("Claude Code", "Claude on the phone", "Claude acts", "Claude"), apps.apps.map { it.name })
        val local = apps.apps.first { it.kind == "local" }
        val cloud = apps.apps.first { it.kind == "cloud" && it.level == "act" }
        assertFalse(local.cloud)
        assertTrue(cloud.cloud)
        assertEquals("on", cloud.state)
        assertEquals("Reads and acts · on your network · never used", ConnectorWords.appLine(local, now))
        assertEquals("Reads and acts · over the internet · never used", ConnectorWords.appLine(cloud, now))
        assertEquals("On", ConnectorWords.stateWords(cloud, switchedOff = false))
        assertEquals("Paused", ConnectorWords.stateWords(cloud, switchedOff = true))
        assertEquals("4 apps · all on", ConnectorWords.hubLine(apps))
        assertEquals("Paused · no app can use Dana", ConnectorWords.hubLine(apps.copy(paused = true)))

        // The older capture (local apps, used once) reads the same way.
        val used = ConnectorApi.parseApps(fixture("connector_web.json").getValue("apps").jsonObject).apps.first()
        assertEquals("Tasks only", used.name)
        assertTrue(ConnectorWords.appLine(used, now).startsWith("Reads and acts · on your network · used "))
    }

    @Test fun appsOverTheInternetReadOnlyAsTheServerSays() {
        val root = fixture("connector_cloud_web.json")
        // While the server lets them act, there is nothing to say.
        assertNull(ConnectorApi.parseApps(root.getValue("apps").jsonObject).cloudReadsOnly)
        val apps = ConnectorApi.parseApps(root.getValue("reads_only").jsonObject)
        assertTrue(apps.cloudReadsOnly!!.startsWith("Apps over the internet only read"))
        val chosen = apps.apps.first { it.name == "Claude acts" }
        assertEquals("read", chosen.level)
        assertTrue(chosen.levelNote!!.isNotBlank())
        assertTrue(ConnectorWords.appLine(chosen, now).startsWith("Reads only for now · over the internet · "))
        val local = apps.apps.first { it.kind == "local" }
        assertNull(local.levelNote)
        assertTrue(ConnectorWords.appLine(local, now).startsWith("Reads and acts · on your network"))
        // One chosen to act like Dana reads only for now too, and the note names its own level.
        val likeDana = apps.apps.first { it.name == "Claude like Dana" }
        assertEquals("read", likeDana.level)
        assertTrue(likeDana.levelNote!!.contains("Acts like Dana"))
        assertTrue(ConnectorWords.appLine(likeDana, now).startsWith("Reads only for now · over the internet · "))
        // In effect, the third level has its own words.
        assertTrue(ConnectorWords.appLine(likeDana.copy(level = "full", levelNote = null), now).startsWith("Acts like Dana · over the internet · "))
    }

    @Test fun theSwitchDecodesAndSaysWhoPausedIt() {
        val state = ConnectorApi.parseState(fixture("connector_cloud_web.json").getValue("state").jsonObject)
        assertFalse(state.paused)
        assertEquals("2026-12-17T09:30:00+02:00", state.changedAt)
        assertNull(state.changedBy)
        assertEquals(37, state.refusedToday)
        assertEquals(412, state.refusedWeek)
        // Off: nothing to say.
        assertNull(ConnectorWords.pausedBy(state, "u1", now))

        val on = state.copy(paused = true)
        assertEquals("Paused on the server today 09:30", ConnectorWords.pausedBy(on, "u1", now))
        assertEquals("You paused them today 09:30", ConnectorWords.pausedBy(on.copy(changedBy = "u1"), "u1", now))
        assertEquals("Another admin paused them today 09:30", ConnectorWords.pausedBy(on.copy(changedBy = "u2"), "u1", now))
    }

    @Test fun turningTheSwitchPutsItAndAMemberIsRefused() = runBlocking {
        val state = fixture("connector_cloud_web.json").getValue("state").jsonObject
        MockWebServer().use { server ->
            server.enqueue(MockResponse().setResponseCode(200).setBody(state.toString()))
            server.enqueue(MockResponse().setResponseCode(403).setBody("""{"error": "Forbidden"}"""))
            server.start()
            val api = ApiService(server.url("").toString().trimEnd('/'), "tok")
            val back: ConnectorState = api.connector.setPaused(true)
            val req = server.takeRequest(5, TimeUnit.SECONDS)!!
            assertEquals("PUT", req.method)
            assertEquals("/api/connector/state", req.path)
            assertTrue(ApiJson.parseToJsonElement(req.body.readUtf8()).jsonObject.getValue("paused").jsonPrimitive.boolean)
            assertFalse(back.paused)
            // A member: the state route answers 403, so the page has no switch.
            assertNull(api.connector.state())
        }
    }
}
