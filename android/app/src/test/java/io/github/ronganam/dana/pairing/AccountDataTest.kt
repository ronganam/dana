package io.github.ronganam.dana.pairing

import io.github.ronganam.dana.data.money.MoneySignals
import io.github.ronganam.dana.data.network.Me
import io.github.ronganam.dana.data.network.ServerConfig
import io.github.ronganam.dana.data.network.TaskSnooze
import io.github.ronganam.dana.data.notifications.NotificationOutbox
import io.github.ronganam.dana.data.chat.ChatHistoryStore
import io.github.ronganam.dana.data.models.ChatMessage
import io.github.ronganam.dana.data.pairing.AccountData
import io.github.ronganam.dana.data.pairing.DevicePairing
import io.github.ronganam.dana.data.pairing.PairOutcome
import io.github.ronganam.dana.data.pairing.PairedDevice
import io.github.ronganam.dana.data.pairing.PairingClient
import io.github.ronganam.dana.data.signals.SignalEvent
import io.github.ronganam.dana.data.signals.SignalSync
import io.github.ronganam.dana.data.sync.CallUploadStore
import io.github.ronganam.dana.data.sync.TaskActionQueue
import io.github.ronganam.dana.testing.FakeContext
import io.github.ronganam.dana.testing.LocalServer
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.runBlocking
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Before
import org.junit.Rule
import org.junit.Test
import org.junit.rules.TemporaryFolder
import java.io.File

/** What waits for the server and what is shown offline belongs to the user paired then, and to nobody after. */
class AccountDataTest {
    @get:Rule val files = TemporaryFolder()
    @get:Rule val server = LocalServer()
    private lateinit var context: FakeContext

    @Before fun setUp() {
        context = FakeContext(files.root)
        // The phone was paired before, and its token is no longer taken: everything waits.
        server.answer = { LocalServer.status(401) }
        pair("Robin", "robin")
    }

    private fun pair(user: String, token: String, url: String = server.url) =
        DevicePairing.store(context, url, PairOutcome.Paired(token, PairedDevice(id = "d-$token", name = "Phone", userName = user, userId = if (user == "Robin") "u1" else "u2"), serverVersion = ""))

    private fun file(name: String) = File(files.root, name)

    /** Something in every store; the signals queue is one for the process, so it is looked at through [SignalSync]. */
    private fun fill() {
        Me.save(context, Me.Info("u1", "Robin", setOf("money", "shopping")))
        runBlocking { TaskActionQueue.snooze(context, "t1", TaskSnooze(minutes = 10)) }
        NotificationOutbox.addRemoved(context, "key", "clicked")
        MoneySignals.add(context, MoneySignals.build("k", "com.example.bank", "Bank", "Card", "Paid", 1)!!)
        CallUploadStore.mark(context, "call.m4a", CallUploadStore.State.QUEUED, path = "call.m4a")
        for (name in listOf("call_recordings/call.m4a", "now_cache.json", "chat_history/main.json", "cache/addon_screens/a.json"))
            file(name).apply { parentFile?.mkdirs() }.writeText("{}")
        ServerConfig.prefs(context).edit().putString("briefing_cache", "{}").putLong("push_last_seq", 7).putString("theme_mode", "DAY").apply()
    }

    private fun waiting() = listOf(
        TaskActionQueue.pendingCount(context), NotificationOutbox.size(context), MoneySignals.size(context),
        if (CallUploadStore.isKnown(context, "call.m4a")) 1 else 0,
        listOf("call_recordings/call.m4a", "now_cache.json", "chat_history/main.json", "cache/addon_screens/a.json").count { file(it).exists() },
    )

    @Test fun anotherUserFindsNothingOfTheLast() {
        fill()
        assertEquals(listOf(1, 1, 1, 1, 4), waiting())
        val times = AccountData.changed.value
        runBlocking { DevicePairing.unpair(context) }
        assertEquals("kept until it is known who pairs next", listOf(1, 1, 1, 1, 4), waiting())
        pair("Gal", "gal")
        assertEquals(listOf(0, 0, 0, 0, 0), waiting())
        assertNull(Me.cached(context))
        val prefs = ServerConfig.prefs(context)
        assertTrue(!prefs.contains("briefing_cache") && !prefs.contains("push_last_seq"))
        assertEquals("a setting stays", "DAY", prefs.getString("theme_mode", null))
        assertEquals("gal", ServerConfig.load(context).token)
        assertEquals("the screens start over", times + 1, AccountData.changed.value)
    }

