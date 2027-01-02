package io.github.ronganam.dana.wear.ui

import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Test

/** An answer given on the watch that did not get to the phone. */
class UnsentCardTest {
    private val answered = WearPendingExtension("Looked at 20 messages")
    private val newer = WearPendingExtension("Looked at 40 messages")

    @Test fun theCardComesBackToBeAnsweredAgain() = assertEquals(answered, unsentCard(null, answered))

    @Test fun aNewerCardStays() = assertEquals(newer, unsentCard(newer, answered))

    @Test fun withNothingAnsweredNothingComesBack() = assertNull(unsentCard<WearPendingExtension>(null, null))
}
