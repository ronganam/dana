package io.github.ronganam.dana.voice

import io.github.ronganam.dana.data.voice.PcmStream
import io.github.ronganam.dana.data.voice.VoiceInput
import io.github.ronganam.dana.ui.viewmodels.MicCapture
import kotlinx.coroutines.runBlocking
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

/**
 * The phone's push-to-talk end of speech (server-transcribed path): the
 * speech threshold follows the room, so a quiet voice in a quiet room is
 * heard and a noisy room still ends the turn. Time is the chunks' own (80 ms
 * each), so nothing here sleeps.
 */
class MicCaptureTest {

    @After
    fun reset() {
        VoiceInput.source = null
        VoiceInput.maxUtteranceMs = 60_000L
        VoiceInput.silenceRms = 800.0
    }

    /** One 80 ms chunk per level (a square wave of that RMS); reading past the end returns 0 forever. */
    private class Room(levels: List<Int>) : PcmStream {
        private val queue = ArrayDeque(levels)
        var now = 0L
        var read = 0

        override fun read(buffer: ByteArray): Int {
            val level = queue.removeFirstOrNull() ?: 0
            now += 80
            read++
            for (i in buffer.indices step 2) {
                val v = if ((i / 2) % 2 == 0) level else -level
                buffer[i] = (v and 0xFF).toByte()
                buffer[i + 1] = (v shr 8).toByte()
            }
            return buffer.size
        }

        override fun close() {}
    }

    private fun chunks(level: Int, ms: Long) = List((ms / 80).toInt()) { level }

    private fun capture(room: Room, keepGoing: () -> Boolean = { room.read < 2_000 }, talking: () -> Boolean = { false }, held: () -> Boolean = { false }): Pair<MicCapture, Boolean> {
        val mic = MicCapture(openMic = { room }, clock = { room.now })
        val ended = runBlocking { mic.capture(keepGoing = keepGoing, onChunk = {}, talking = talking, held = held) }
        return mic to ended
    }

    @Test
    fun aQuietVoiceInAQuietRoomIsHeardAndEndsTheTurn() {
        // 600 RMS was below the old fixed 800: the words were dropped as "no speech".
        val room = Room(chunks(80, 400) + chunks(600, 1_200) + chunks(80, 3_000))
        val (mic, ended) = capture(room)
        assertTrue("silence after speech ends it", ended)
        assertTrue(mic.heardSpeech)
        // Ended about endOfSpeechMs after the last word, not at the end of the recording.
        assertTrue("ended at ${room.now} ms", room.now in 1_600L + VoiceInput.endOfSpeechMs..1_600L + VoiceInput.endOfSpeechMs + 400)
    }

    @Test
    fun aNoisyRoomStillEndsTheTurnAfterSpeech() {
        // A TV at 1500 RMS was always "speech" for the fixed threshold: listening never stopped.
        val room = Room(chunks(1_500, 400) + chunks(6_000, 1_200) + chunks(1_500, 5_000))
        val (mic, ended) = capture(room)
        assertTrue(ended)
        assertTrue(mic.heardSpeech)
        assertTrue("ended at ${room.now} ms", room.now < 1_600L + VoiceInput.endOfSpeechMs + 400)
    }

    @Test
    fun peopleTalkingAcrossTheRoomDontKeepTheTurnOpen() {
        // The TV after "Hey Dana, what's the weather": the voice at ~2000, then the room's
        // chatter at 300, above the 1.6× floor threshold the TV sets, kept listening for seconds.
        val room = Room(chunks(2_000, 1_200) + chunks(300, 5_000))
        VoiceInput.source = { room }
        VoiceInput.silenceRms = 200.0
        val (_, ended) = capture(room)
        assertTrue(ended)
        assertTrue("ended at ${room.now} ms", room.now <= 1_200L + VoiceInput.endOfSpeechMs + 160)
    }

    @Test
    fun aQuieterLastWordStillCounts() {
        // The voice drops by half for its last word (-6 dB): still speech.
        val room = Room(chunks(80, 400) + chunks(2_000, 1_200) + chunks(1_000, 800) + chunks(80, 3_000))
        val (_, ended) = capture(room)
        assertTrue(ended)
        assertTrue("ended at ${room.now} ms", room.now >= 2_400L + VoiceInput.endOfSpeechMs)
    }

    @Test
    fun nothingSaidGivesUpWithoutSpeech() {
        val room = Room(chunks(120, 10_000))
        val (mic, ended) = capture(room)
        assertTrue(ended)
        assertFalse(mic.heardSpeech)
        assertTrue("gave up at ${room.now} ms", room.now <= VoiceInput.noSpeechTimeoutMs + 400)
    }

