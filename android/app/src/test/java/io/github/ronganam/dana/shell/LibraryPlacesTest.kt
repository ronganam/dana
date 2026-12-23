package io.github.ronganam.dana.shell

import io.github.ronganam.dana.data.models.AddonScreenEntry
import io.github.ronganam.dana.data.models.NavPage
import io.github.ronganam.dana.data.network.ApiJson
import io.github.ronganam.dana.data.screens.ScreensApi
import io.github.ronganam.dana.ui.shell.LibraryPlaces
import io.github.ronganam.dana.ui.viewmodels.LibraryItem
import kotlinx.serialization.json.jsonObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

/** The Library's list in the web's order, with the server's few words (`server/tests/fixtures/addons_web.json`). */
class LibraryPlacesTest {
    private val items = listOf(
        LibraryItem.CALLS, LibraryItem.HOME, LibraryItem.PEOPLE, LibraryItem.WATCHING, LibraryItem.REMINDERS, LibraryItem.JOBS, LibraryItem.ABOUT
    )

    private fun names(l: List<LibraryPlaces.Entry>) = l.map { it.screen?.title ?: it.item!!.label }

    @Test
    fun readsThePagesOfTheNavigation() {
        val text = LibraryPlacesTest::class.java.classLoader!!.getResource("addons_web.json")!!.readText()
        val body = ApiJson.parseToJsonElement(text).jsonObject.getValue("list_admin").jsonObject.getValue("body")
        val pages = ScreensApi.pages(body)
        assertTrue(NavPage("watches", 25, "What Dana looks out for") in pages)
        assertTrue("words may be missing", NavPage("shopping", 10, "") in pages)
        assertTrue("a page with no place is none", pages.none { it.id == "board" })
        assertEquals("What Dana looks out for", LibraryPlaces.list(items, emptyList(), pages).single { it.item == LibraryItem.WATCHING }.text)
    }

    @Test
    fun addonScreensStandAmongTheAppsOwnByOrderThenName() {
        val screens = listOf(
            AddonScreenEntry("style", "style", "How you write", order = 61),
            AddonScreenEntry("essentials", "noticed", "What Dana noticed", text = "What Dana told you by herself", order = 29),
            AddonScreenEntry("matters", "matters", "Open matters", order = 27), AddonScreenEntry("a", "b", "Allergies", order = 40),
        )
        val list = LibraryPlaces.list(items, screens, emptyList())
        assertEquals(
            listOf("Reminders", "Jobs", "Watching", "Open matters", "What Dana noticed", "Allergies", "People", "About you", "How you write", "Calls", "Home controls"),
            names(list)
        )
        assertEquals("What Dana told you by herself", list[4].text)
        // The server's order wins over the app's own.
        assertEquals("Calls", names(LibraryPlaces.list(items, screens, listOf(NavPage("calls", 1, "")))).first())
    }
}