    @Test fun pairedOverTheOldPairingItIsTheSame() {
        fill()
        pair("Gal", "gal")
        assertEquals(listOf(0, 0, 0, 0, 0), waiting())
    }

    @Test fun theSameNameOnAnotherServerIsAnotherUser() {
        fill()
        pair("Robin", "other", "https://dana.example.com")
        assertEquals(listOf(0, 0, 0, 0, 0), waiting())
    }

    @Test fun theSameUserPairingAgainKeepsWhatWaits() {
        fill()
        val times = AccountData.changed.value
        pair("Robin", "robin2")
        runBlocking { DevicePairing.unpair(context) }
        pair("Robin", "robin3")
        assertEquals(listOf(1, 1, 1, 1, 4), waiting())
        assertEquals(times, AccountData.changed.value)
        assertEquals("robin3", ServerConfig.load(context).token)
    }

    /** Pair with a code: the server answers with the user's [id] and [name]. */
    private fun pairAs(id: String, name: String) = runBlocking {
        server.answer = { path ->
            if (path == "/api/pair") LocalServer.status(200).setBody("""{"token":"tok-$id","device":{"id":"d-$id","name":"Phone"},"user":{"id":"$id","name":"$name"}}""")
            else LocalServer.status(401)
        }
        DevicePairing.store(context, server.url, PairingClient().pair(server.url, "ABCD-EFGH", "phone", "Phone") as PairOutcome.Paired)
    }

    @Test fun whoseItIsGoesByTheUsersIdNotTheName() {
        pairAs("u1", "Robin")
        fill()
        pairAs("u1", "Robin K.")
        assertEquals("renamed on the server", listOf(1, 1, 1, 1, 4), waiting())
        runBlocking { DevicePairing.unpair(context) }
        pairAs("u1", "Robin")
        assertEquals("and after Unpair", listOf(1, 1, 1, 1, 4), waiting())
        pairAs("u2", "Robin")
        assertEquals("another Robin", listOf(0, 0, 0, 0, 0), waiting())
    }

    @Test fun aPhoneUnpairedByTheOldVersionKnowsItsUserToo() {
        fill()  // what it knew of its user is the cached answer of /api/me
        ServerConfig.save(context, server.url, "")
        ServerConfig.prefs(context).edit().remove("paired_device").apply()
        pairAs("u1", "Robin")
        assertEquals(listOf(1, 1, 1, 1, 4), waiting())
    }

    @Test fun aConversationWrittenLateDoesNotComeBack() {
        val store = ChatHistoryStore(context, CoroutineScope(Dispatchers.Unconfined))
        pair("Gal", "gal")
        store.save("main", listOf(ChatMessage(sender = "You", message = "Robin's words", isUser = true)))
        Thread.sleep(300)
        assertTrue(!file("chat_history/main.json").exists())
        ChatHistoryStore(context, CoroutineScope(Dispatchers.Unconfined)).save("main", listOf(ChatMessage(sender = "You", message = "Gal's words", isUser = true)))
        LocalServer.until("Gal's own is kept") { file("chat_history/main.json").exists() }
    }

    @Test fun anUnpairedPhoneKeepsNoSignals() {
        SignalSync.queue(context).clear()
        val now = System.currentTimeMillis()
        runBlocking { DevicePairing.unpair(context) }
        SignalSync.add(context, listOf(SignalEvent.Unlock(now)), now = false)
        assertEquals(0, SignalSync.queue(context).pending().size)
        pair("Robin", "robin2")
        SignalSync.add(context, listOf(SignalEvent.Unlock(now)), now = false)
        assertEquals(1, SignalSync.queue(context).pending().size)
        pair("Gal", "gal")
        assertEquals(0, SignalSync.queue(context).pending().size)
    }
}
