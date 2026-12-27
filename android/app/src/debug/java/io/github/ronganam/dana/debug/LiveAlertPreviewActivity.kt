package io.github.ronganam.dana.debug

import android.os.Bundle
import androidx.activity.ComponentActivity
import io.github.ronganam.dana.data.network.ApiJson
import io.github.ronganam.dana.push.LiveActivities
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch
import kotlinx.serialization.json.jsonObject
import java.time.Instant

/**
 * Debug builds only: a `live` push as the server sends it for a watched train, through [LiveActivities].
 * Extras: `say` `off` (default) | `board` | `quiet` (it no longer insists) | `end`; `seconds` until the moment; `wait` seconds first
 * (to lock the phone).
 *
 * `adb shell am start -n io.github.ronganam.dana/.debug.LiveAlertPreviewActivity --es say off --ei seconds 60 --ei wait 5`
 */
class LiveAlertPreviewActivity : ComponentActivity() {
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        val say = intent.getStringExtra("say") ?: "off"
        val wait = intent.getIntExtra("wait", 0)
        val seconds = intent.getIntExtra("seconds", 60).toLong()
        val app = applicationContext
        CoroutineScope(Dispatchers.IO).launch {
            delay(wait * 1000L)
            val to = Instant.now().plusSeconds(seconds)
            val (title, text) = if (say == "board") "Board now · Platform 1" to "Departs 07:49 · on time · Arrives 08:40"
            else "Get off next · TLV Savidor" to "Arrives 08:40 · Platform 3"
            val alert = if (say == "quiet") "" else "$say:${System.currentTimeMillis()}"
            val one = """{"id":"x:t","addon":"x","source":"Trains","rev":1,"title":"$title","text":"$text","context":"Haifa Hof HaKarmel → TLV Savidor · Train 402",
                "icon":"train-front","tone":"good","countdown":{"to":"$to","label":"Arrives"},"open":"/","alert":"$alert","insist":${say != "quiet"}}"""
            LiveActivities.show(app, ApiJson.parseToJsonElement("""{"activities":[${if (say == "end") "" else one}]}""").jsonObject)
        }
        finish()
    }
}
