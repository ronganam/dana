package io.github.ronganam.dana.push

import android.app.NotificationManager
import android.app.PendingIntent
import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.util.Log
import android.widget.Toast
import androidx.core.net.toUri
import androidx.work.BackoffPolicy
import androidx.work.Constraints
import androidx.work.CoroutineWorker
import androidx.work.ExistingWorkPolicy
import androidx.work.NetworkType
import androidx.work.OneTimeWorkRequestBuilder
import androidx.work.WorkManager
import androidx.work.WorkerParameters
import androidx.work.workDataOf
import io.github.ronganam.dana.R
import io.github.ronganam.dana.data.network.HttpResult
import io.github.ronganam.dana.data.network.NowApi
import io.github.ronganam.dana.data.network.ServerConfig
import io.github.ronganam.dana.data.network.text
import io.github.ronganam.dana.data.sync.LiveRefresh
import io.github.ronganam.dana.data.sync.TaskActionQueue
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import kotlinx.coroutines.withTimeoutOrNull
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonObject
import java.util.concurrent.TimeUnit

/** On the intent a tapped notification opens the app with: the id of the thing Dana said (`MainActivity`). */
const val EXTRA_SAY_OPENED = "io.github.ronganam.dana.SAY_OPENED"

/** Something Dana said unasked, as its push offers it (`data.say`; server docs/speak.md): its [answers] become the buttons. */
data class Say(val id: String, val answers: List<Answer>) {
    data class Answer(val answer: String, val label: String)

    companion object {
        /** How the tags of these notifications start. */
        const val TAG = "say-"

        /** Android shows three buttons at most. */
        private const val MAX_ANSWERS = 3

        /** A `notify` event's `say`; null without one. Labels as the server wrote them. */
        fun from(event: JsonObject): Say? {
            val o = event["say"] as? JsonObject ?: return null
            val id = o.text("id")?.takeIf { it.isNotBlank() } ?: return null
            val answers = (o["answers"] as? JsonArray).orEmpty().mapNotNull { a ->
                val answer = (a as? JsonObject)?.text("answer")?.takeIf { it.isNotBlank() } ?: return@mapNotNull null
                a.text("label")?.takeIf { it.isNotBlank() }?.let { Answer(answer, it) }
            }
            return Say(id, answers.take(MAX_ANSWERS))
        }
    }
}

/**
 * Sends the user's answers to what Dana said (`POST /api/says/{id}`): tried at
 * once, and by [SayAnswerWorker] with a network constraint and a backoff while
 * the server is out of reach.
 */
object SayAnswers {
    private const val TAG = "SayAnswers"
    private const val IMMEDIATE_TIMEOUT_MS = 6_000L
    private const val OPENED = "open"
    private val scope = CoroutineScope(SupervisorJob() + Dispatchers.IO)

    /** What became of one attempt; [message] is the server's sentence, "" when it said none. */
    sealed interface Outcome {
        data class Taken(val message: String) : Outcome
        data class Refused(val message: String) : Outcome
        /** Out of reach or failing: worth another try. */
        data object Later : Outcome
    }

    /** One attempt. */
    suspend fun attempt(api: NowApi, id: String, answer: String): Outcome = try {
        outcome(api.answerSay(id, answer))
    } catch (e: CancellationException) {
        throw e
    } catch (e: Exception) {
        Log.w(TAG, "Answer not delivered: ${e.message}")
        Outcome.Later
    }

    private fun outcome(r: HttpResult): Outcome = when {
        r.ok -> Outcome.Taken(r.json().text("message").orEmpty())
        TaskActionQueue.isRetryable(r.code) -> Outcome.Later
        else -> Outcome.Refused(r.error)
    }

    /** Send [answer] now or keep it for later; the words to show, "" for none. */
    suspend fun submit(context: Context, id: String, answer: String): String {
        val app = context.applicationContext
        val done = withTimeoutOrNull(IMMEDIATE_TIMEOUT_MS) { attempt(ServerConfig.load(app).api().now, id, answer) } ?: Outcome.Later
        return when (done) {
            is Outcome.Taken -> { LiveRefresh.ping("say"); done.message }
            is Outcome.Refused -> done.message
            Outcome.Later -> { SayAnswerWorker.schedule(app, id, answer); app.getString(R.string.toast_answer_waits) }
        }
    }

