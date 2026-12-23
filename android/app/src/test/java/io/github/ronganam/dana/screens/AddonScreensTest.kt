package io.github.ronganam.dana.screens

import io.github.ronganam.dana.data.models.AddonScreenList
import io.github.ronganam.dana.data.models.ScreenActResult
import io.github.ronganam.dana.data.models.ScreenAction
import io.github.ronganam.dana.data.models.ScreenInput
import io.github.ronganam.dana.data.models.SCREEN_SCHEMA_VERSION
import io.github.ronganam.dana.data.network.ApiJson
import io.github.ronganam.dana.data.screens.ScreenForms
import io.github.ronganam.dana.data.screens.ScreensApi
import io.github.ronganam.dana.data.models.ScreenRef
import io.github.ronganam.dana.data.network.ApiService
import io.github.ronganam.dana.push.LiveActivities
import io.github.ronganam.dana.testing.ResourceTexts
import io.github.ronganam.dana.ui.viewmodels.AddonScreensController
import io.github.ronganam.dana.ui.viewmodels.ControllerContext
import io.github.ronganam.dana.ui.viewmodels.LibraryItem
import io.github.ronganam.dana.ui.viewmodels.ShellController
import io.github.ronganam.dana.ui.viewmodels.UserMessages
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.cancel
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.jsonObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

/** Add-on screens: the server's own wire fixture (`server/tests/fixtures/screens_web.json`) and the form logic. */
class AddonScreensTest {

    private val fixture: JsonObject by lazy {
        val text = AddonScreensTest::class.java.classLoader!!.getResource("screens_web.json")!!.readText()
        ApiJson.parseToJsonElement(text).jsonObject
    }

    @Test
    fun readsTheListOfScreens() {
        val list = ApiJson.decodeFromJsonElement(AddonScreenList.serializer(), fixture.getValue("list"))
        assertEquals(SCREEN_SCHEMA_VERSION, list.version)
        val e = list.screens.single()
        assertEquals("garden", e.addon)
        assertEquals("beds", e.id)
        assertEquals("Garden", e.title)
        assertEquals("sprout", e.icon)
        assertEquals("Your beds", e.text)
    }

    @Test
    fun readsAScreenWithEveryKindOfRowAndInput() {
        val s = ScreensApi.parse(fixture.getValue("screen"))
        assertEquals("Garden", s.title)
        assertEquals("Season: spring", s.subtitle)
        assertEquals(60, s.refresh)
        assertEquals("add", s.primary!!.action)
        assertTrue(s.primary!!.usable)
        val rows = s.sections[0].rows
        assertEquals("ערוגת עגבניות", rows[0].title)
        assertEquals("Fine", rows[0].trailing!!.state)
        assertEquals("good", rows[0].trailing!!.tone)
        assertEquals("bed", rows[0].open!!.screen)
        assertEquals(mapOf("id" to "1"), rows[0].open!!.params)
        assertEquals("HB", rows[1].initials)
        assertEquals("3 plants", rows[1].trailing!!.value)
        val dig = rows[1].menu.single()
        assertEquals("garden_dig_up", dig.tool)
        assertTrue(dig.destructive)
        assertTrue(dig.confirm.endsWith("Go ahead?"))
        assertEquals("garden_weed", rows[2].trailing!!.action!!.tool)
        // Every icon the server may send is one the phone has.
        rows.filter { it.icon.isNotBlank() }.forEach { assertTrue(it.icon, it.icon in LiveActivities.ICONS) }
        assertTrue(s.sections[1].text.startsWith("Water before nine"))
        val form = s.sections[2].form!!
        assertEquals(listOf("choice", "number", "toggle", "date", "time", "text"), form.inputs.map { it.type })
        assertEquals(listOf("spring", "autumn"), form.inputs[0].options.map { it.value })
        assertEquals("2", form.inputs[1].value)
        assertEquals("false", form.inputs[2].value)
        assertTrue(form.inputs[5].required)
        assertEquals("beds", form.submit!!.open!!.screen)
    }

    @Test
    fun aLongTextKeepsItsLinesFromTheServerAndBack() {
        val form = ScreensApi.parse(fixture.getValue("screen")).sections[3].form!!
        val notes = form.inputs[1]
        assertEquals("multiline", notes.type)
        assertEquals("Stake the tall ones.\nלהשקות לפני תשע", notes.value)
        assertEquals(form.inputs, ScreenForms.drawn(form.inputs))
        assertFalse(ScreenForms.needsUpdate(form.inputs))
        val written = ScreenForms.initialValues(form.inputs) + mapOf("bed" to "Herbs", "notes" to "שורה\n\nLine\n")
        val args = ScreenForms.argsFor(form.submit!!, form.inputs, written)
        assertEquals(JsonPrimitive("שורה\n\nLine\n"), args["notes"])
        assertEquals(JsonPrimitive("Herbs"), args["bed"])
    }

