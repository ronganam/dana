package io.github.ronganam.dana.jobs

import io.github.ronganam.dana.data.jobs.JobCard
import io.github.ronganam.dana.data.jobs.JobChip
import io.github.ronganam.dana.data.jobs.JobCounts
import io.github.ronganam.dana.data.jobs.JobNeed
import io.github.ronganam.dana.data.jobs.JobStep
import io.github.ronganam.dana.data.jobs.JobsApi
import io.github.ronganam.dana.data.jobs.JobsList
import io.github.ronganam.dana.data.jobs.StepLook
import io.github.ronganam.dana.data.jobs.jobIdOf
import io.github.ronganam.dana.data.jobs.jobNeed
import io.github.ronganam.dana.data.jobs.jobsKicker
import io.github.ronganam.dana.data.jobs.nextLines
import io.github.ronganam.dana.data.jobs.nowJobs
import io.github.ronganam.dana.data.jobs.stateLine
import io.github.ronganam.dana.data.jobs.stepView
import io.github.ronganam.dana.data.jobs.timelineTitle
import io.github.ronganam.dana.data.models.ActionLogEntry
import io.github.ronganam.dana.data.models.ActionWhy
import io.github.ronganam.dana.data.network.ApiJson
import io.github.ronganam.dana.ui.viewmodels.ActionLogText
import io.github.ronganam.dana.ui.viewmodels.LibraryItem
import io.github.ronganam.dana.ui.viewmodels.Place
import io.github.ronganam.dana.ui.viewmodels.ShellController
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.jsonObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

/** What the Jobs screens say and where they go, from the shared fixture and made-up jobs. */
class JobsViewTest {
    private val fixture: JsonObject by lazy {
        ApiJson.parseToJsonElement(javaClass.classLoader!!.getResource("jobs_web.json")!!.readText()).jsonObject
    }
    private val list by lazy { JobsApi.parseList(fixture["list"]) }
    private val job by lazy { JobsApi.parseJob(fixture["job"])!! }

    private fun card(id: Int, status: String = "active") = JobCard(
        id = "$id", title = "Job $id", state = "State $id", status = status, chip = JobChip("Working", "working"),
        waitingOn = "", ask = "", running = false, next = null, due = null, dueLabel = "", outcome = "",
        closedAt = null, closedLabel = "", updatedAt = "", open = "/jobs/$id"
    )

    @Test fun nowShowsAtMostFiveThenAllJobs() {
        val few = nowJobs(list)
        assertEquals(4, few.rows.size)
        assertNull("four fit: no All jobs row", few.more)
        val many = JobsList((1..7).map { card(it) }, emptyList(), JobCounts(7, 0))
        val now = nowJobs(many)
        assertEquals(listOf("1", "2", "3", "4", "5"), now.rows.map { it.id })
        assertEquals(7, now.total)
        assertEquals("All jobs · 7", now.more)
        assertTrue("one whose card asks is not said twice", nowJobs(list, setOf(few.rows[0].id)).rows.none { it.id == few.rows[0].id })
        assertTrue(nowJobs(null).isEmpty)
        assertTrue("closed jobs stay off Now", nowJobs(JobsList(emptyList(), listOf(card(1, "done")), JobCounts(0, 0))).isEmpty)
    }

    @Test fun theListSaysWhatIsGoingOn() {
        assertEquals("4 active · 2 need you", jobsKicker(list))
        assertEquals("1 active · 1 needs you", jobsKicker(JobsList(listOf(card(1)), emptyList(), JobCounts(1, 1))))
        assertEquals("1 active", jobsKicker(JobsList(listOf(card(1)), emptyList(), JobCounts(1, 0))))
        assertEquals("Nothing going on · 1 closed", jobsKicker(JobsList(emptyList(), listOf(card(2, "done")), JobCounts(0, 0))))
        assertEquals("Things Dana takes care of for you", jobsKicker(JobsList.EMPTY))
    }

