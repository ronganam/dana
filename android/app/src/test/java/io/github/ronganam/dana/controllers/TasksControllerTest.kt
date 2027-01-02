package io.github.ronganam.dana.controllers

import io.github.ronganam.dana.data.network.ServerConfig
import io.github.ronganam.dana.data.sync.TaskActionQueue
import io.github.ronganam.dana.testing.FakeContext
import io.github.ronganam.dana.testing.LocalServer
import io.github.ronganam.dana.testing.ResourceTexts
import io.github.ronganam.dana.ui.viewmodels.ControllerContext
import io.github.ronganam.dana.ui.viewmodels.TasksController
import io.github.ronganam.dana.ui.viewmodels.UserMessages
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.cancel
import kotlinx.coroutines.runBlocking
import okhttp3.mockwebserver.MockResponse
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Before
import org.junit.Rule
import org.junit.Test
import org.junit.rules.TemporaryFolder

class TasksControllerTest {
    @get:Rule val tmp = TemporaryFolder()
    @get:Rule val server = LocalServer()
    private val scope = CoroutineScope(SupervisorJob() + Dispatchers.Default)
    private lateinit var context: FakeContext
    private lateinit var tasks: TasksController

    @Before
    fun setUp() {
        context = FakeContext(tmp.newFolder())
        ServerConfig.save(context, server.url, "robin")
        server.answer = { path ->
            MockResponse().setBody(if (path.startsWith("/api/tasks")) """[{"id":"t1","title":"Bread","status":"needs_action"},{"id":"t2","title":"Milk","status":"needs_action"}]""" else "[]")
        }
        tasks = TasksController(ControllerContext(scope, UserMessages(), ResourceTexts) { ServerConfig.load(context).api() }, context)
        tasks.fetchTasks()
        LocalServer.until("the list") { tasks.tasks.value.size == 2 }
    }

    @After
    fun tearDown() = scope.cancel()

    private fun ids() = tasks.tasks.value.map { it.id }

    @Test
    fun `a deleted reminder stays away while Undo shows`() {
        tasks.deleteWithUndo("t1")
        assertEquals(listOf("t2"), ids())
        val before = server.asked.count { it == "GET /api/tasks" }
        tasks.fetchTasks()
        LocalServer.until("read again") { server.asked.count { it == "GET /api/tasks" } > before && !tasks.isLoadingTasks.value }
        assertEquals(listOf("t2"), ids())
    }

    @Test
    fun `leaving the app deletes it, and a server out of reach gets it later`() {
        var reachable = false
        val list = server.answer
        server.answer = { path -> if (path == "/api/tasks/t1") LocalServer.status(if (reachable) 404 else 503) else list(path) }
        tasks.deleteWithUndo("t1")
        tasks.sendDeletes()
        LocalServer.until("tried") { server.asked.any { it == "DELETE /api/tasks/t1" } }
        // Closed and opened again: the queue still has it, and a task already gone is deleted.
        reachable = true
        assertEquals(1, TaskActionQueue.pendingCount(context))
        assertEquals(0, runBlocking { TaskActionQueue.flush(context) })
        assertEquals(2, server.asked.count { it == "DELETE /api/tasks/t1" })
        assertEquals(listOf("t2"), ids())
    }
}