    @Test
    fun aFormThatNeedsAnInputTheAppCannotDrawIsNotSent() {
        val name = ScreenInput("name", "Name", required = true)
        val photo = ScreenInput("photo", "Photo", type = "photo")
        // An optional one is left out, and never sent as something it is not.
        assertEquals(listOf(name), ScreenForms.drawn(listOf(name, photo)))
        assertFalse(ScreenForms.needsUpdate(listOf(name, photo)))
        assertTrue(ScreenForms.needsUpdate(listOf(name, photo.copy(required = true))))
    }

    @Test
    fun readsTheDetailAndAnActionsAnswer() {
        val d = ScreensApi.parse(fixture.getValue("detail"))
        assertEquals("Mark it done?", d.primary!!.confirm)
        val r = ApiJson.decodeFromJsonElement(ScreenActResult.serializer(), fixture.getValue("result"))
        assertEquals("Marked done", r.message)
        assertNull(r.undoId)
    }

    @Test
    fun aLinkOpensAPlaceInDanaAndNothingElse() {
        // The server's own: "Open" on a row of the detail.
        val row = ScreensApi.parse(fixture.getValue("detail")).sections[0].rows[1]
        assertEquals("/money", row.trailing!!.action!!.path)
        assertTrue(row.trailing!!.action!!.usable)
        // An address outside, a page the app has no screen for, a bare word: no button.
        for (bad in listOf("https://shop.example/x", "//shop.example/x", "/garden_page", "money", "javascript:alert(1)", ""))
            assertFalse(bad, ScreenAction("Open", link = bad).usable)
    }

    @Test
    fun aScreensLinkIsOpenedOverItAndAnyOtherPlaceIsFollowed() {
        val scope = CoroutineScope(SupervisorJob() + Dispatchers.Default)
        try {
            val api = ApiService("http://127.0.0.1:9", "token")
            val screens = AddonScreensController(ControllerContext(scope, UserMessages(), ResourceTexts) { api })
            val followed = mutableListOf<String>()
            screens.open(ScreenRef("essentials", "noticed"))
            screens.press("essentials", ScreenAction("Open", link = "/screens/matters/matter?id=5&note=a%20b"), follow = { followed += it })
            val matter = ScreenRef("matters", "matter", mapOf("id" to "5", "note" to "a b"))
            assertEquals(listOf(ScreenRef("essentials", "noticed"), matter), screens.stack.value.map { it.ref })
            screens.press("matters", ScreenAction("Open", link = "/money"), follow = { followed += it })
            assertEquals(listOf("/money"), followed)
            // One that asks first is opened by Yes only.
            screens.press("matters", ScreenAction("Open", link = "/tasks", confirm = "Leave?"), follow = { followed += it })
            assertEquals(1, followed.size)
            screens.answer(true)
            assertEquals(listOf("/money", "/tasks"), followed)
            // Shown again (a fold): what was opened from it stays; another matter's link is another screen.
            screens.show(ScreenRef("essentials", "noticed"))
            assertEquals(2, screens.stack.value.size)
            screens.show(ScreenRef("matters", "matter", mapOf("id" to "6")))
            assertEquals(listOf("6"), screens.stack.value.map { it.ref.params["id"] })
        } finally {
            scope.cancel()
        }
    }

    @Test
    fun aNewerServersUnknownPartsAreDroppedNotFatal() {
        val s = ScreensApi.parse(ApiJson.parseToJsonElement(
            """{"version":2,"title":"T","sections":[{"rows":[{"title":"ok"},{"title":3,"trailing":"weird"}],"chart":{}}],
               "primary":{"label":"Go","play":"x"}}"""
        ))
        assertEquals(1, s.sections.single().rows.size)
        assertFalse(s.primary!!.usable)
        // A way to open something this build doesn't know: the button isn't drawn, its row and screen are.
        val odd = ScreensApi.parse(ApiJson.parseToJsonElement(
            """{"title":"T","primary":{"label":"Open","open":"/money"},"sections":[{"rows":[
                {"title":"The refund is late","trailing":{"action":{"label":"Open","open":"/money"}},
                 "menu":[{"label":"Open","open":"/money"},{"label":"Go","path":"/money"},{"label":"Less like this","action":"less"}]}]}]}"""
        ))
        assertFalse(odd.primary!!.usable)
        val row = odd.sections.single().rows.single()
        assertFalse(row.trailing!!.action!!.usable)
        assertEquals(listOf("Less like this"), row.menu.filter { it.usable }.map { it.label })
    }

