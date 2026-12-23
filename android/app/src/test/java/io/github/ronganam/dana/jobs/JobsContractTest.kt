package io.github.ronganam.dana.jobs

import io.github.ronganam.dana.data.chat.ApprovalKind
import io.github.ronganam.dana.data.jobs.JobNeed
import io.github.ronganam.dana.data.jobs.JobTone
import io.github.ronganam.dana.data.jobs.JobsApi
import io.github.ronganam.dana.data.jobs.jobNeed
import io.github.ronganam.dana.data.jobs.offersView
import io.github.ronganam.dana.data.network.ApiJson
import io.github.ronganam.dana.data.network.NowApi
import io.github.ronganam.dana.ui.screens.now.NowGlyph
import io.github.ronganam.dana.ui.screens.now.NowModel
import io.github.ronganam.dana.ui.screens.now.NowVisual
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.jsonArray
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

/**
 * The jobs add-on's payloads as the server sends them (the shared fixture
 * `server/tests/fixtures/jobs_web.json`, read from the server's folder): every
 * part of it reads into the phone's models, so a server change that breaks
 * the app fails here.
 */
class JobsContractTest {
    private val fixture: JsonObject by lazy {
        ApiJson.parseToJsonElement(javaClass.classLoader!!.getResource("jobs_web.json")!!.readText()).jsonObject
    }

    @Test fun theTasksDanaOfferedToTakeAreOneQuietPart() {
        val offers = JobsApi.parseOffers(fixture["offers"])
        val view = offersView(offers)!!
        assertEquals("You said no three times in a row, so she won't offer any until 15 January.", view.pauseNote)
        assertEquals(listOf("3" to "Compare internet plans"), view.declined.map { it.id to it.title })
        assertNull("off: nothing to change", offersView(offers.copy(on = false)))
        assertNull(offersView(offers.copy(pausedUntil = null, declined = emptyList())))
        assertNull("a list without them", offersView(JobsApi.parseList(fixture["list"]).offers))
    }

    @Test fun theListReadsWithItsCountsAndEveryCard() {
        val l = JobsApi.parseList(fixture["list"])
        assertEquals("the server's order: needing you first", listOf("12", "16", "15", "14"), l.jobs.map { it.id })
        assertEquals(listOf("9"), l.closed.map { it.id })
        assertEquals(4, l.counts.active)
        assertEquals(2, l.counts.needsYou)

        val dish = l.jobs[0]
        assertEquals("Dishwasher repair", dish.title)
        assertEquals("Noam comes Thursday 10:00–12:00, about ₪350.", dish.state)
        assertTrue(dish.isActive)
        assertEquals("Needs you", dish.chip.label)
        assertEquals(JobTone.NEEDS, dish.chip.kind)
        assertEquals("you", dish.waitingOn)
        assertFalse(dish.running)
        assertEquals("Check with Noam if he hasn't confirmed", dish.next!!.text)
        assertEquals("2026-12-16T19:00:00+02:00", dish.next!!.whenIso)
        assertEquals("Wed 19:00", dish.next!!.whenLabel)
        assertNull(dish.due)
        assertEquals("/jobs/12", dish.open)
        assertEquals("2026-12-14T12:10:00Z", dish.updatedAt)

        val plumber = l.jobs[1]
        assertTrue(plumber.ask.startsWith("Which one should I book"))
        assertNull("a null next reads as none", plumber.next)

        val refund = l.jobs[3]
        assertEquals(JobTone.WAITING, refund.chip.kind)
        assertEquals("them", refund.waitingOn)

        val gift = l.jobs[2]
        assertEquals(JobTone.OK, gift.chip.kind)
        assertEquals("2026-12-18", gift.due)
        assertEquals("Fri 18 Dec", gift.dueLabel)

        val insurance = l.closed[0]
        assertTrue(insurance.isClosed)
        assertEquals("done", insurance.status)
        assertEquals(JobTone.DONE, insurance.chip.kind)
        assertTrue(insurance.outcome.startsWith("Renewed with the same insurer"))
        assertEquals("2026-12-02T09:00:00Z", insurance.closedAt)
        assertEquals("2 Dec", insurance.closedLabel)
    }

    @Test fun aJobReadsInFull() {
        val j = JobsApi.parseJob(fixture["job"])!!
        assertEquals("12", j.id)
        assertEquals("job-12", j.sessionId)
        assertTrue(j.goal.startsWith("Get the dishwasher fixed."))
        assertEquals("2026-12-14T12:00:00Z", j.createdAt)
        val check = j.check!!
        assertEquals("2026-12-16T19:00:00+02:00", check.at)
        assertEquals("Wed 19:00", check.atLabel)
        assertEquals("See if Noam confirmed", check.why)

        val w = j.waits.single()
        assertEquals("3", w.id)
        assertEquals("Noam replies on WhatsApp", w.condition)
        assertEquals("2026-12-16T19:00:00+02:00", w.until)
        assertEquals("Wed 19:00", w.untilLabel)
        assertTrue(w.isOpen)
        assertEquals("/watching/41", w.open)

        val p = j.pending!!
        assertTrue(p.isApproval)
        assertEquals("toolu_01", p.callId)
        assertEquals("Send a WhatsApp to Noam?", p.question)
        val card = p.card!!
        assertEquals("WhatsApp to Noam (dishwasher technician)", card.title)
        assertEquals("Send a WhatsApp to Noam?", card.question)
        assertEquals("Message", card.bodyLabel)
        assertEquals("Hi Noam, it's a Bosch SMS4HTI45E. See you Thursday, 10–12.", card.body)
        assertEquals(listOf("To" to "Noam (dishwasher technician)"), card.facts)
        assertEquals("Send", card.yes)
        assertEquals("Don't send", card.no)
        assertTrue(p.options.isEmpty())
        assertFalse(p.multiple)
    }

