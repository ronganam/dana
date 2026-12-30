package io.github.ronganam.dana.push

import android.app.KeyguardManager
import android.app.NotificationManager
import android.app.PendingIntent
import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.net.Uri
import android.os.Build
import android.util.Log
import android.widget.Toast
import androidx.core.app.NotificationCompat
import androidx.core.app.RemoteInput
import androidx.work.CoroutineWorker
import androidx.work.ExistingWorkPolicy
import androidx.work.OneTimeWorkRequestBuilder
import androidx.work.WorkManager
import androidx.work.WorkerParameters
import androidx.work.workDataOf
import io.github.ronganam.dana.DanaWidgets
import io.github.ronganam.dana.R
import io.github.ronganam.dana.data.models.DraftAnswer
import io.github.ronganam.dana.data.network.ApiException
import io.github.ronganam.dana.data.network.NowApi
import io.github.ronganam.dana.data.network.ServerConfig
import io.github.ronganam.dana.data.network.text
import io.github.ronganam.dana.data.sync.LiveRefresh
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonObject

/**
 * The answer Dana prepared, on the notification that somebody waits for one (`data.answer` of a `notify` event; server
 * docs/notifications.md, "Prepared answers"): [options] are the whole texts, sent by a button in exactly those words;
 * none when the user has to add something first. [madeAt] says which answer this is: the server sends no older one.
 */
data class ReadyAnswer(val loopId: String, val to: String, val madeAt: String, val options: List<Option>) {
    data class Option(val label: String, val text: String)

    companion object {
        /** What an expanded notification shows whole above its buttons: lines of about this many characters. */
        private const val LINES = 8
        private const val LINE_CHARS = 40
        private const val MAX_OPTIONS = 2
        /** What the server calls the only answer. */
        private const val ONLY = "Reply"

        /**
         * A `notify` event's answer; null without one. A button sends only words that are on the notification and that it
         * shows whole ([text] is its text), else there is just writing one's own.
         */
        fun from(event: JsonObject, text: String): ReadyAnswer? {
            val o = event["answer"] as? JsonObject ?: return null
            val loop = o.text("loop_id")?.takeIf { it.isNotBlank() } ?: return null
            val madeAt = o.text("made_at")?.takeIf { it.isNotBlank() } ?: return null
            val all = optionsOf(event)
            val shown = all.size <= MAX_OPTIONS && all.all { text.contains(it.text) } &&
                text.lines().sumOf { maxOf(1, (it.length + LINE_CHARS - 1) / LINE_CHARS) } <= LINES
            return ReadyAnswer(loop, o.text("to").orEmpty(), madeAt, if (shown) all else emptyList())
        }

        /**
         * The answer of a need on the user's list, and the text to show with it: [text] and the answers written out as in the
         * push. When the two don't both fit whole, the first stands alone, never one side of a yes and no.
         */
        fun written(event: JsonObject, text: String): Pair<ReadyAnswer, String>? {
            fun out(all: List<Option>) = (listOf(text) + all.map { o -> if (o.label.isBlank()) o.text else "${o.label}: ${o.text}" }).filter { it.isNotBlank() }.joinToString("\n")
            val all = optionsOf(event)
            val whole = from(event, out(all))?.let { it to out(all) } ?: return null
            if (whole.first.options.isNotEmpty() || all.size < 2 || all.map { it.label }.toSet() == setOf("Yes", "No")) return whole
            val o = event["answer"] as JsonObject
            val one = JsonObject(mapOf("answer" to JsonObject(o + ("options" to JsonArray((o["options"] as JsonArray).take(1))))))
            return from(one, out(all.take(1)))?.takeIf { it.options.isNotEmpty() }?.let { it to out(all.take(1)) } ?: whole
        }

        /** The whole answers an event has, shown or not. */
        fun optionsOf(event: JsonObject): List<Option> =
            ((event["answer"] as? JsonObject)?.get("options") as? JsonArray).orEmpty().mapNotNull { x ->
                val words = (x as? JsonObject)?.text("text")?.takeIf { it.isNotBlank() } ?: return@mapNotNull null
                Option(x.text("label").orEmpty(), words)
            }

        /** The button of [option]: "Yes", "No", or "Send" for the only one. */
        fun button(option: Option, send: String): String = option.label.takeIf { it.isNotBlank() && it != ONLY } ?: send
    }
}

