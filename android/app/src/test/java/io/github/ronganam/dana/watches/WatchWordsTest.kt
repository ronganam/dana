package io.github.ronganam.dana.watches

import io.github.ronganam.dana.data.network.ApiJson
import io.github.ronganam.dana.data.watches.CheckOutcome
import io.github.ronganam.dana.data.watches.FireAction
import io.github.ronganam.dana.data.watches.StepKind
import io.github.ronganam.dana.data.watches.TraceRow
import io.github.ronganam.dana.data.watches.Watch
import io.github.ronganam.dana.data.watches.WatchFire
import io.github.ronganam.dana.data.watches.WatchSection
import io.github.ronganam.dana.data.watches.WatchStanding
import io.github.ronganam.dana.data.watches.checkWords
import io.github.ronganam.dana.data.watches.didRows
import io.github.ronganam.dana.data.watches.humanize
import io.github.ronganam.dana.data.watches.kickerWords
import io.github.ronganam.dana.data.watches.limitWords
import io.github.ronganam.dana.data.watches.noiseWords
import io.github.ronganam.dana.data.watches.rowWords
import io.github.ronganam.dana.data.watches.statusWords
import io.github.ronganam.dana.data.watches.watchSections
import io.github.ronganam.dana.data.watches.watchSteps
import io.github.ronganam.dana.data.watches.withoutZones
import kotlinx.serialization.json.jsonObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test
import java.time.ZoneId
import java.time.ZonedDateTime

/** The Watching list's and page's words: plain, no identifiers or time zones. */
class WatchWordsTest {
    private val zone = ZoneId.of("Asia/Jerusalem")
    // Friday 27 Nov 2026, 14:00
    private val now = ZonedDateTime.of(2026, 11, 27, 14, 0, 0, 0, zone)

    private fun watch(id: String, spec: String, status: String = "active", kind: String = "watch", fires: Int = 0, last: String? = null, next: String? = null) =
        Watch(id = id, title = "Watch $id", kind = kind, status = status, spec = ApiJson.parseToJsonElement(spec).jsonObject,
            createdAt = "2026-11-20T10:00:00+02:00", firesCount = fires, lastFiredAt = last, nextTime = next)

    private val messages = """{"title":"Courier","triggers":[{"id":"t1","kind":"event","event_type":"notification",
        "where":[{"field":"app","op":"eq","value":"WhatsApp"}],"semantic":"A courier says the parcel is coming"}],
        "on_match":[{"type":"agent","instructions":"Tell Gal","autonomy":"ask_first"}]}"""
    private val daily = """{"title":"Plants","kind":"reminder","triggers":[{"id":"t1","kind":"time","at":"2026-11-27 20:30","every":"daily"}],
        "on_match":[{"type":"notify","text":"Water the plants"}]}"""

    @Test fun rowsSayWhereWhatAndWhen() {
        val w = watch("a", messages, fires = 3, last = "2026-11-27T12:00:00+02:00")
        assertEquals("WhatsApp · AI check · asks you first · 2 h ago", rowWords(w, now))
        val r = watch("b", daily, kind = "reminder", next = "2026-11-27T20:30:00+02:00")
        assertEquals("Every day at 20:30 · tells you · next today 20:30", rowWords(r, now))
    }

    @Test fun headerCountsAndSections() {
        val list = listOf(
            watch("w", messages),
            watch("r", daily, kind = "reminder"),
            watch("p", messages, status = "paused"),
            watch("d", messages, status = "done"),
            watch("n", messages),
        )
        assertEquals("3 active · 1 paused", kickerWords(list))
        assertEquals("Nothing watched yet", kickerWords(emptyList()))
        val s = watchSections(list, waiting = setOf("n"))
        assertEquals(listOf(WatchSection.NeedsYou, WatchSection.Reminders, WatchSection.Watches, WatchSection.Paused, WatchSection.Ended), s.keys.toList())
        assertEquals(listOf("n"), s.getValue(WatchSection.NeedsYou).map { it.id })
        assertEquals(listOf("r"), s.getValue(WatchSection.Reminders).map { it.id })
    }

    @Test fun statusLine() {
        assertEquals("Paused · fired once · last 2 h ago", statusWords(watch("p", messages, status = "paused", fires = 1, last = "2026-11-27T12:00:00+02:00"), now))
        assertEquals("Watching since 20 Nov · not fired yet", statusWords(watch("w", messages), now))
    }

    @Test fun identifiersAndZonesReadAsWords() {
        assertEquals("card bill", humanize("card_bill"))
        assertEquals("first time", humanize("first_time"))
        assertEquals("Call Maya", humanize("Call Maya"))
        assertEquals("Every day at 22:45", withoutZones("Every day at 22:45 (Asia/Jerusalem)"))
        assertEquals("At 09:00", withoutZones("At 09:00 (UTC)"))
    }

    @Test fun stepsAndLimits() {
        val spec = watch("a", messages).parsed
        val kinds = watchSteps(spec, now).map { it.kind }
        assertEquals(StepKind.When, kinds.first())
        assertTrue(kinds.toString(), StepKind.Ai in kinds && StepKind.Then in kinds)
        assertNull(limitWords(spec, now))
        val limited = watch("b", """{"triggers":[],"window_end":"2026-12-26 15:04","cooldown_minutes":10}""").parsed
        assertEquals("Runs until Sat 26 Dec 15:04 · at most once every 10 min", limitWords(limited, now))
    }

