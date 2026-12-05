package io.github.ronganam.dana.projects

import io.github.ronganam.dana.data.network.ApiJson
import io.github.ronganam.dana.data.projects.ProjectsApi
import kotlinx.serialization.json.JsonObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertTrue
import org.junit.Test

/** Contract tests for the project keeper against `server/tests/fixtures/project_keeper_web.json`. */
class ProjectKeeperContractTest {

    private val fixture: JsonObject by lazy {
        ApiJson.parseToJsonElement(javaClass.classLoader!!.getResource("project_keeper_web.json")!!.readText()) as JsonObject
    }

    @Test
    fun parsesProjectKeeperFixture() {
        val k = ProjectsApi.keeperOf(fixture.getValue("keeper").toString())
        assertFalse(k.isEmpty)
        assertEquals(3, k.calls.size)
        assertEquals(3, k.people.size)
        assertEquals(3, k.proposals.size)
        assertEquals(1, k.payments.size)

        val budget = k.budget!!
        assertEquals(100000.0, budget.budget!!, 0.01)
        assertEquals(50000.0, budget.committed, 0.01)
        assertEquals(15000.0, budget.paid, 0.01)
        assertEquals(85000.0, budget.remaining!!, 0.01)
        assertEquals(35000.0, budget.leftToPay, 0.01)
        assertEquals("USD", budget.currency)

        val payment = k.payments.single()
        assertEquals("Garden Hall", payment.merchant)
        assertEquals(15000.0, payment.amount, 0.01)

        val call2 = k.calls[1]
        assertEquals("k-c2", call2.id)
        assertEquals("Lake House", call2.contact)
        assertEquals(listOf("about 38k ₪ all in", "200 guests"), call2.amounts)

        val priceProp = k.proposals[1]
        assertEquals("set_field", priceProp.change)
        assertEquals("Price", priceProp.field)
        assertEquals("Old Mill", priceProp.entryTitle)
        assertEquals("k-c1", priceProp.callId)
        assertNotNull(priceProp.entryId)
        assertTrue(priceProp.evidence.contains("45,000"))
    }
}
