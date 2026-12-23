package io.github.ronganam.dana.ui.shell

import io.github.ronganam.dana.data.models.AddonScreenEntry
import io.github.ronganam.dana.data.models.NavPage
import io.github.ronganam.dana.ui.viewmodels.LibraryItem

/**
 * The Library's main list in the web's order (`server/static/app-places.js`): the app's own screens stand where
 * the web page for the same thing does, the add-ons' screens among them, by `order` then name; what only the
 * phone has comes last. The few words under a name are the server's too.
 */
object LibraryPlaces {

    /** A row of the list: one of the app's [item]s, or an add-on's [screen]; [text] may be "". */
    data class Entry(val item: LibraryItem?, val screen: AddonScreenEntry?, val text: String)

    /** The web page an item is, and its order until the server answered (or while its add-on is off). */
    private val PAGES = mapOf(
        LibraryItem.REMINDERS to NavPage("tasks", 5, ""), LibraryItem.SHOPPING to NavPage("shopping", 10, ""),
        LibraryItem.MONEY to NavPage("money", 20, ""), LibraryItem.JOBS to NavPage("jobs", 22, ""),
        LibraryItem.WATCHING to NavPage("watches", 25, ""), LibraryItem.PEOPLE to NavPage("people", 40, ""),
        LibraryItem.PROJECTS to NavPage("projects", 50, ""), LibraryItem.ABOUT to NavPage("memory", 60, ""),
        LibraryItem.BROWSER to NavPage("browser", 70, ""), LibraryItem.CALLS to NavPage("calls", 90, ""),
    )

    fun list(items: List<LibraryItem>, screens: List<AddonScreenEntry>, pages: List<NavPage>): List<Entry> {
        val served = pages.associateBy { it.id }
        val own = items.map { i ->
            val page = PAGES[i]?.let { served[it.id] ?: it }
            Triple(page?.order ?: Int.MAX_VALUE, i.label, Entry(i, null, page?.text.orEmpty()))
        }
        val described = screens.map { Triple(it.order, it.title, Entry(null, it, it.text.trim())) }
        return (own + described).sortedWith(compareBy({ it.first }, { it.second.lowercase() })).map { it.third }
    }
}
