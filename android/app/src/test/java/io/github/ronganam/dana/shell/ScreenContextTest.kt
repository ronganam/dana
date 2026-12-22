package io.github.ronganam.dana.shell

import io.github.ronganam.dana.ui.viewmodels.LibraryItem
import io.github.ronganam.dana.ui.viewmodels.SettingsPage
import io.github.ronganam.dana.ui.viewmodels.Place
import io.github.ronganam.dana.ui.viewmodels.ScreenContext
import io.github.ronganam.dana.ui.viewmodels.ScreenRef
import io.github.ronganam.dana.ui.viewmodels.ShellController
import io.github.ronganam.dana.ui.viewmodels.ShellSnapshot
import io.github.ronganam.dana.ui.viewmodels.ThreadContext
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Test

class ScreenContextTest {

    @Test
    fun nowItemsMapToKinds() {
        assertEquals("suggestion" to "12", ScreenContext.fromNowItem("sug:12", null, null))
        assertEquals("task" to "t1", ScreenContext.fromNowItem("task:t1", "task", "t1"))
        assertEquals("notification" to "88", ScreenContext.fromNowItem("notif:88", "notification", "88"))
        assertEquals("call" to "c7", ScreenContext.fromNowItem("x:1", "call", "c7"))
        // Approvals (their thread) and checks carry nothing.
        assertNull(ScreenContext.fromNowItem("approval:main", "thread", "main"))
        assertNull(ScreenContext.fromNowItem("check:push", "check", "push"))
    }

    @Test
    fun shellStateMapsToScreen() {
        assertEquals(
            ScreenRef("suggestion", "12", "Call the garage"),
            ScreenContext.forShell(ShellSnapshot(Place.DAY, nowItem = ShellSnapshot.NowPick("sug:12", "Call the garage", "call", "c1")))
        )
        assertEquals(ScreenRef("task", "t1", "לקנות חלב"), ScreenContext.forShell(ShellSnapshot(Place.LIBRARY, library = LibraryItem.REMINDERS, reminder = "t1" to "לקנות חלב")))
        assertEquals(
            ScreenRef("notification", "n9", "WhatsApp"),
            ScreenContext.forShell(ShellSnapshot(Place.MESSAGES, notifApp = ShellSnapshot.NotifPick("com.whatsapp", "WhatsApp", "n9")))
        )
        assertNull(ScreenContext.forShell(ShellSnapshot(Place.MESSAGES, notifApp = ShellSnapshot.NotifPick("com.whatsapp", "WhatsApp", null))))
        assertEquals(ScreenRef("call", "c1", "Mom"), ScreenContext.forShell(ShellSnapshot(Place.LIBRARY, library = LibraryItem.CALLS, call = "c1" to "Mom")))
        assertEquals(ScreenRef("person", "p1", "Gal"), ScreenContext.forShell(ShellSnapshot(Place.LIBRARY, library = LibraryItem.PEOPLE, person = "p1" to "Gal")))
        // The weekly review is a full page over the shell: it stands for the screen, whatever place is under it.
        assertEquals("review", ScreenContext.forShell(ShellSnapshot(Place.DAY, fullPage = io.github.ronganam.dana.ui.viewmodels.FullPage.REVIEW, reviewId = "w46"))?.kind)
        assertNull(ScreenContext.forShell(ShellSnapshot(Place.LIBRARY, library = LibraryItem.CALLS, call = "c1" to "Mom", fullPage = io.github.ronganam.dana.ui.viewmodels.FullPage.MORNING)))
        // A person picked earlier doesn't count while Calls is open.
        assertNull(ScreenContext.forShell(ShellSnapshot(Place.LIBRARY, library = LibraryItem.CALLS, person = "p1" to "Gal")))
        assertNull(ScreenContext.forShell(ShellSnapshot(Place.LIBRARY, library = LibraryItem.ABOUT)))
    }

    @Test
    fun effectiveContextRules() {
        val a = ScreenRef("task", "1")
        val b = ScreenRef("task", "2")
        // Cover: only the pin counts.
        assertEquals(a, ScreenContext.effective(true, b, a, b, null))
        assertNull(ScreenContext.effective(true, b, null, null, null))
        // Unfolded: the pin wins while the screen hasn't changed, then the screen.
        assertEquals(a, ScreenContext.effective(false, b, a, b, null))
        assertEquals(b, ScreenContext.effective(false, b, a, null, null))
        // Dropped stays dropped until the screen shows something else.
        assertNull(ScreenContext.effective(false, b, null, null, b))
        assertEquals(a, ScreenContext.effective(false, a, null, null, b))
    }

    @Test
    fun coverPinsWhatIsOpenWhenTheThreadOpensAndForgetsItOnClose() {
        val shell = ShellController(titleFor = { _, id -> "Title $id" })
        shell.setStackedLayout(true)
        shell.setLive(ScreenRef("task", "t1", "Milk"))
        assertNull("the cover shows nothing until the thread opens", shell.screen.value)
        shell.openThread()
        assertEquals(ScreenRef("task", "t1", "Milk"), shell.screen.value)
        shell.closeThread()
        assertNull(shell.screen.value)
        // "Ask Dana about this" pins with a looked-up title.
        shell.openThread(ThreadContext("call", "c1"))
        assertEquals(ScreenRef("call", "c1", "Title c1"), shell.screen.value)
        shell.dropScreen()
        assertNull(shell.screen.value)
    }

