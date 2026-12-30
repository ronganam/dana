package io.github.ronganam.dana.car

import io.github.ronganam.dana.R
import io.github.ronganam.dana.data.connector.HeldCall
import io.github.ronganam.dana.data.models.ApprovalWords
import io.github.ronganam.dana.data.models.HomeControls
import io.github.ronganam.dana.data.models.HomeTile
import io.github.ronganam.dana.data.models.Loop
import io.github.ronganam.dana.data.models.NowBlock
import io.github.ronganam.dana.data.models.NowPayload
import io.github.ronganam.dana.data.models.ZoneItem
import io.github.ronganam.dana.data.network.NowApi
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test
import java.io.File
import java.time.Instant
import java.time.LocalTime
import java.time.ZoneId
import kotlin.math.PI
import kotlin.math.sin
import kotlin.random.Random

/** The car's pure rules: what Drive, People and Home show, what may be approved, when a sentence ended, how it is said. */
class CarModelsTest {
    private val utc = ZoneId.of("UTC")
    private val nowMs = Instant.parse("2026-12-23T15:00:00Z").toEpochMilli()
    private val three = LocalTime.of(15, 0)
    private val zones = listOf(ZoneItem(name = "Home", latitude = 32.1, longitude = 34.8, isHome = true), ZoneItem(name = "Pharmacy", latitude = 32.2, longitude = 34.9))

    private fun payload(ahead: String = "", items: String = "", happening: String = ""): NowPayload = NowApi.parse(
        """{"items":[$items],"line":{"queue":{"first":[],"rest":[]},"happening":[$happening],"ahead":[$ahead],"calendar_ok":true}}""")

    private fun draft(vararg texts: String, missing: List<String> = emptyList()) = NowBlock.Draft(null, "l1", "Noa", "WhatsApp",
        texts.map { NowBlock.Draft.Option("", it) }, missing, "2026-12-23T14:50:00+00:00")

    private fun loop(id: String, who: String, opened: String = "2026-12-23T14:40:00+00:00", direction: String = "waiting_on_me", state: String = "open",
        source: String = "chat", count: Int = 1, proposal: String? = null, draft: NowBlock.Draft? = null, detail: String = "Are you coming?") =
        Loop(id, direction, state, source, null, who, null, "WhatsApp", "Reply to $who", detail, null, count, proposal, null, opened, null, null, draft)

    // --- Drive ---

    @Test
    fun driveShowsWhatThisDriveCanUseInOrder() {
        val p = payload(
            items = """{"id":"approval:s9","kind":"approval","title":"Send a WhatsApp to Gal?","source":"Dana","why":""},
                {"id":"task:t1","kind":"reminder","title":"Pay the plumber","why":"Due 14:00","source":"Reminder","ref":{"type":"task","id":"t1"}}""",
            ahead = """{"key":"t:1500","time":"16:20","items":[{"title":"Leave for Dentist","kind":"leave","by":"dana","note":"25 min from here","ref":{"type":"event","id":"e1"}}]},
                {"key":"t:1645","time":"16:45","items":[{"title":"Dentist","kind":"event","note":"Example St 5, Exampleville","ref":{"type":"event","id":"e1"}}]},
                {"key":"arrive:Pharmacy","label":"When you get to Pharmacy","items":[{"title":"Pick up the parcel","kind":"task","ref":{"type":"task","id":"t2"}}]},
                {"key":"t:1700","time":"17:00","items":[{"title":"Water the plants","kind":"task","by":"dana","ref":{"type":"task","id":"t3"}}]},
                {"key":"wake","label":"When you wake up","items":[{"title":"Stretch","kind":"task","ref":{"type":"task","id":"t4"}}]}""")
        val rows = CarDrive.rows(p, listOf(loop("1", "Noa")), zones, three, nowMs)
        assertEquals(listOf(DriveKind.CATCH_UP, DriveKind.APPROVAL, DriveKind.REMINDER, DriveKind.EVENT, DriveKind.PLACE), rows.map { it.kind })
        assertEquals("1 to approve · 1 person waits for an answer", rows[0].detail)
        assertEquals(DriveTap.Approve("s9"), rows[1].tap)
        assertEquals(DriveTap.Reminder("t1", "Pay the plumber", null), rows[2].tap)
        assertEquals("16:45 · leave at 16:20 · Example St 5, Exampleville", rows[3].detail)
        assertEquals(DriveTap.Navigate("geo:0,0?q=Example%20St%205%2C%20Exampleville"), rows[3].tap)
        assertEquals(DriveTap.Reminder("t2", "Pick up the parcel", "geo:32.2,34.9"), rows[4].tap)
    }