    @Test
    fun aVoiceTooQuietToMeasureCountsOnceItsWordsAreUnderstood() {
        // Barely over the room: by loudness alone nothing was said.
        val room = Room(chunks(120, 400) + chunks(200, 12_000))
        val (mic, ended) = capture(room, talking = { room.now in 1_000L..5_000L })
        assertTrue(ended)
        assertTrue(mic.heardSpeech)
        assertTrue("ended at ${room.now} ms", room.now in 5_000L + VoiceInput.endOfSpeechMs..5_000L + VoiceInput.endOfSpeechMs + 400)
    }

    @Test
    fun wordsFromTheRoomDoNotHoldALoudVoicesTurnOpen() {
        // The user stops at 1.6 s; the TV behind them goes on being understood.
        val room = Room(chunks(80, 400) + chunks(5_000, 1_200) + chunks(300, 12_000))
        val (_, ended) = capture(room, talking = { true })
        assertTrue(ended)
        assertTrue("ended at ${room.now} ms", room.now <= 1_600L + VoiceInput.endOfSpeechMs + 400)
    }

    @Test
    fun oneClickIsNotSpeech() {
        val room = Room(chunks(100, 400) + listOf(9_000) + chunks(100, 6_000))
        val (mic, _) = capture(room)
        assertFalse(mic.heardSpeech)
    }

    @Test
    fun aRoomThatNeverGoesQuietIsSentAtTheLongestUtterance() {
        VoiceInput.maxUtteranceMs = 5_000L
        // Speech-level sound all along (someone talking nearby the whole time).
        val room = Room(chunks(5_000, 20_000))
        val (_, ended) = capture(room)
        assertTrue(ended)
        assertTrue("stopped at ${room.now} ms", room.now in 5_000L..5_200L)
    }

    @Test
    fun aStopFromOutsideIsNotAnEndOfSpeech() {
        val room = Room(chunks(5_000, 20_000))
        val (_, ended) = capture(room, keepGoing = { room.read < 10 })
        assertFalse(ended)
        assertEquals(10, room.read)
    }

    @Test
    fun theKiosksOwnMicKeepsItsConfiguredThreshold() {
        // A VoiceInput.source sets silenceRms itself: 600 stays below the 800 default there.
        val room = Room(chunks(80, 400) + chunks(600, 1_200) + chunks(80, 6_000))
        VoiceInput.source = { room }
        val (mic, _) = capture(room)
        assertFalse(mic.heardSpeech)
    }

    @Test
    fun aMicrophoneStillOpeningWhenTheUserStoppedIsFreed() {
        val calls = mutableListOf<String>()
        lateinit var mic: MicCapture
        mic = MicCapture(openMic = {
            // The second tap comes while the microphone opens: there is nothing to free yet.
            mic.release()
            MicCapture.MicStream(read = { 0 }, stop = { calls += "stop"; error("never started") }, free = { calls += "free" })
        })
        runBlocking { mic.capture(keepGoing = { false }, onChunk = {}) }
        mic.release()
        assertEquals("once, also when it can't be stopped", listOf("stop", "free"), calls)
    }

    @Test
    fun aHeldButtonOutlastsSilenceAndTheLongestUtterance() {
        // Ten seconds of thinking before the first word and in the middle, over a minute in all.
        val room = Room(chunks(80, 10_000) + chunks(5_000, 2_000) + chunks(80, 10_000) + chunks(5_000, 60_000))
        val (mic, ended) = capture(room, keepGoing = { room.now < 82_000 }, held = { true })
        assertFalse(ended)
        assertEquals(82_000L, room.now)
        assertTrue(mic.heardSpeech)
    }

    @Test
    fun afterATapThePauseIsCountedFromWhenTheFingerWasLifted() {
        val room = Room(chunks(5_000, 400) + chunks(80, 20_000))
        val (_, ended) = capture(room, held = { room.now < 5_000 })
        assertTrue(ended)
        assertTrue("ended at ${room.now} ms", room.now in 5_000L + VoiceInput.endOfSpeechMs - 80..5_000L + VoiceInput.endOfSpeechMs + 400)
    }

    @Test
    fun aWordSaidAtOnceIsSoundEvenWithNoQuietBeforeIt() {
        // Nothing to measure the voice against: it is not "speech" by the room's floor.
        val word = Room(chunks(2_000, 560))
        val (mic, _) = capture(word, keepGoing = { word.now < 560 }, held = { true })
        assertFalse(mic.heardSpeech)
        assertTrue(mic.heardSound)
        val quiet = Room(chunks(80, 560))
        assertFalse(capture(quiet, keepGoing = { quiet.now < 560 }, held = { true }).first.heardSound)
    }

    @Test
    fun theLevelShownFollowsTheVoiceAndNotTheRoom() {
        val (room, quiet, normal, loud) = listOf(80.0, 600.0, 1_500.0, 3_000.0).map { MicCapture.shownLevel(it, 250.0) }
        assertEquals(0f, room)
        assertTrue("$quiet $normal $loud", quiet > 0.3f && normal > quiet + 0.2f && loud > normal + 0.1f)
        assertEquals(1f, MicCapture.shownLevel(20_000.0, 250.0))
    }
}