/** Sends an answer from its notification: once, never again by itself. */
object ReadyAnswers {
    private const val TAG = "ReadyAnswers"

    /** What became of it, in words; [sent] false: the notification stays with [words], and a tap shows the question. */
    data class Result(val sent: Boolean, val words: String)

    /** [unknown]: what to say when no word came back, so nobody knows whether it left. */
    suspend fun send(api: NowApi, loopId: String, text: String, madeAt: String, unknown: String): Result = try {
        when (val done = api.sendDraft("loop:$loopId", loopId, text, madeAt, brief = true)) {
            is DraftAnswer.Sent -> Result(true, done.result.message)
            // Settled already: nothing left to do about it.
            is DraftAnswer.Answered -> Result(true, done.sentence)
            is DraftAnswer.MovedOn -> Result(false, done.sentence)
            is DraftAnswer.Written -> Result(false, unknown)
        }
    } catch (e: ApiException) {
        Log.w(TAG, "Answer refused: ${e.code}")
        Result(false, e.message?.takeIf { it.isNotBlank() } ?: unknown)
    } catch (e: CancellationException) {
        throw e
    } catch (e: Exception) {
        Log.w(TAG, "No word on the answer: ${e.javaClass.simpleName}")
        Result(false, unknown)
    }
}

/**
 * Sends the answer whose button was pressed (the server reads the chat first, which can take longer than a broadcast may).
 * Once: a run that was cut off is not started over, it says that nobody knows. What stopped the answer comes back in the
 * notification's place, with the words the user wrote themselves.
 */
class AnswerWorker(appContext: Context, params: WorkerParameters) : CoroutineWorker(appContext, params) {
    override suspend fun doWork(): Result {
        val app = applicationContext
        val loopId = inputData.getString(LOOP) ?: return Result.failure()
        val text = inputData.getString(TEXT) ?: return Result.failure()
        val unknown = app.getString(R.string.answer_no_word)
        val done = if (runAttemptCount > 0) ReadyAnswers.Result(false, unknown)
            else ReadyAnswers.send(ServerConfig.load(app).api().now, loopId, text, inputData.getString(MADE).orEmpty(), unknown)
        LiveRefresh.ping("answer")
        if (done.sent) withContext(Dispatchers.Main) { Toast.makeText(app, done.words, Toast.LENGTH_SHORT).show() }
        else {
            DanaWidgets.notAnswered(app, "loop:$loopId")
            PhoneEvents.notSent(app, app.getString(R.string.answer_look, inputData.getString(TO).orEmpty()),
                if (inputData.getBoolean(OWN, false)) done.words + "\n" + app.getString(R.string.answer_yours, text) else done.words, inputData.getString(TAG))
        }
        return Result.success()
    }

    companion object {
        private const val LOOP = "loop"
        private const val TEXT = "text"
        private const val MADE = "made"
        private const val TO = "to"
        private const val TAG = "tag"
        private const val OWN = "own"
        /** What WorkManager keeps of one input is 10 KB. */
        const val MAX_TEXT = 2000

        /** A second press while one runs does nothing. */
        fun start(context: Context, loopId: String, text: String, own: Boolean, madeAt: String, to: String, tag: String?) {
            val request = OneTimeWorkRequestBuilder<AnswerWorker>()
                .setInputData(workDataOf(LOOP to loopId, TEXT to text, OWN to own, MADE to madeAt, TO to to, TAG to tag)).build()
            WorkManager.getInstance(context).enqueueUniqueWork("answer-$loopId", ExistingWorkPolicy.KEEP, request)
        }
    }
}