    @Test
    fun aMeetingLinkIsNoPlaceAndFarThingsStayOut() {
        val p = payload(ahead = """{"key":"t:1600","time":"16:00","items":[{"title":"Call with Maya","kind":"event","note":"https://meet.example/abc","ref":{"type":"event","id":"e1"}}]},
            {"key":"t:2100","time":"21:00","items":[{"title":"Take the bins out","kind":"task","ref":{"type":"task","id":"t1"}}]}""")
        val rows = CarDrive.rows(p, emptyList(), zones, three, nowMs)
        assertEquals(listOf("Catch me up", "Call with Maya"), rows.map { it.title })
        assertNull(rows[1].tap)
        assertEquals("16:00", rows[1].detail)
    }

    @Test
    fun shoppingIsReadOutAndNothingLoadedStillOffersCatchUp() {
        val p = payload(ahead = """{"key":"way_home","label":"On the way home","items":[{"title":"Shopping: 2 things to buy","kind":"shopping","note":"Milk, Bread"}]}""")
        assertEquals(DriveTap.Say("Shopping: 2 things to buy. Milk, Bread"), CarDrive.rows(p, emptyList(), zones, three, nowMs)[1].tap)
        assertEquals(listOf("Catch me up"), CarDrive.rows(null, emptyList(), emptyList(), three, nowMs).map { it.title })
    }

    @Test
    fun rowsNeverExceedTheHostsLimit() {
        val items = (1..9).joinToString(",") { """{"id":"task:t$it","kind":"reminder","title":"Thing $it","source":"","why":"","ref":{"type":"task","id":"t$it"}}""" }
        assertEquals(4, CarDrive.rows(payload(items = items), emptyList(), zones, three, nowMs, max = 4).size)
    }

    @Test
    fun placesGoToTheNavigationByNameOrSearch() {
        assertEquals("geo:32.1,34.8", CarGeo.uri("home", zones))
        assertEquals("geo:0,0?q=%D7%94%D7%A8%D7%A6%D7%9C%201", CarGeo.uri("הרצל  1", zones))
        assertNull(CarGeo.uri("  ", zones))
        assertNull(CarGeo.uri("https://zoom.example/j/1", zones))
        assertEquals("geo:1,2", carUri("navigate", "geo:1,2"))
        assertNull(carUri("navigate", "https://example.com"))
        assertNull(carUri("call", "geo:1,2"))
        assertNull(carUri("open", "tel:1"))
    }

    // --- People ---

    @Test
    fun peopleWithAnAnswerReadyComeFirstThenTheNewest() {
        val rows = CarPeople.rows(listOf(
            loop("1", "Maya", opened = "2026-12-23T10:00:00+00:00"),
            loop("2", "Gal", opened = "2026-12-23T14:58:30+00:00", source = "missed_call", count = 2),
            loop("3", "Noa", opened = "2026-12-22T09:00:00+00:00", draft = draft("On my way.")),
            loop("4", "Robin", direction = "waiting_on_them"),
            loop("5", "Tal", state = "snoozed"),
            loop("6", "Dor", proposal = "Dor wrote after this"),
        ), nowMs, utc, CarFiles.ENGLISH)
        assertEquals(listOf("Noa", "Gal", "Maya"), rows.map { it.name })
        assertEquals("WhatsApp · yesterday · answer ready", rows[0].detail)
        assertEquals("Called 2 times · just now", rows[1].detail)
        assertEquals("WhatsApp · 5 hours ago", rows[2].detail)
    }

    @Test
    fun anAnswerWithSomethingMissingIsNotReady() {
        assertTrue(CarPeople.ready(loop("1", "Noa", draft = draft("We are at ___", missing = listOf("the address")))).isEmpty())
        assertTrue(CarPeople.ready(loop("1", "Noa", draft = draft("x".repeat(700)))).isEmpty())
        assertEquals(2, CarPeople.ready(loop("1", "Noa", draft = draft("Yes", "No", "Maybe"))).size)
    }

    @Test
    fun aPersonIsSaidWithTheirWordsAndTheWholeAnswer() {
        val one = CarPeople.words(loop("1", "Noa", draft = draft("Yes, at eight.")), nowMs, utc, CarFiles.ENGLISH)
        assertEquals("Noa, 20 min ago:\nAre you coming?\nYour answer would be:\nYes, at eight.", one.said)
        val two = CarPeople.words(loop("1", "Noa", draft = draft("Yes.", "No.")), nowMs, utc, CarFiles.ENGLISH)
        assertTrue(two.said.endsWith("Answer 1:\nYes.\nAnswer 2:\nNo."))
        assertEquals("Gal called, 20 min ago.", CarPeople.words(loop("2", "Gal", source = "missed_call"), nowMs, utc, CarFiles.ENGLISH).said)
    }

    // --- Approvals ---