    @Test
    fun formValuesAreTypedForActionsAndTextForScreens() {
        val inputs = listOf(
            ScreenInput("name", "Name", required = true),
            ScreenInput("every_days", "Every", type = "number", value = "3"),
            ScreenInput("wet", "Wet", type = "toggle", value = "true"),
        )
        val start = ScreenForms.initialValues(inputs)
        assertEquals(mapOf("name" to "", "every_days" to "3", "wet" to "true"), start)
        assertEquals(listOf("Name"), ScreenForms.missing(inputs, start))
        val values = start + ("name" to "בזיליקום")
        assertTrue(ScreenForms.missing(inputs, values).isEmpty())
        val act = ScreenAction("Add", action = "add", args = """{"kind":"raised"}""")
        val args = ScreenForms.argsFor(act, inputs, values)
        assertEquals(JsonPrimitive("raised"), args["kind"])
        assertEquals(JsonPrimitive("בזיליקום"), args["name"])
        assertEquals(JsonPrimitive(3L), args["every_days"])
        assertEquals(JsonPrimitive(true), args["wet"])
        val open = ScreenAction("Show", open = io.github.ronganam.dana.data.models.ScreenOpen("plants", mapOf("room" to "kitchen")))
        val ref = ScreenForms.openFor("showcase", open, inputs, values)!!
        assertEquals("plants", ref.id)
        assertEquals(mapOf("room" to "kitchen", "name" to "בזיליקום", "every_days" to "3", "wet" to "1"), ref.params)
        assertNull(ScreenForms.openFor("showcase", act, inputs, values))
    }

    @Test
    fun filtersAreReadAndApplyOverTheScreensParams() {
        val screen = ScreensApi.parse(fixture.getValue("screen"))
        val f = screen.filters!!
        assertEquals(listOf("from_bed", "to_bed", "when"), f.inputs.map { it.name })
        assertEquals(listOf("from_bed", "to_bed"), f.swap)
        assertEquals("ערוגה צפונית", f.inputs[0].options[0].hint)
        val values = ScreenForms.initialValues(f.inputs)
        val swapped = ScreenForms.swapped(values, f.swap)
        assertEquals("south", swapped["from_bed"])
        assertEquals("north", swapped["to_bed"])
        val ref = ScreenForms.filtered(io.github.ronganam.dana.data.models.ScreenRef("garden", "beds", mapOf("season" to "autumn")), f.inputs, swapped + ("when" to "later"))
        assertEquals(mapOf("season" to "autumn", "from_bed" to "south", "to_bed" to "north", "when" to "later"), ref.params)
    }

    @Test
    fun aChoiceSearchMatchesEveryWordInLabelOrHint() {
        val options = listOf(
            io.github.ronganam.dana.data.models.ScreenOption("1", "Tel Aviv-Savidor Center", "תל אביב סבידור מרכז"),
            io.github.ronganam.dana.data.models.ScreenOption("2", "Haifa-Hof HaKarmel (Razi'el)", "חיפה חוף הכרמל"),
        )
        assertEquals(listOf("1"), ScreenForms.matching(options, "aviv sav").map { it.value })
        assertEquals(listOf("2"), ScreenForms.matching(options, "חוף").map { it.value })
        assertEquals(listOf("2"), ScreenForms.matching(options, "raziel").map { it.value })
        assertEquals(2, ScreenForms.matching(options, "  ").size)
        assertTrue(ScreenForms.matching(options, "eilat").isEmpty())
    }

    @Test
    fun aDayReadsAsWords() {
        val today = java.time.LocalDate.of(2026, 12, 7)
        assertEquals("Today", io.github.ronganam.dana.ui.screens.addons.dayWords("2026-12-07", today))
        assertEquals("Tomorrow", io.github.ronganam.dana.ui.screens.addons.dayWords("2026-12-08", today))
        assertEquals("Wed 9 Dec", io.github.ronganam.dana.ui.screens.addons.dayWords("2026-12-09", today))
        assertEquals("", io.github.ronganam.dana.ui.screens.addons.dayWords("soon", today))
    }

    @Test
    fun aScreenLinkOpensItsScreen() {
        assertEquals(LiveActivities.Open.Screen("screens/israel_rail/trains"), LiveActivities.openTarget("/screens/israel_rail/trains", "https://dana.example"))
        // Its params go with it: a matter by its id.
        val route = LiveActivities.inApp("/screens/matters/matter?id=5") as LiveActivities.Open.Screen
        assertEquals(ScreenRef("matters", "matter", mapOf("id" to "5")), ScreenForms.refOf(route.route))
        val shell = ShellController()
        shell.openRoute(route.route)
        assertEquals(LibraryItem.ADDON, shell.library.value)
        assertEquals(mapOf("id" to "5"), shell.addonScreen.value!!.params)
        assertEquals(LiveActivities.Open.Web("https://dana.example/screens/x"), LiveActivities.openTarget("/screens/x", "https://dana.example"))
    }
}