    @Test fun thePendingApprovalReadsAsTheApprovalCard() {
        val need = jobNeed(JobsApi.parseJob(fixture["job"])!!) as JobNeed.Approval
        assertEquals("toolu_01", need.callId)
        val v = need.view
        assertEquals(ApprovalKind.Send, v.kind)
        assertEquals("Send a WhatsApp to Noam?", v.title)
        assertEquals("the words it sends, in full", "Hi Noam, it's a Bosch SMS4HTI45E. See you Thursday, 10–12.", v.body)
        assertEquals(listOf("To" to "Noam (dishwasher technician)"), v.details)
        assertEquals("Send", v.yes)
        assertEquals("Don't send", v.no)
    }

    @Test fun aSelectionReadsWithItsOptions() {
        val p = JobsApi.parsePending(fixture["job_selection_pending"])!!
        assertTrue(p.isSelection)
        assertEquals("toolu_02", p.callId)
        assertEquals("Which plumber should I book?", p.question)
        assertNull(p.card)
        assertEquals(listOf("Avi, Tuesday 10:00, ₪280", "Dor, Wednesday 16:00, ₪250"), p.options)
        assertFalse(p.multiple)
        val j = JobsApi.parseJob(fixture["job"])!!.copy(pending = p)
        val need = jobNeed(j) as JobNeed.Choice
        assertEquals(p.options, need.options)
        assertEquals("Which plumber should I book?", need.question)
    }

    @Test fun everyStepKindAndChipToneIsKnown() {
        val steps = JobsApi.parseJob(fixture["job"])!!.timeline
        assertEquals(listOf("s:44", "a:7c1e", "a:5b20", "s:43", "s:42", "s:41"), steps.map { it.id })
        assertEquals(listOf("reply", "approval", "action", "note", "note", "start"), steps.map { it.kind })
        val action = steps.first { it.id == "a:5b20" }
        assertEquals("u_3f9a2c", action.undoId)
        assertEquals("done", action.outcome)
        assertEquals("Today 14:06", action.atLabel)
        assertEquals("Dishwasher repair · Noam", action.detail)
        assertNull(steps.first { it.id == "s:44" }.undoId)
        assertEquals("asked", steps.first { it.id == "a:7c1e" }.outcome)

        // Every step kind the server lists draws (none falls to an unknown look), every tone has its colour.
        val kinds = fixture["step_kinds"]!!.jsonArray.map { it.jsonPrimitive.content }
        assertEquals(11, kinds.size)
        val tones = fixture["chip_tones"]!!.jsonArray.map { it.jsonPrimitive.content }
        assertEquals(tones, JobTone.entries.filter { it != JobTone.OTHER }.map { it.wire })
        tones.forEach { assertTrue(it, JobTone.of(it) != JobTone.OTHER) }
        assertEquals(JobTone.OTHER, JobTone.of("sparkly"))
    }

    @Test fun theRequestsMatchTheServersBodies() {
        // The phone builds these bodies itself (JobsApi); the server documents them in the fixture.
        assertEquals(setOf("text"), fixture["tell_request"]!!.jsonObject.keys)
        assertEquals(setOf("request", "due"), fixture["create_request"]!!.jsonObject.keys)
        assertEquals(setOf("action"), fixture["act_request"]!!.jsonObject.keys)
        assertEquals(setOf("action", "call_id"), fixture["answer_request"]!!.jsonObject.keys)
    }

    @Test fun aJobsNowCardRendersAndActsAsAnApproval() {
        val item = NowApi.parse("""{"items":[${fixture["now_card"]}]}""").items.single()
        assertEquals("job:12", item.id)
        assertEquals("job", item.kind)
        assertEquals("Job · Dishwasher repair", item.source)
        assertEquals("job", item.ref!!.type)
        assertEquals("12", item.ref!!.id)
        assertEquals("approve", item.primary!!.action)
        assertEquals("Send", item.primary!!.label)
        assertFalse(item.primary!!.client)
        assertEquals(listOf("deny", "open"), item.secondary.map { it.action })
        assertTrue("Open job is the phone's own", item.secondary.last().client)
        assertEquals(1, item.blocks.size)

        // An approval: always drawn whole, the exact words before its buttons.
        assertTrue(NowModel.isApproval(item))
        assertFalse(NowModel.canFewer(item))
        assertEquals(NowVisual.Glyph(NowGlyph.JOB), NowModel.visual(item))
        assertEquals("the closed row keeps to its source", "Job · Dishwasher repair", NowModel.metaLine(item, open = false))
        val acts = NowModel.rowActions(item)
        assertEquals("Send", acts.primary!!.label)
        assertEquals(listOf("Don't send", "Open job"), acts.overflow.map { it.label })
    }

    @Test fun aJobAnsweredElsewhereReadsWithoutAPrompt() {
        val raw = fixture["job"]!!.jsonObject
        val answered = JsonObject(raw + ("pending" to kotlinx.serialization.json.JsonNull) + ("waiting_on" to kotlinx.serialization.json.JsonPrimitive("")))
        val j = JobsApi.parseJob(answered)!!
        assertNull(j.pending)
        assertNull(jobNeed(j))
        assertNotNull(JobsApi.parseCard(fixture["list"]!!.jsonObject["closed"]!!.jsonArray[0]))
    }
}
