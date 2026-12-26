package io.github.ronganam.dana.ui.viewmodels

import android.util.Log
import androidx.compose.runtime.mutableStateMapOf
import io.github.ronganam.dana.data.models.DraftAnswer
import io.github.ronganam.dana.ui.screens.now.SuggestedReply
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.launch

/**
 * The replies Dana writes to a notification while the user looks at it
 * (server docs/notifications.md, "Suggested replies"), by notification id:
 * the Day's card and the notification's page show the same one. Nothing here sends.
 */
class SuggestedReplies(private val ctx: ControllerContext, private val onAnswered: () -> Unit) {
    private val states = mutableStateMapOf<String, SuggestedReply>()

    fun of(id: String): SuggestedReply? = states[id]

    fun forget() = states.clear()

    /** Ask for one. As a screen opens ([byTap] false) once, and quietly when it fails; the user's tap tries again and says why not. */
    fun want(id: String, byTap: Boolean) {
        val now = states[id]
        if (now?.writing == true || now?.draft != null || (now != null && !byTap)) return
        states[id] = SuggestedReply(writing = true)
        ctx.scope.launch {
            states[id] = try {
                when (val a = ctx.api.notifications.replyDraft(id)) {
                    is DraftAnswer.Written -> SuggestedReply(draft = a.block)
                    is DraftAnswer.Answered -> SuggestedReply().also { ctx.messages.post(a.sentence); onAnswered() }
                    else -> SuggestedReply()
                }
            } catch (e: CancellationException) {
                throw e
            } catch (e: Exception) {
                Log.w("Drafts", "no suggested reply: $e")
                SuggestedReply(failed = if (byTap) ctx.texts.reason(e) else null)
            }
        }
    }
}
