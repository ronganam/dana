package io.github.ronganam.dana.sync

import androidx.work.workDataOf
import io.github.ronganam.dana.data.sync.CallUploads
import io.github.ronganam.dana.data.sync.RecordingMeta
import io.github.ronganam.dana.data.sync.RecordingsFolder
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Rule
import org.junit.Test
import org.junit.rules.TemporaryFolder
import java.io.File

class CallUploadsTest {
    @get:Rule val tmp = TemporaryFolder()

    /** The upload's input and every button's intent (Upload, Skip, Retry) are made of these. */
    @Test
    fun everythingKnownAboutACallGoesWithIt() {
        val meta = RecordingMeta(File("/copies/call.m4a"), "Robin", "2027-01-01T10:00:00", 84, "incoming", "+15550100")
        assertEquals(meta, CallUploads.metaOf(workDataOf(*CallUploads.fields(meta))))
        val unknown = meta.copy(durationSeconds = 0, direction = null, phoneNumber = null)
        assertEquals(unknown, CallUploads.metaOf(workDataOf(*CallUploads.fields(unknown))))
    }

    @Test
    fun aSharedRecordingNeverTakesTheNameOfOneStillWaiting() {
        fun share(words: String) = RecordingsFolder.place(tmp.newFile().apply { writeText(words) }, "recording.m4a")!!
        val first = share("one")
        val second = share("two")
        assertEquals(listOf("recording.m4a", "recording (2).m4a"), listOf(first.name, second.name))
        assertEquals(listOf("one", "two"), listOf(first.readText(), second.readText()))
        assertEquals("the same recording shared again", first, share("one"))
        assertFalse(File(tmp.root, "recording (3).m4a").exists())
    }
}
