package io.github.ronganam.dana.sync

import io.github.ronganam.dana.data.network.ApiJson
import io.github.ronganam.dana.data.network.ServerConfig
import io.github.ronganam.dana.data.network.TaskChanges
import io.github.ronganam.dana.data.shopping.ShoppingOp
import io.github.ronganam.dana.data.shopping.ShoppingOps
import io.github.ronganam.dana.data.shopping.ShoppingStore
import io.github.ronganam.dana.data.shopping.ShoppingSync
import io.github.ronganam.dana.data.sync.SubmitResult
import io.github.ronganam.dana.data.sync.TaskActionQueue
import io.github.ronganam.dana.testing.FakeContext
import io.github.ronganam.dana.testing.LocalServer
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.Job
import kotlinx.coroutines.cancelAndJoin
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch
import kotlinx.coroutines.runBlocking
import kotlinx.serialization.json.JsonObject
import org.junit.Assert.assertEquals
import org.junit.Before
import org.junit.Rule
import org.junit.Test
import org.junit.rules.TemporaryFolder
import java.io.File
import java.util.UUID

/** [TaskActionQueue] with a server: what it sends, and what stays for later. */
class TaskActionSendTest {
    @get:Rule val tmp = TemporaryFolder()
    @get:Rule val server = LocalServer()
    private lateinit var context: FakeContext

    @Before
    fun setUp() {
        context = FakeContext(tmp.newFolder())
        ServerConfig.save(context, server.url, "robin")
    }

    private fun queued(task: String, kind: String, payload: String, ageMs: Long = 0) = TaskActionQueue.Action(
        UUID.randomUUID().toString(), task, kind, ApiJson.parseToJsonElement(payload) as JsonObject, System.currentTimeMillis() - ageMs)

    private fun keep(vararg actions: TaskActionQueue.Action) =
        File(context.filesDir, "pending_task_actions.json").writeText(TaskActionQueue.encode(actions.toList()))

    @Test
    fun `a snooze sent late rings when the phone said it would`() = runBlocking {
        keep(
            queued("t1", "snooze", """{"type":"time","minutes":60}""", ageMs = 20 * 60_000L),
            queued("t2", "snooze", """{"type":"time","minutes":60}""", ageMs = 2 * 3600_000L),
            queued("t3", "snooze", """{"type":"wake"}""", ageMs = 3600_000L),
            queued("t4", "snooze", """{"type":"time","minutes":60}""", ageMs = -3600_000L),  // the clock was set back
        )
        TaskActionQueue.flush(context)
        assertEquals(
            listOf(40, 1, null, 60),
            server.asked.map { Regex("\"minutes\":(\\d+)").find(it)?.groupValues?.get(1)?.toInt() })
    }

    @Test
    fun `a removed device's changes wait for the next pairing`() = runBlocking {
        server.answer = { LocalServer.status(401) }
        keep(queued("t1", "status", """{"status":"completed"}"""), queued("t2", "status", """{"status":"completed"}"""))
        assertEquals("nothing to try again soon", 0, TaskActionQueue.flush(context))
        assertEquals(2, TaskActionQueue.pendingCount(context))
        assertEquals("the rest would be refused the same way", 1, server.asked.size)
        assertEquals(SubmitResult.QUEUED, TaskActionQueue.complete(context, "t3"))
        assertEquals(3, TaskActionQueue.pendingCount(context))
        server.answer = { LocalServer.status(404) }
        TaskActionQueue.flush(context)
        assertEquals("a deleted reminder's change is dropped", 0, TaskActionQueue.pendingCount(context))
    }

    @Test
    fun `a change is kept when its screen closes while it is being sent`() = runBlocking {
        server.answer = { LocalServer.after(3_000) }
        val screen = launch(Dispatchers.Default) { TaskActionQueue.complete(context, "t1") }
        LocalServer.until("the request") { server.asked.isNotEmpty() }
        screen.cancelAndJoin()
        assertEquals(1, TaskActionQueue.pendingCount(context))
        server.answer = { LocalServer.status(200) }
        assertEquals(0, TaskActionQueue.flush(context))
        assertEquals(2, server.asked.size)
    }

