package io.github.ronganam.dana.people

import io.github.ronganam.dana.data.network.ApiJson
import io.github.ronganam.dana.data.network.PeopleApi
import io.github.ronganam.dana.ui.screens.people.proposalFieldLabel
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.buildJsonObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

/** Contract tests for People proposals against `server/tests/fixtures/people_proposals_web.json`. */
class PeopleProposalsContractTest {

    private val fixture: JsonObject by lazy {
        ApiJson.parseToJsonElement(javaClass.classLoader!!.getResource("people_proposals_web.json")!!.readText()) as JsonObject
    }

    @Test
    fun parsesProposalsEndpointAndPersonProposals() {
        val all = PeopleApi.proposals(fixture.getValue("proposals").toString())
        assertEquals(5, all.size)

        val forPersonJson = buildJsonObject { put("proposals", fixture.getValue("person_proposals")) }.toString()
        val forPerson = PeopleApi.proposals(forPersonJson)
        assertEquals(4, forPerson.size)
        assertEquals(listOf("relation", "notes", "birthday", "email"), forPerson.map { it.field })

        val rel = forPerson[0]
        assertEquals("pending", rel.status)
        assertEquals("family", rel.value)
        assertNull(rel.acceptedValue)
        assertEquals(listOf("b-gal-2", "b-gal-1", "b-gal-0"), rel.sources)
        assertTrue(rel.reason.contains("family"))

        val bday = forPerson[2]
        assertEquals("accepted", bday.status)
        assertEquals("03-14", bday.value)
        assertEquals("1990-03-14", bday.acceptedValue)

        assertEquals("Relation", proposalFieldLabel("relation"))
        assertEquals("Note", proposalFieldLabel("notes"))
        assertEquals("Birthday", proposalFieldLabel("birthday"))
        assertEquals("Email", proposalFieldLabel("email"))
    }
}
