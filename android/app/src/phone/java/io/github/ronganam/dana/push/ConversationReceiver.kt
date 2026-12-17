package io.github.ronganam.dana.push

import android.app.KeyguardManager
import android.app.PendingIntent
import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.net.Uri
import android.os.Build
import android.util.Log
import androidx.core.app.RemoteInput
import io.github.ronganam.dana.R
import io.github.ronganam.dana.car.CarPresence
import io.github.ronganam.dana.data.connector.HeldCalls
import io.github.ronganam.dana.data.network.ApiException
import io.github.ronganam.dana.data.network.ServerConfig
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.launch
import kotlinx.coroutines.withTimeout
import java.io.IOException

/**
 * The "Dana" conversation's actions ([DanaConversation]; not exported): Reply (the RemoteInput's
 * text, from the phone, Android Auto or the watch) → `POST /api/followup/reply`, Approve / Deny →
 * `POST /api/followup/answer`, Mark as read and swiping away forget the conversation. The reply
 * shows at once as the user's line; Dana's answer comes as the next `dana_reply` push. A reply
 * made while Android Auto projects is `spoken` from the `car` (Auto answers by voice), else
 * `typed` from the `app`. Runs in the app's main process (never `:session`); network work
 * runs under [goAsync], at most [TIMEOUT_MS].
 */
class ConversationReceiver : BroadcastReceiver() {
    override fun onReceive(context: Context, intent: Intent) {
        val sessionId = intent.data?.getQueryParameter("s")?.takeIf { it.isNotBlank() }
            ?: intent.getStringExtra(EXTRA_SESSION)
            ?: return
        val app = context.applicationContext
        when (intent.action) {
            ACTION_READ, ACTION_DISMISS -> DanaConversation.clear(app, sessionId)
            ACTION_REPLY -> {
                val text = RemoteInput.getResultsFromIntent(intent)?.getCharSequence(ConversationModel.REPLY_KEY)?.toString()?.trim()
                if (text.isNullOrEmpty()) return
                later { reply(app, sessionId, text) }
            }
            ACTION_APPROVE -> {
                // On API < 31 setAuthenticationRequired(true) is a no-op; refuse while device is locked.
                if (Build.VERSION.SDK_INT < Build.VERSION_CODES.S) {
                    val km = app.getSystemService(KeyguardManager::class.java)
                    if (km?.isDeviceLocked == true) return
                }
                later { answer(app, sessionId, callIdOf(intent), approve = true) }
            }
            ACTION_DENY -> later { answer(app, sessionId, callIdOf(intent), approve = false) }
        }
    }

    private fun later(work: suspend () -> Unit) {
        val pending = goAsync()
        CoroutineScope(SupervisorJob() + Dispatchers.IO).launch {
            try {
                withTimeout(TIMEOUT_MS) { work() }
            } catch (e: Exception) {
                Log.w(TAG, "Conversation action failed", e)
            } finally {
                pending.finish()
            }
        }
    }

    private suspend fun reply(context: Context, sessionId: String, text: String) {
        val conv = ConversationStore.get(context, sessionId) ?: Conversation(sessionId)
        val inCar = CarPresence.projecting(context)
        DanaConversation.update(context, sessionId) { ConversationModel.onUserReply(it ?: conv, text, System.currentTimeMillis()) }
        send(context, sessionId) { ServerConfig.load(context).api().followup.reply(ConversationModel.replyBody(conv, text, inCar)) }
    }

    private fun callIdOf(intent: Intent): String = intent.data?.getQueryParameter("c").orEmpty()

    private suspend fun answer(context: Context, sessionId: String, callId: String, approve: Boolean) {
        val stored = ConversationStore.get(context, sessionId)
        val body = when (val plan = ConversationModel.answerPlan(stored, sessionId, callId, approve)) {
            is AnswerPlan.Send -> plan.body
            is AnswerPlan.Gone -> {
                // Answered or expired since (or a newer approval took its place): say so, approve nothing.
                DanaConversation.showLocal(context, sessionId,
                    context.getString(if (plan.held) R.string.conversation_held_gone else R.string.conversation_gone), alert = false,
                    keepAnswer = stored?.approvalOpen == true)
                return
            }
            AnswerPlan.NotShown -> {
                Log.w(TAG, "Approve refused: the notification didn't show the whole card")
                return
            }
        }
        val conv = stored ?: return
        val ok = send(context, sessionId) { ServerConfig.load(context).api().followup.answer(body) }
        if (ok) {
            // The user's line is the button they chose ("Send" / "Don't send"), else Approved / Denied.
            val label = ConversationModel.buttonWords(conv, approve, context.getString(if (approve) R.string.conversation_approved else R.string.conversation_denied))
            DanaConversation.update(context, sessionId) { it?.let { c -> ConversationModel.onAnswered(c, label, System.currentTimeMillis()) } }
        }
    }

    /** Run [call]; a refusal or no connection becomes Dana's line in the conversation (silent). */
    private suspend fun send(context: Context, sessionId: String, call: suspend () -> Unit): Boolean {
        val problem = try {
            call()
            return true
        } catch (e: ApiException) {
            when (e.message) {
                "session_busy" -> context.getString(R.string.conversation_busy)
                "gone" -> context.getString(if (HeldCalls.isSession(sessionId)) R.string.conversation_held_gone else R.string.conversation_gone)
                // A connected app's request: the server approves it only on its card (an older notification's Approve).
                "card_only" -> context.getString(R.string.conversation_card_only)
                else -> context.getString(R.string.conversation_failed, e.message.orEmpty())
            }
        } catch (e: IOException) {
            context.getString(R.string.conversation_failed, context.getString(R.string.conversation_offline))
        }
        Log.w(TAG, "Conversation action refused: $problem")
        DanaConversation.showLocal(context, sessionId, problem, alert = false)
        return false
    }

    companion object {
        private const val TAG = "ConversationReceiver"
        private const val TIMEOUT_MS = 9_000L
        const val ACTION_REPLY = "io.github.ronganam.dana.conversation.REPLY"
        const val ACTION_READ = "io.github.ronganam.dana.conversation.READ"
        const val ACTION_APPROVE = "io.github.ronganam.dana.conversation.APPROVE"
        const val ACTION_DENY = "io.github.ronganam.dana.conversation.DENY"
        const val ACTION_DISMISS = "io.github.ronganam.dana.conversation.DISMISS"
        private const val EXTRA_SESSION = "session_id"

        /**
         * The broadcast for [action] on session [sessionId]'s conversation; [mutable] only for the
         * RemoteInput's; [callId] the approval an Approve / Deny answers.
         */
        fun intent(context: Context, action: String, sessionId: String, mutable: Boolean, callId: String = ""): PendingIntent {
            val uri = Uri.Builder()
                .scheme("dana-conv")
                .authority(action.substringAfterLast('.'))
                .appendQueryParameter("s", sessionId)
                .apply { if (callId.isNotEmpty()) appendQueryParameter("c", callId) }
                .build()
            val intent = Intent(context, ConversationReceiver::class.java)
                .setAction(action)
                .setData(uri)
                .putExtra(EXTRA_SESSION, sessionId)
            val flags = PendingIntent.FLAG_UPDATE_CURRENT or (if (mutable) PendingIntent.FLAG_MUTABLE else PendingIntent.FLAG_IMMUTABLE)
            return PendingIntent.getBroadcast(context, 0, intent, flags)
        }
    }
}