    /** [first] is being sent and [then] waits behind it when the screen closes: what is kept. */
    private fun closedBehindASlowOne(first: suspend () -> Unit, then: suspend () -> Unit): List<String> = runBlocking {
        server.answer = { LocalServer.after(4_000) }
        val screen = CoroutineScope(Job() + Dispatchers.Default)
        screen.launch { first() }
        LocalServer.until("the request") { server.asked.isNotEmpty() }
        screen.launch { then() }
        delay(300)
        screen.coroutineContext[Job]!!.cancelAndJoin()
        val kept = File(context.filesDir, "pending_task_actions.json").takeIf { it.exists() }?.readText() ?: "[]"
        TaskActionQueue.decode(kept).map { "${it.kind} ${it.payload}" }
    }

    @Test
    fun `an Undo behind a slow Done is kept instead of it`() {
        assertEquals(listOf("""status {"status":"needs_action"}"""), closedBehindASlowOne(
            { TaskActionQueue.complete(context, "t1") }, { TaskActionQueue.setStatus(context, "t1", "needs_action") }))
    }

    @Test
    fun `a Done behind a slow edit is kept with it`() {
        assertEquals(listOf("""update {"title":"B"}""", """status {"status":"completed"}"""), closedBehindASlowOne(
            { TaskActionQueue.update(context, "t1", TaskChanges(title = "B")) }, { TaskActionQueue.complete(context, "t1") }))
    }

    @Test
    fun `an Undo while the Done is being sent goes after it`() = runBlocking {
        server.answer = { LocalServer.after(500) }
        val done = launch(Dispatchers.Default) { TaskActionQueue.complete(context, "t1") }
        LocalServer.until("the request") { server.asked.isNotEmpty() }
        assertEquals(SubmitResult.SENT, TaskActionQueue.setStatus(context, "t1", "needs_action"))
        done.join()
        assertEquals(listOf("completed", "needs_action"), server.asked.map { Regex("\"status\":\"(\\w+)").find(it)?.groupValues?.get(1) })
        assertEquals(0, TaskActionQueue.pendingCount(context))
    }

    @Test
    fun `a new time is not undone by an older snooze`() = runBlocking {
        keep(queued("t1", "snooze", """{"type":"time","minutes":60}"""))
        TaskActionQueue.update(context, "t1", ApiJson.decodeFromString(TaskChanges.serializer(), """{"triggers":{"time":"2027-01-05T09:00:00"}}"""))
        TaskActionQueue.flush(context)
        assertEquals(listOf("PUT"), server.asked.map { it.substringBefore(' ') })
    }

    @Test
    fun `the assistant sheet's process leaves the queues to the app's`() = runBlocking {
        keep(queued("t1", "status", """{"status":"completed"}"""))
        ServerConfig.inSheetForTest = true
        try {
            TaskActionQueue.flushAsync(context)
            assertEquals(0, TaskActionQueue.flush(context))
            File(context.filesDir, ShoppingStore.QUEUE).writeText(ShoppingOps.encodeAll(listOf(ShoppingOp.ClearBought("o1", "l"))))
            ShoppingSync.flushAsync(context)
            delay(500)
        } finally {
            ServerConfig.inSheetForTest = false
        }
        assertEquals(emptyList<String>(), server.asked.toList())
        assertEquals("the app sends it", 0, TaskActionQueue.flush(context))
        assertEquals(1, server.asked.size)
        ShoppingSync.forget(context)
    }

    @Test
    fun `a refused change leaves what waited before it`() = runBlocking {
        keep(queued("t1", "status", """{"status":"completed"}"""))
        server.answer = { LocalServer.status(400) }
        assertEquals(SubmitResult.REJECTED, TaskActionQueue.update(context, "t1", TaskChanges(title = "")))
        assertEquals(1, TaskActionQueue.pendingCount(context))
    }

    @Test
    fun `a newer edit the server took is not undone by an older one`() = runBlocking {
        keep(queued("t1", "update", """{"title":"A","description":"kept"}"""))
        TaskActionQueue.update(context, "t1", TaskChanges(title = "B"))
        TaskActionQueue.flush(context)
        assertEquals(listOf("""PUT /api/tasks/t1 {"title":"B"}""", """PUT /api/tasks/t1 {"description":"kept"}"""), server.asked.toList())
    }
}
