package io.github.ronganam.dana.controllers

import io.github.ronganam.dana.data.network.ApiService
import io.github.ronganam.dana.testing.LocalServer
import io.github.ronganam.dana.testing.ResourceTexts
import io.github.ronganam.dana.ui.viewmodels.ControllerContext
import io.github.ronganam.dana.ui.viewmodels.PeopleController
import io.github.ronganam.dana.ui.viewmodels.UserMessages
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.cancel
import org.junit.Assert.assertEquals
import org.junit.Rule
import org.junit.Test

class PeopleControllerTest {
    @get:Rule val server = LocalServer()

    @Test
    fun `a slow answer for earlier letters does not replace the newer one`() {
        val scope = CoroutineScope(SupervisorJob() + Dispatchers.Default)
        server.answer = { path ->
            if (path.endsWith("q=Ma")) LocalServer.after(1_000, """{"people":[{"id":"1","name":"Mark"},{"id":"2","name":"Maya"}]}""")
            else LocalServer.after(0, """{"people":[{"id":"2","name":"Maya"}]}""")
        }
        val people = PeopleController(ControllerContext(scope, UserMessages(), ResourceTexts) { ApiService(server.url, "robin") })
        try {
            people.setQuery("Ma")
            LocalServer.until("the first search") { server.asked.size == 1 }
            people.setQuery("Maya")
            LocalServer.until("the second search") { people.people.value.isNotEmpty() }
            Thread.sleep(1_200)
            assertEquals(listOf("Maya"), people.people.value.map { it.name })
        } finally {
            scope.cancel()
        }
    }
}