    /** Its notification was tapped: counted by the server, nothing to tell the user. */
    fun opened(context: Context, id: String) {
        scope.launch { submit(context, id, OPENED) }
    }
}

/** An answer given while the server was out of reach; the last one given wins. Given up after about a day. */
class SayAnswerWorker(appContext: Context, params: WorkerParameters) : CoroutineWorker(appContext, params) {
    override suspend fun doWork(): Result {
        val id = inputData.getString(ID) ?: return Result.failure()
        val answer = inputData.getString(ANSWER) ?: return Result.failure()
        return when (SayAnswers.attempt(ServerConfig.load(applicationContext).api().now, id, answer)) {
            is SayAnswers.Outcome.Taken -> { LiveRefresh.ping("say"); Result.success() }
            is SayAnswers.Outcome.Refused -> Result.failure()
            SayAnswers.Outcome.Later -> if (runAttemptCount < MAX_ATTEMPTS) Result.retry() else Result.failure()
        }
    }

    companion object {
        private const val ID = "id"
        private const val ANSWER = "answer"
        /** 1 + 2 + … minutes between them. */
        private const val MAX_ATTEMPTS = 50

        fun schedule(context: Context, id: String, answer: String) {
            val request = OneTimeWorkRequestBuilder<SayAnswerWorker>()
                .setInputData(workDataOf(ID to id, ANSWER to answer))
                .setConstraints(Constraints.Builder().setRequiredNetworkType(NetworkType.CONNECTED).build())
                .setBackoffCriteria(BackoffPolicy.LINEAR, 1, TimeUnit.MINUTES)
                .setInitialDelay(30, TimeUnit.SECONDS)
                .build()
            WorkManager.getInstance(context).enqueueUniqueWork("say-answer-$id", ExistingWorkPolicy.REPLACE, request)
        }
    }
}

/** An answer pressed on the notification: it goes away, the answer is sent in the background, and Dana's reply shows as a toast. */
class SayReceiver : BroadcastReceiver() {
    override fun onReceive(context: Context, intent: Intent) {
        val id = intent.getStringExtra(EXTRA_ID) ?: return
        val answer = intent.getStringExtra(EXTRA_ANSWER) ?: return
        val app = context.applicationContext
        (app.getSystemService(Context.NOTIFICATION_SERVICE) as NotificationManager)
            .cancel(intent.getStringExtra(EXTRA_TAG), intent.getIntExtra(EXTRA_NUMBER, 0))
        val pending = goAsync()
        CoroutineScope(SupervisorJob() + Dispatchers.IO).launch {
            try {
                val words = SayAnswers.submit(app, id, answer)
                if (words.isNotBlank()) withContext(Dispatchers.Main) { Toast.makeText(app, words, Toast.LENGTH_SHORT).show() }
            } catch (e: Exception) {
                Log.w("SayReceiver", "Answer $answer failed", e)
            } finally {
                pending.finish()
            }
        }
    }

    companion object {
        private const val EXTRA_ID = "say_id"
        private const val EXTRA_ANSWER = "say_answer"
        private const val EXTRA_TAG = "say_tag"
        private const val EXTRA_NUMBER = "say_number"

        /** The button's intent; its data names the thing and the answer, so no two are ever the same. */
        fun intent(context: Context, id: String, answer: String, tag: String?, number: Int): PendingIntent {
            val i = Intent(context, SayReceiver::class.java)
                .setData("dana-say://answer/${android.net.Uri.encode(id)}/${android.net.Uri.encode(answer)}".toUri())
                .putExtra(EXTRA_ID, id).putExtra(EXTRA_ANSWER, answer).putExtra(EXTRA_TAG, tag).putExtra(EXTRA_NUMBER, number)
            return PendingIntent.getBroadcast(context, "$id/$answer".hashCode(), i, PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE)
        }
    }
}
