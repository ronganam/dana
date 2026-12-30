package io.github.ronganam.dana.wear.live

import android.content.ComponentName
import android.content.Context
import android.net.Uri
import android.util.Log
import androidx.wear.tiles.TileService
import androidx.wear.watchface.complications.datasource.ComplicationDataSourceUpdateRequester
import com.google.android.gms.wearable.MessageClient
import com.google.android.gms.wearable.Wearable
import io.github.ronganam.dana.protocol.DanaSnapshot
import io.github.ronganam.dana.protocol.WatchAnswer
import io.github.ronganam.dana.protocol.WatchApproval
import io.github.ronganam.dana.protocol.WatchAnswerReply
import io.github.ronganam.dana.protocol.WatchMoment
import io.github.ronganam.dana.protocol.WearPaths
import io.github.ronganam.dana.wear.R
import io.github.ronganam.dana.wear.cards.SnapshotStore
import io.github.ronganam.dana.wear.complications.WaitingComplicationService
import io.github.ronganam.dana.wear.data.PhoneNode
import io.github.ronganam.dana.wear.moment.WatchMoments
import io.github.ronganam.dana.wear.tiles.WaitingTileService
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.launch
import kotlinx.coroutines.suspendCancellableCoroutine
import java.util.UUID
import kotlin.coroutines.resume

/**
 * The watch's Live and Needs you for this process: the last snapshot's
 * live part ([snapshot]), the owner's answers on their way or done
 * ([answers]), and the round trip to the phone: [WearPaths.WAITING_ACTION]
 * out, its answer back on the response path, [WearPaths.GET_WAITING] when a
 * screen opens. Every snapshot also redraws the Ongoing Activity, the
 * Waiting tile and the complication. State changes happen on the main thread.
 */
object WatchWaiting {
    private const val TAG = "WatchWaiting"
    /** An answer the phone took but never answered counts as failed after this long. */
    private const val ANSWER_TIMEOUT_MS = 20_000L
    private val PATH_ANSWER = WearPaths.response(WearPaths.WAITING_ACTION)

    private val scope = CoroutineScope(SupervisorJob() + Dispatchers.Main.immediate)
    private val _snapshot = MutableStateFlow<DanaSnapshot?>(null)
    val snapshot: StateFlow<DanaSnapshot?> = _snapshot.asStateFlow()
    private val _answers = MutableStateFlow<Map<String, AnswerState>>(emptyMap())
    /** By [WaitingEntry.key]. */
    val answers: StateFlow<Map<String, AnswerState>> = _answers.asStateFlow()

    /** The entry key of each answer on its way, by the request's ref. */
    private val inFlight = HashMap<String, String>()
    @Volatile private var app: Context? = null

    private val listener = MessageClient.OnMessageReceivedListener { event ->
        if (event.path != PATH_ANSWER) return@OnMessageReceivedListener
        WatchAnswerReply.decode(String(event.data))?.let { scope.launch { onReply(it) } }
    }

    fun init(context: Context) {
        if (app != null) return
        synchronized(this) {
            if (app != null) return
            val c = context.applicationContext
            app = c
            _snapshot.value = SnapshotStore.load(c)
            LiveOngoing.update(c, WaitingModel.soonest(_snapshot.value, System.currentTimeMillis(), _answers.value))
            runCatching {
                Wearable.getMessageClient(c).addListener(listener, Uri.parse("wear://*$PATH_ANSWER"), MessageClient.FILTER_LITERAL)
            }.onFailure { Log.w(TAG, "Couldn't listen for answers", it) }
        }
    }

    /** How many things wait now (the complication, the tile). */
    fun count(context: Context): Int {
        init(context)
        return WaitingModel.count(_snapshot.value, System.currentTimeMillis(), _answers.value)
    }

    /** A new snapshot from the phone: the screens, the Ongoing Activity, the tile and the complication follow it. */
    fun onSnapshot(context: Context, snapshot: DanaSnapshot) {
        init(context)
        scope.launch {
            _snapshot.value = snapshot
            ApprovalAlert.onSnapshot(context, snapshot)
            _answers.value = WaitingModel.prune(_answers.value, snapshot, System.currentTimeMillis())
            refreshSurfaces(context.applicationContext)
        }
    }

