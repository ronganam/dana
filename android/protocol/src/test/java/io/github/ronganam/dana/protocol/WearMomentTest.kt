package io.github.ronganam.dana.protocol

import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Test

class WearMomentTest {
    @Test fun aCardGoesThereAndBack() {
        val m = WatchMoment(
            id = "answer-l1", kicker = "Noa asks", title = "Are you free?", options = listOf(WatchMomentOption("Yes", "Yes, see you there"), WatchMomentOption("Navigate", phone = "dana://go?to=1")),
            no = "No", talk = WatchTalk("loop", "l1", "Are you free?"), until = 5, full = true, buzz = false, at = 7,
        )
        assertEquals(m, WatchMoment.decode(m.encode()))
        assertNull(WatchMoment.decode("main"))
    }

    @Test fun aVoiceTurnMaySayWhatItIsAbout() {
        val talk = WatchTalk("idea", "i1", "Add dinner")
        assertEquals(talk, WearConversationRef.decode(WearConversationRef(talk = talk).encode())!!.talk)
        // What an older watch sends.
        assertNull(WearConversationRef.decode("""{"conversation":"c1"}""")!!.talk)
        assertEquals(talk, WearReply.decode(WearReply(sessionId = "s1", talk = talk).encode())!!.talk)
    }
}
