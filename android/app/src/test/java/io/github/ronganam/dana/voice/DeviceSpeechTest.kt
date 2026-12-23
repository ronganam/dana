package io.github.ronganam.dana.voice

import io.github.ronganam.dana.data.voice.DeviceSpeech
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class DeviceSpeechTest {
    @Test
    fun theServerRecognisesSpeechAsSoonAsItShowsTheWordsLive() {
        assertFalse(DeviceSpeech.byDefault(oldSwitch = true, serverIsLive = true))
        assertTrue("a server without live words: this phone, as before", DeviceSpeech.byDefault(oldSwitch = true, serverIsLive = false))
        assertFalse("the old switch was off: the server, as before", DeviceSpeech.byDefault(oldSwitch = false, serverIsLive = false))
    }
}
