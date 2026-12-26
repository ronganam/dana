package io.github.ronganam.dana.ui.viewmodels

import android.util.Log
import androidx.compose.runtime.mutableStateMapOf
import io.github.ronganam.dana.data.models.ActResult
import io.github.ronganam.dana.data.models.DraftAnswer
import io.github.ronganam.dana.data.models.NowBlock
import io.github.ronganam.dana.data.network.ApiException
import io.github.ronganam.dana.ui.screens.now.DraftBusy
import io.github.ronganam.dana.ui.screens.now.DraftEdit
import io.github.ronganam.dana.ui.screens.now.DraftModel
import io.github.ronganam.dana.ui.screens.now.DraftNote
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.launch
import java.io.IOException
import java.net.ConnectException
import java.net.UnknownHostException

/**
 * The answers Dana prepared (on the Open loops card and page): what the user
 * typed and chose in each, and sending them. Nothing goes out but the text in
 * the field when Send is tapped, once; the server alone knows to whom, and
 * refuses when the conversation moved on ([DraftAnswer]). The edits live here,
 * not in the screen, so polling, a rotation or a fold never lose a word.
 */
class DraftsController(
    private val ctx: ControllerContext,
    /** It was sent ([ActResult]) or answered elsewhere (null): the card goes until the server says what is left. */
    private val onDone: (cardId: String, result: ActResult?) -> Unit,
    /** The card's own words changed on the server. */
    private val onMoved: () -> Unit
) {
    /** By the answer's key (its loop, or its notification). Snapshot state, so a text field sees its own typing at once. */
    private val edits = mutableStateMapOf<String, DraftEdit>()

    fun edit(key: String): DraftEdit? = edits[key]

    /** The account changed: forget the previous user's words. */
    fun forget() = edits.clear()

    fun type(served: NowBlock.Draft, text: String) {
        val e = edits[served.key]
        if (e?.busy == null) edits[served.key] = DraftModel.typed(served, e, text)
    }

    fun choose(served: NowBlock.Draft, index: Int) {
        val e = edits[served.key]
        if (e?.busy == null) edits[served.key] = DraftModel.chose(served, e, index)
    }

    fun send(cardId: String, served: NowBlock.Draft) {
        val before = edits[served.key]
        if (!DraftModel.canSend(served, before)) return
        val text = DraftModel.text(served, before).trim()
        val madeAt = DraftModel.block(served, before).madeAt
        ask(cardId, served, DraftBusy.SENDING) { ctx.api.now.sendDraft(cardId, served.loopId, text, madeAt) }
    }

    /** "Write another". What the user had typed comes back with Undo. */
    fun another(cardId: String, served: NowBlock.Draft) {
        if (edits[served.key]?.busy == null) ask(cardId, served, DraftBusy.WRITING) {
            if (served.loopId.isBlank()) ctx.api.notifications.replyDraft(served.notificationId, another = true) else ctx.api.now.redraft(cardId, served.loopId)
        }
    }

    private fun ask(cardId: String, served: NowBlock.Draft, busy: DraftBusy, call: suspend () -> DraftAnswer) {
        val loop = served.key
        val before = edits[loop]
        edits[loop] = DraftModel.started(served, before, busy)
        ctx.scope.launch {
            try {
                when (val a = call()) {
                    is DraftAnswer.Sent -> {
                        edits.remove(loop)
                        onDone(cardId, a.result)
                    }
                    is DraftAnswer.Answered -> {
                        edits.remove(loop)
                        ctx.messages.post(a.sentence)
                        onDone(cardId, null)
                    }
                    is DraftAnswer.Written -> {
                        edits[loop] = DraftModel.replaced(served, before, a.block)
                        if (before != null && before.texts.isNotEmpty())
                            ctx.messages.postUndoable("Dana wrote another answer", onUndo = { edits[loop] = before.copy(note = null) })
                    }
                    is DraftAnswer.MovedOn -> {
                        val note = DraftNote(a.sentence, failed = false)
                        edits[loop] = a.block?.let { DraftModel.replaced(served, before, it, note) } ?: DraftModel.stopped(edits[loop], note)
                        onMoved()
                    }
                }
            } catch (e: CancellationException) {
                throw e
            } catch (e: Exception) {
                Log.w("Drafts", "$busy failed: $e")
                val said = (e as? ApiException)?.takeIf { it.code != 401 && it.code != 403 }?.message
                val why = said ?: when {
                    e !is IOException -> ctx.texts.reason(e)
                    // The request may have arrived before the connection broke.
                    busy == DraftBusy.SENDING && e !is ConnectException && e !is UnknownHostException ->
                        "Dana did not answer. It may have been sent. Look in the chat first."
                    else -> "Can't reach Dana. Your text is still here."
                }
                edits[loop] = DraftModel.stopped(edits[loop], DraftNote(why, failed = true))
            }
        }
    }
}