    @Test
    fun onlyWhatIsSaidWholeCanBeApproved() {
        val send = ApprovalWords(title = "Send a WhatsApp to Gal", body = "On my way", yes = "Send", no = "Don't send")
        val a = CarApprovals.from("send_whatsapp_message", "{}", send)
        assertTrue(a.checkable)
        assertEquals("Send", a.yes)
        assertEquals("Don't send", a.no)
        assertEquals("Send a WhatsApp to Gal?\nOn my way", a.spoken)
        assertFalse(CarApprovals.from("send_whatsapp_message", "{}", send.copy(body = "a".repeat(700))).checkable)
        assertFalse(CarApprovals.from("send_whatsapp_message", "{}", send.copy(body = "The start of it…")).checkable)
        assertFalse("a connected app's is approved on its card", CarApprovals.from("", "", send.copy(asker = "Claude")).checkable)
        assertFalse("no card, no words to vouch for", CarApprovals.from("send_whatsapp_message", """{"text":"hi"}""", null).checkable)
    }

    @Test
    fun aConnectedAppsRequestIsARowThatOnlyRefuses() {
        val p = payload().copy(held = listOf(HeldCall("7", "Claude", ApprovalWords(title = "Claude asks to delete Milk", question = "Let Claude delete Milk?", asker = "Claude"), "Claude", "/api/connector/held/7", null)))
        val row = CarDrive.rows(p, emptyList(), zones, three, nowMs)[1]
        assertEquals(DriveKind.APPROVAL, row.kind)
        assertTrue(row.tap is DriveTap.Held)
    }

    // --- Home ---

    @Test
    fun homeButtonsSayTheirStateAndOnlyWhatCanSwitchIsTapped() {
        fun tile(id: String, state: String, on: Boolean?, toggle: Boolean) = HomeTile(id, id, id.substringBefore('.'), state, on, toggle)
        val home = HomeControls(listOf(tile("cover.gate", "closed", false, true), tile("sensor.hall", "21", null, false), tile("light.porch", "unavailable", null, true)), custom = false, reachable = true)
        val tiles = CarHome.tiles(home)
        assertEquals(listOf(true, false, false), tiles.map { it.canTap })
        assertEquals("Closed", tiles[0].state)
        assertEquals("Opening…", CarHome.doing("cover.gate", on = true))
        assertTrue(CarHome.tiles(home.copy(reachable = false)).none { it.canTap })
        assertTrue(CarHome.tiles(null).isEmpty())
    }

    // --- The words in both languages ---

    @Test
    fun theCarSpeaksOneLanguage() {
        val said = CarPeople.words(loop("1", "Noa", draft = draft("Yes.")), nowMs, utc, CarFiles.HEBREW).said
        assertEquals("הודעה מNoa, לפני 20 דקות:\nAre you coming?\nהתשובה שהכנתי:\nYes.", said)
        val send = ApprovalWords(title = "Send a WhatsApp message to Gal", body = "On my way", yes = "Send", no = "Don't send")
        assertEquals("לשלוח הודעת וואטסאפ אל Gal?\nOn my way", CarApprovals.from("send_whatsapp_message", "{}", send, text = CarFiles.HEBREW).spoken)
        assertEquals("Delete Milk?", CarApprovals.from("delete_task", "{}", send.copy(title = "Delete Milk", body = ""), text = CarFiles.HEBREW).title)
    }

    @Test
    fun aTranslationHasThePlacesOfItsOriginal() {
        val places = Regex("%\\d\\$[sd]")
        CarFiles.HEBREW.words.forEach { (name, text) ->
            val original = CarFiles.ENGLISH.words.getValue(name)
            assertEquals(name, places.findAll(original).map { it.value }.toSortedSet(), places.findAll(text).map { it.value }.toSortedSet())
        }
    }

    // --- Listening ---

    private val rate = 16_000

    /** [ms] of road noise at [noise] RMS with speech-like bursts at [speech] RMS over it (0: none). */
    private fun sound(ms: Int, noise: Double, speech: Double = 0.0, seed: Int = 1): ByteArray {
        val r = Random(seed)
        val n = rate * ms / 1000
        val out = ByteArray(n * 2)
        for (i in 0 until n) {
            // Syllables: about four a second, never fully silent between them.
            val syllable = 0.35 + 0.65 * maxOf(0.0, sin(2 * PI * 4 * i / rate))
            val v = (r.nextDouble(-1.0, 1.0) * noise * 1.73 + sin(2 * PI * 180 * i / rate) * speech * 1.6 * syllable).toInt().coerceIn(-32768, 32767)
            out[2 * i] = v.toByte(); out[2 * i + 1] = (v shr 8).toByte()
        }
        return out
    }

    /** Feed [pcm] in 40 ms frames; the ms at which it ended, null when it did not. */
    private fun Endpointer.run(pcm: ByteArray): Int? {
        val frame = rate / 25 * 2
        for (at in 0 until pcm.size step frame) {
            val s = feed(pcm.copyOfRange(at, minOf(at + frame, pcm.size)))
            if (s == Endpointer.State.DONE || s == Endpointer.State.NO_SPEECH) return (at / frame + 1) * 40
        }
        return null
    }