/**
 * A button on "Answer …": Yes / No / Send (the text on the notification) or Write (the user's own
 * words). Each needs the phone unlocked. The notification goes at once and [AnswerWorker] sends.
 */
class AnswerReceiver : BroadcastReceiver() {
    override fun onReceive(context: Context, intent: Intent) {
        val loopId = intent.data?.getQueryParameter("loop") ?: return
        val shown = intent.getStringExtra(EXTRA_TEXT)
        val text = (shown ?: RemoteInput.getResultsFromIntent(intent)?.getCharSequence(KEY_OWN)?.toString())
            ?.trim()?.takeIf { it.isNotEmpty() } ?: return
        val app = context.applicationContext
        // Before Android 12 a button cannot ask for the unlock itself.
        if (Build.VERSION.SDK_INT < Build.VERSION_CODES.S && app.getSystemService(KeyguardManager::class.java)?.isDeviceLocked == true) return
        val tag = intent.getStringExtra(EXTRA_TAG)
        val to = intent.getStringExtra(EXTRA_TO).orEmpty()
        if (text.length > AnswerWorker.MAX_TEXT) {
            PhoneEvents.notSent(app, app.getString(R.string.answer_look, to), app.getString(R.string.answer_too_long) + "\n" + text, tag)
            return
        }
        (app.getSystemService(Context.NOTIFICATION_SERVICE) as NotificationManager).cancel(tag, 1)
        Shade.drop(app, "loop:$loopId")
        intent.getStringExtra(EXTRA_SAY)?.let { SayAnswers.opened(app, it) }
        AnswerWorker.start(app, loopId, text, own = shown == null, madeAt = intent.data?.getQueryParameter("made").orEmpty(), to = to, tag = tag)
    }

    companion object {
        private const val KEY_OWN = "own_words"
        private const val EXTRA_TEXT = "text"
        private const val EXTRA_TO = "to"
        private const val EXTRA_TAG = "tag"
        private const val EXTRA_SAY = "say"

        /** The buttons of [a] on the notification [tag]; [say]: the id of what Dana said, counted as opened. */
        fun addTo(builder: NotificationCompat.Builder, context: Context, a: ReadyAnswer, tag: String?, say: String?) {
            a.options.forEachIndexed { i, o ->
                builder.addAction(action(ReadyAnswer.button(o, context.getString(R.string.answer_send)), intent(context, a, "$i", tag, say, o.text)).build())
            }
            builder.addAction(
                action(context.getString(R.string.answer_write), intent(context, a, "own", tag, say, null))
                    .addRemoteInput(RemoteInput.Builder(KEY_OWN).setLabel(context.getString(R.string.answer_hint, a.to)).build())
                    .setAllowGeneratedReplies(false).build()
            )
        }

        private fun action(label: String, pi: PendingIntent) = NotificationCompat.Action.Builder(0, label, pi)
            .setSemanticAction(NotificationCompat.Action.SEMANTIC_ACTION_REPLY).setShowsUserInterface(false).setAuthenticationRequired(true)

        /** Its data names the question, the answer and the button, so an older notification's button never carries newer words. */
        private fun intent(context: Context, a: ReadyAnswer, button: String, tag: String?, say: String?, text: String?): PendingIntent {
            val uri = Uri.Builder().scheme("dana-answer").authority(button).appendQueryParameter("loop", a.loopId).appendQueryParameter("made", a.madeAt).build()
            val i = Intent(context, AnswerReceiver::class.java).setData(uri)
                .putExtra(EXTRA_TO, a.to).putExtra(EXTRA_TAG, tag).putExtra(EXTRA_SAY, say)
            if (text != null) i.putExtra(EXTRA_TEXT, text)
            // The system writes the user's own words into the intent: only that one may be changed.
            return PendingIntent.getBroadcast(context, 0, i, PendingIntent.FLAG_UPDATE_CURRENT or if (text == null) PendingIntent.FLAG_MUTABLE else PendingIntent.FLAG_IMMUTABLE)
        }
    }
}