    @Test fun theRuleSaysOnlyWhatWhenDoesNot() {
        val where = """{"field":"direction","op":"eq","value":"in"},{"field":"counterparty","op":"contains","value":"Example Studio"}"""
        val pay = watch("p", """{"triggers":[{"id":"t1","kind":"event","event_type":"money.transaction.added","where":[$where]}],"on_match":[{"type":"notify"}]}""")
        assertEquals(
            listOf(StepKind.When to listOf("Money comes in"), StepKind.Rule to listOf("Who has “\u2068Example Studio\u2069”")),
            watchSteps(pay.parsed, now).take(2).map { it.kind to it.lines }
        )
    }

    @Test fun callsReadAsWhatTheyDoAndSayWhetherTheyAsk() {
        fun then(actions: String, vararg on: Boolean): List<String> {
            val w = watch("t", """{"triggers":[{"id":"t1","kind":"time","at":"2026-11-27 20:30"}],"on_match":[$actions]}""")
            return watchSteps(w.parsed, now, on.mapIndexed { i, o -> WatchStanding("s$i", "words", on = o) }).last { it.kind == StepKind.Then }.lines
        }
        val bins = """{"type":"tool","tool":"add_task","args_json":"{\"title\": \"Take the bins out\"}","autonomy":"ask_first"}"""
        val bare = """{"type":"tool","tool":"turn_on_light","args_json":"{\"entity\": 3}","autonomy":"act_and_tell"}"""
        assertEquals(listOf("Add task “\u2068Take the bins out\u2069” (asks you first)"), then(bins))
        assertEquals(listOf("Add task “\u2068Take the bins out\u2069” (without asking)"), then(bins, true))
        // One of two still asks: neither line says it doesn't.
        assertEquals(listOf("Add task “\u2068Take the bins out\u2069” (asks you first)", "Turn on light (then tells you)"), then("$bins,$bare", true, false))
        assertEquals(listOf("Tells you “\u2068… wrote: …\u2069”"), then("""{"type":"notify","text":"{sender} wrote: {text}"}"""))
        assertEquals(listOf("Tells you what happened"), then("""{"type":"notify","text":"{what}: {url}"}"""))
        val free = watch("f", """{"triggers":[{"id":"t1","kind":"time","at":"2026-11-27 20:30","every":"daily"}],"on_match":[$bins]}""")
        assertEquals("Every day at 20:30 · asks you first", rowWords(free, now))
        assertEquals("Every day at 20:30 · acts without asking", rowWords(free.copy(standing = listOf(WatchStanding("s", "words", on = true))), now))
    }

    @Test fun whatItDid() {
        val fired = TraceRow(id = 1, at = "2026-11-27T13:00:00+02:00", outcome = "fired", triggerId = "t1")
        fun fire(vararg a: FireAction) = WatchFire(id = "f", at = fired.at, triggerId = "t1", actions = a.toList())
        assertEquals(CheckOutcome.Fired, checkWords(fired, fire(FireAction("notify", "done"))).outcome)
        assertEquals("Told you", checkWords(fired, fire(FireAction("notify", "done"))).line)
        val failed = checkWords(fired, fire(FireAction("notify", "failed", "No device.")))
        assertEquals(CheckOutcome.Failed, failed.outcome)
        assertEquals("Couldn't tell you: No device", failed.line)
        assertEquals("Waiting for your OK", checkWords(fired, fire(FireAction("agent", "held"))).line)
        assertEquals(CheckOutcome.Missed, checkWords(TraceRow(outcome = "no_match"), null).outcome)
        // Every fire stays; only the latest misses.
        val misses = (1..8).map { TraceRow(id = it.toLong() + 1, at = "2026-11-27T1${it}:00:00+02:00".replace("T19", "T09"), outcome = "no_match") }
        val rows = didRows(misses + fired, misses = 5)
        assertEquals(6, rows.size)
        assertTrue(fired in rows)
    }

    @Test
    fun `a noisy watch reads checked N times, fired M, with what it is narrowed to`() {
        val w = ApiJson.decodeFromString(Watch.serializer(), """{"id": "w1", "title": "Rent goes up", "fires_count": 3, "checks": 680,
            "noise": {"checks": 680, "fires": 3, "noisy": true, "auto": true, "backed_off": false,
              "narrowed": {"words": ["rent", "landlord"], "sources": ["maya"], "at": "2026-12-07T10:00:00+02:00"},
              "suggestion": "Checked 680 times, fired 3. Narrow it."}}""")
        val nz = noiseWords(w)!!
        assertEquals("Checked 680 times, fired 3", nz.line)
        assertEquals("Only checks messages with: rent, landlord, maya", nz.narrowed)
        assertEquals("Checked 680 times, fired 3. Narrow it.", nz.suggestion)
        assertTrue(nz.auto)
        val off = ApiJson.decodeFromString(Watch.serializer(), """{"id": "w2", "noise": {"checks": 120, "fires": 1, "noisy": true, "auto": false, "narrowed": null}}""")
        assertEquals("Checked 120 times, fired once", noiseWords(off)!!.line)
        assertEquals(null, noiseWords(off)!!.narrowed)
        assertEquals(null, noiseWords(ApiJson.decodeFromString(Watch.serializer(), """{"id": "w3", "noise": {"noisy": false}}""")))
        assertEquals(null, noiseWords(ApiJson.decodeFromString(Watch.serializer(), """{"id": "w4"}""")))
        assertEquals(CheckOutcome.Held, checkWords(TraceRow(outcome = "narrowed", reason = "narrowed: none of rent"), null).outcome)
        assertEquals(CheckOutcome.Held, checkWords(TraceRow(outcome = "backoff"), null).outcome)
    }
}