    @Test
    fun aSentenceEndsInAParkedCarAndOnTheMotorway() {
        for ((noise, speech) in listOf(60.0 to 1500.0, 300.0 to 2000.0, 900.0 to 4000.0)) {
            val e = Endpointer()
            assertNull("lead-in at $noise", e.run(sound(600, noise)))
            assertNull("speech over $noise", e.run(sound(4_000, noise, speech, seed = 2)))
            assertTrue(e.heardSpeech)
            val end = e.run(sound(3_000, noise, seed = 3))
            assertTrue("ended at $end over $noise", end != null && end in 900..1_700)
            assertEquals(Endpointer.State.DONE, e.state)
        }
    }

    @Test
    fun steadyNoiseIsNotSpeech() {
        for (noise in listOf(60.0, 500.0, 1_500.0)) {
            val e = Endpointer(waitMs = 5_000)
            assertEquals("noise $noise", 5_000, e.run(sound(8_000, noise)))
            assertFalse(e.heardSpeech)
        }
    }

    // --- Speaking ---

    @Test
    fun answersAreSaidWithoutTheirMarks() {
        assertEquals("The pharmacy closes at 20:00.", CarWords.spoken("**The [pharmacy](https://p.example) closes** at `20:00`. 🙂"))
        assertEquals("Milk\nBread", CarWords.spoken("- Milk\n- Bread"))
        assertTrue(CarWords.asksBack("Noa asked about Friday. Shall I say yes?"))
        assertTrue(CarWords.asksBack("לשלוח לה? 🙂"))
        assertFalse(CarWords.asksBack("Is it open? Yes, until eight."))
    }

    @Test
    fun eachSentenceGetsAVoiceThatCanSayIt() {
        assertEquals(listOf(CarWords.Segment("Noa on WhatsApp:", ""), CarWords.Segment("אתה בא?", "he-IL"), CarWords.Segment("Your answer would be:", ""), CarWords.Segment("כן, בשמונה.", "he-IL")),
            CarWords.segments("Noa on WhatsApp:\nאתה בא?\nYour answer would be:\nכן, בשמונה."))
        assertEquals(1, CarWords.segments("שלחתי לנועה ב-WhatsApp. 20:00.").size)
        assertTrue(CarWords.segments("🙂").isEmpty())
        // What the user says yes to: nothing in it goes unheard.
        assertEquals("See this: a link to shop.example 👍", CarWords.exact("See *this*: https://www.shop.example/a?b=1 👍"))
        assertEquals("the form, a link to forms.example", CarWords.exact("[the form](https://forms.example/x)"))
        assertEquals(listOf(CarWords.Segment("a link to shop.example", "")), CarWords.segments("https://shop.example/1", exact = true))
    }

    @Test
    fun aStreamedAnswerIsSaidOnceSentenceBySentence() {
        val s = SentenceStream()
        val said = mutableListOf<String>()
        for (d in listOf("The pharm", "acy closes at 20.30 today", ". It ope", "ns at 9", ". Shall I remind you?")) said += s.delta(d)
        said += s.finish("The pharmacy closes at 20.30 today. It opens at 9. Shall I remind you?")
        assertEquals(listOf("The pharmacy closes at 20.30 today.", "It opens at 9.", "Shall I remind you?"), said.filter { it.isNotEmpty() })
    }

    @Test
    fun wordsBeforeAToolAreSaidAndAnAnswerThatWasNotStreamedToo() {
        val s = SentenceStream()
        s.delta("Let me check")
        assertEquals("Let me check", s.stepEnd())
        assertEquals("Eight.", s.finish("Eight."))
        val other = SentenceStream()
        other.delta("One. Two")
        assertEquals("Something else.", other.finish("Something else."))
    }

    @Test
    fun longLinesAreCutAtAWord() {
        assertEquals("one two…", short("one two three", 9))
        assertEquals("one two", short("one\n  two"))
    }
}

/** `car.xml` as the car reads it, without a phone. */
class CarFiles private constructor(folder: String) : CarText {
    val words: Map<String, String> = Regex("<string name=\"(\\w+)\">(.*?)</string>").findAll(File("src/phone/res/$folder/car.xml").readText())
        .associate { it.groupValues[1] to it.groupValues[2].replace("\\'", "'") }
    private val names = R.string::class.java.fields.associate { it.getInt(null) to it.name }

    override fun get(res: Int, args: Array<out Any>): String = words.getValue(names.getValue(res)).format(*args)

    companion object {
        val ENGLISH = CarFiles("values")
        val HEBREW = CarFiles("values-iw")
    }
}