    /** [approval] was asked just now: on the list before the phone's next snapshot has it. */
    fun onAsked(context: Context, approval: WatchApproval) {
        init(context)
        val s = _snapshot.value ?: DanaSnapshot()
        _answers.value = _answers.value - WaitingEntry.Approval(approval).key  // an answer to an earlier call of the same conversation
        _snapshot.value = s.copy(approvals = listOf(approval) + s.approvals.filter { it.id != approval.id })
        refreshSurfaces(context.applicationContext)
    }

    /** The approval of [callId], as the phone last listed it. */
    fun approval(context: Context, callId: String): WatchApproval? {
        init(context)
        return _snapshot.value?.approvals.orEmpty().firstOrNull { callId.isNotBlank() && it.callId == callId }
    }

    /** A screen opened: ask the phone for what is live and waiting right now (it answers with a snapshot). */
    fun requestFresh(context: Context, onFailed: () -> Unit = {}) {
        init(context)
        scope.launch { if (!send(context.applicationContext, WearPaths.GET_WAITING, ByteArray(0))) onFailed() }
    }

    /** The owner tapped [button] on [entry]: send it, show it as sending, then done (hidden) or the reason. */
    fun answer(context: Context, entry: WaitingEntry, button: AnswerButton) {
        submit(context, entry.key, button.answer)
    }

    /** The owner tapped Stop on a running live activity [id]. */
    fun stop(context: Context, id: String) {
        submit(context, WaitingModel.stopKey(id), WatchAnswer(WatchAnswer.LIVE, id, "stop"))
    }

    /** The owner pressed a button of the card [m]: the option [step], or its no. */
    fun answerMoment(context: Context, m: WatchMoment, action: String, step: Int) {
        submit(context, WaitingModel.momentKey(m), WatchAnswer(WatchAnswer.MOMENT, m.id, action, "${m.at}", step = step))
    }

    private fun submit(context: Context, key: String, answer: WatchAnswer) {
        init(context)
        val c = context.applicationContext
        if (_answers.value[key] == AnswerState.Sending) return
        val ref = UUID.randomUUID().toString()
        inFlight[ref] = key
        setAnswer(key, AnswerState.Sending)
        scope.launch {
            if (!send(c, WearPaths.WAITING_ACTION, answer.copy(ref = ref).encode().toByteArray())) {
                inFlight.remove(ref)
                setAnswer(key, AnswerState.Failed(c.getString(R.string.phone_not_reachable)))
                return@launch
            }
            delay(ANSWER_TIMEOUT_MS)
            if (inFlight.remove(ref) != null) setAnswer(key, AnswerState.Failed(c.getString(R.string.waiting_no_answer)))
        }
    }

    private fun onReply(reply: WatchAnswerReply) {
        val key = inFlight.remove(reply.ref) ?: return
        setAnswer(key, if (reply.ok) AnswerState.Done(System.currentTimeMillis()) else AnswerState.Failed(reply.error.orEmpty()))
        app?.let(::refreshSurfaces)
    }

    private fun setAnswer(key: String, state: AnswerState) {
        _answers.value = _answers.value + (key to state)
        app?.let { ApprovalAlert.onAnswer(it, key, state); WatchMoments.onAnswer(it, key, state) }
    }

    private suspend fun send(context: Context, path: String, bytes: ByteArray): Boolean {
        val node = PhoneNode.await(context) ?: return false
        return suspendCancellableCoroutine { cont ->
            Wearable.getMessageClient(context).sendMessage(node, path, bytes).addOnCompleteListener { task ->
                if (!task.isSuccessful) {
                    Log.w(TAG, "Couldn't send $path", task.exception)
                    PhoneNode.invalidate()
                }
                if (cont.isActive) cont.resume(task.isSuccessful)
            }
        }
    }

    private fun refreshSurfaces(context: Context) {
        LiveOngoing.update(context, WaitingModel.soonest(_snapshot.value, System.currentTimeMillis(), _answers.value))
        runCatching { TileService.getUpdater(context).requestUpdate(WaitingTileService::class.java) }
            .onFailure { Log.d(TAG, "Tile update request failed: ${it.message}") }
        runCatching {
            ComplicationDataSourceUpdateRequester.create(context, ComponentName(context, WaitingComplicationService::class.java)).requestUpdateAll()
        }.onFailure { Log.d(TAG, "Complication update request failed: ${it.message}") }
    }
}