    @Test fun nextSaysEachThingOnce() {
        val lines = nextLines(job)
        assertEquals(
            listOf("Check with Noam if he hasn't confirmed", "Waiting for Noam replies on WhatsApp · until Wed 19:00"),
            lines.map { it.text }
        )
        assertEquals("Wed 19:00", lines[0].time)
        assertEquals("only a wait can be removed", listOf(null, "3"), lines.map { it.waitId })
        // A check at another time than the next step says when Dana looks again.
        val later = job.copy(check = job.check!!.copy(at = "2026-12-17T09:00:00+02:00", atLabel = "Thu 09:00"))
        assertEquals("Dana looks again Thu 09:00: See if Noam confirmed", nextLines(later)[1].text)
        // A next step made of a wait ("Waiting: …") is not said twice.
        val refund = job.copy(card = list.jobs.first { it.id == "14" }, check = null, waits = emptyList())
        assertTrue(nextLines(refund).isEmpty())
        // A closed job has no next.
        assertTrue(nextLines(job.copy(card = job.card.copy(status = "done"))).isEmpty())
    }

    @Test fun aJobAskingSomethingFocusesTheBox() {
        val plumber = job.copy(card = list.jobs.first { it.id == "16" }, pending = null)
        val need = jobNeed(plumber) as JobNeed.Ask
        assertTrue(need.question.startsWith("Which one should I book"))
        assertNull("nothing asked of a job on track", jobNeed(job.copy(card = list.jobs.first { it.id == "15" }, pending = null)))
    }

    @Test fun everyStepKindHasALook() {
        fun step(kind: String, outcome: String = "") = JobStep("x", "", "", kind, "t", "", outcome, null)
        assertEquals(StepLook.DANA_SAID, stepView(step("reply")).kind)
        assertEquals(StepLook.YOU, stepView(step("you")).kind)
        assertEquals(StepLook.NOTE, stepView(step("note")).kind)
        assertEquals(StepLook.EVENT, stepView(step("event")).kind)
        listOf("start", "done", "stopped", "reopened").forEach { assertEquals(it, StepLook.MILESTONE, stepView(step(it)).kind) }
        assertEquals(StepLook.ACTION, stepView(step("action")).kind)
        assertEquals(StepLook.APPROVAL, stepView(step("approval")).kind)
        val stuck = stepView(step("stuck"))
        assertEquals(StepLook.STUCK, stuck.kind)
        assertTrue(stuck.failed)
        assertEquals("Didn't work", stepView(step("action", "failed")).outcome)
        assertEquals("Waiting for your OK", stepView(step("approval", "asked")).outcome)
        assertNull("done says nothing more", stepView(step("action", "done")).outcome)
        assertEquals("Not answered", stepView(step("approval", "no_answer")).outcome)
    }

    @Test fun aClosedJobSaysWhatCameOfIt() {
        val ins = list.closed.single()
        assertTrue(stateLine(ins).endsWith("₪310 less than last year."))
        assertEquals("What happened", timelineTitle(ins))
        assertEquals("Done so far", timelineTitle(job.card))
        assertEquals("Noam comes Thursday 10:00–12:00, about ₪350.", stateLine(job.card))
    }

    @Test fun pathsAndRoutesOpenTheJob() {
        assertEquals("12", jobIdOf("/jobs/12"))
        assertEquals("12", jobIdOf("jobs/12?from=push"))
        assertNull(jobIdOf("/jobs"))
        assertNull(jobIdOf("/watching/41"))

        val shell = ShellController()
        shell.openRoute("jobs/12")
        assertEquals(Place.LIBRARY, shell.place.value)
        assertEquals(LibraryItem.JOBS, shell.library.value)
        assertEquals("12", shell.jobRequest.value!!.id)
        shell.openRoute("jobs?from=push")
        assertEquals(LibraryItem.JOBS, shell.library.value)
        assertNull("the list", shell.jobRequest.value!!.id)
    }

    @Test fun whatDanaDidNamesTheJob() {
        fun entry(label: String?) = ActionLogEntry("1", "", "tool", "Added to the calendar", ActionWhy("jobs", "12", label), "done", null, null, null, null, null, null)
        assertEquals("Job · Dishwasher repair", ActionLogText.whyText(entry("Dishwasher repair")).replace(Regex("[⁦-⁩]"), ""))
        assertEquals("A job", ActionLogText.whyText(entry(null)))
    }
}