    @Test
    fun unfoldedFollowsTheScreenAndTheDropLastsUntilItChanges() {
        val shell = ShellController()
        shell.setStackedLayout(false)
        shell.setLive(ScreenRef("task", "t1"))
        assertEquals("t1", shell.screen.value?.id)
        shell.dropScreen()
        assertNull(shell.screen.value)
        shell.setLive(ScreenRef("task", "t2"))
        assertEquals("t2", shell.screen.value?.id)
        // A deep-link pin wins until the screen moves on.
        shell.openThread(ThreadContext("call", "c9", "Mom"))
        assertEquals("c9", shell.screen.value?.id)
        shell.setLive(ScreenRef("task", "t3"))
        assertEquals("t3", shell.screen.value?.id)
    }

    @Test
    fun backFromSettingsPopsItsPageThenGoesToTheLibrary() {
        val shell = ShellController()
        shell.openRoute("settings")
        assertEquals(LibraryItem.SETTINGS, shell.library.value)
        shell.openSettingsPage(SettingsPage.APP_RULES)
        shell.openSettingsPage(SettingsPage.APP_RULE, app = "com.example.chat")
        shell.clearPick()
        assertEquals(SettingsPage.APP_RULES, shell.settingsPage)
        assertNull(shell.settingsApp)
        shell.clearPick()
        assertNull(shell.settingsPage)
        assertEquals(LibraryItem.SETTINGS, shell.library.value)
        shell.clearPick()
        assertNull(shell.library.value)
        // Signals, What Dana did and the setup, opened from Settings, return there.
        shell.selectLibrary(LibraryItem.SETTINGS)
        shell.selectLibrary(LibraryItem.SIGNALS)
        shell.clearPick()
        assertEquals(LibraryItem.SETTINGS, shell.library.value)
        shell.openFrom(LibraryItem.SETTINGS, LibraryItem.ACTIONS)
        shell.clearPick()
        assertEquals(LibraryItem.SETTINGS, shell.library.value)
        shell.openFrom(LibraryItem.ABOUT, LibraryItem.SETUP)
        shell.clearPick()
        assertEquals(LibraryItem.ABOUT, shell.library.value)
        shell.selectLibrary(LibraryItem.MEMORY)
        shell.clearPick()
        assertEquals(LibraryItem.ABOUT, shell.library.value)
    }

    @Test
    fun routesReachTheirPlaces() {
        val shell = ShellController()
        shell.openRoute("notifications")
        assertEquals(Place.MESSAGES, shell.place.value)
        shell.openRoute("now")
        shell.openRoute("inbox")
        assertEquals(Place.MESSAGES, shell.place.value)
        // Every older route and shortcut lands on its screen, now in the Library.
        mapOf(
            "tasks" to LibraryItem.REMINDERS, "reminders" to LibraryItem.REMINDERS, "watching" to LibraryItem.WATCHING, "watches" to LibraryItem.WATCHING,
            "shopping" to LibraryItem.SHOPPING, "money" to LibraryItem.MONEY, "calls" to LibraryItem.CALLS, "people" to LibraryItem.PEOPLE,
            "settings" to LibraryItem.SETTINGS, "setup" to LibraryItem.SETUP, "jobs/12" to LibraryItem.JOBS, "projects" to LibraryItem.PROJECTS
        ).forEach { (route, item) ->
            shell.openRoute("now")
            assertEquals(Place.DAY, shell.place.value)
            shell.openRoute(route)
            assertEquals(route, Place.LIBRARY, shell.place.value)
            assertEquals(route, item, shell.library.value)
        }
        // Back returns to the Library's list.
        shell.clearPick(Place.LIBRARY)
        assertNull(shell.library.value)
    }

    @Test
    fun aReminderOpensInTheLibraryAndBackLeavesItFirst() {
        val shell = ShellController()
        shell.openReminder("t1")
        assertEquals(Place.LIBRARY, shell.place.value)
        assertEquals(LibraryItem.REMINDERS, shell.library.value)
        assertEquals("t1", shell.reminder.value?.id)
        shell.clearPick()
        assertNull(shell.reminder.value)
        assertNull(shell.library.value)
    }

    @Test
    fun whatTheDayOpensComesBackToTheDay() {
        val shell = ShellController()
        shell.fromDay { shell.openReminder("t1") }
        assertEquals(ShellController.DayReturn.ITEM, shell.dayReturn)
        assertEquals(true, shell.backToDay())
        assertEquals(Place.DAY, shell.place.value)
        assertNull(shell.library.value)
        assertNull(shell.reminder.value)
        shell.fromDay(item = false) { shell.openRoute("actions") }
        shell.clearPick()
        assertEquals(Place.DAY, shell.place.value)
        shell.fromDay(item = false) { shell.openRoute("loops") }
        shell.clearPick()
        assertEquals(Place.DAY, shell.place.value)
        // Going somewhere else forgets it.
        shell.fromDay { shell.openReminder("t1") }
        shell.go(Place.LIBRARY)
        assertEquals(Place.LIBRARY, shell.place.value)
        assertEquals(false, shell.backToDay())
    }

    @Test
    fun projectsCarryTheirOwnContext() {
        val ref = ScreenRef("project", "p1", "Kitchen")
        assertEquals(ref, ScreenContext.forShell(ShellSnapshot(Place.LIBRARY, library = LibraryItem.PROJECTS, placeRef = ref)))
        assertNull(ScreenContext.forShell(ShellSnapshot(Place.LIBRARY, library = LibraryItem.WATCHING)))
    }
}
