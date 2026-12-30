package io.github.ronganam.dana.data.wear

import android.content.Context
import android.util.Log
import androidx.core.content.edit
import io.github.ronganam.dana.DanaWidgets
import io.github.ronganam.dana.R
import io.github.ronganam.dana.data.connector.HeldCall
import io.github.ronganam.dana.data.connector.HeldCalls
import io.github.ronganam.dana.data.models.LiveActivity
import io.github.ronganam.dana.data.models.NowBlock
import io.github.ronganam.dana.data.models.NowItem
import io.github.ronganam.dana.data.models.NowPayload
import io.github.ronganam.dana.data.network.ApiException
import io.github.ronganam.dana.data.network.IdeasApi
import io.github.ronganam.dana.data.network.NowApi
import io.github.ronganam.dana.data.network.ServerConfig
import io.github.ronganam.dana.data.network.text
import io.github.ronganam.dana.protocol.DanaSnapshot
import io.github.ronganam.dana.protocol.WatchAnswer
import io.github.ronganam.dana.protocol.WatchAnswerReply
import io.github.ronganam.dana.protocol.WatchApproval
import io.github.ronganam.dana.protocol.WearApprovalPrompt
import io.github.ronganam.dana.protocol.WatchIdea
import io.github.ronganam.dana.protocol.WatchLive
import io.github.ronganam.dana.protocol.WatchLiveAction
import io.github.ronganam.dana.protocol.WatchLivePart
import io.github.ronganam.dana.protocol.WatchNeed
import io.github.ronganam.dana.protocol.WatchNeedAct
import io.github.ronganam.dana.protocol.WatchPoint
import io.github.ronganam.dana.protocol.WatchReply
import io.github.ronganam.dana.protocol.WatchTalk
import io.github.ronganam.dana.data.sync.LiveRefresh
import io.github.ronganam.dana.push.ReadyAnswer
import io.github.ronganam.dana.push.ShadeState
import io.github.ronganam.dana.ui.screens.day.DayModel
import io.github.ronganam.dana.ui.screens.ideas.IdeaModel
import kotlinx.coroutines.CancellationException
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.contentOrNull
import kotlinx.serialization.json.put
import java.io.IOException
import java.time.LocalDate
import java.time.ZonedDateTime

/**
 * What is live and what waits for the owner, for the watch (docs/wear.md,
 * "Live and waiting"): the running live activities (from the `live` push and
 * every answer the phone redraws its Live Updates from: [onLive]), Now's
 * approvals, a connected app's held calls first, and the day's next points ([refresh]), kept as one [WatchLivePart] (pref `watch_live`) and
 * merged into every snapshot the watch gets ([withLive], `WearCards.sendSnapshot`).
 * A change of the part alone sends the snapshot again only when its rev
 * differs from the last one sent (battery). The watch's answers ([answer]) go
 * to the server with the phone's credentials.
 */
object WatchLiveBridge {
    private const val TAG = "WatchLiveBridge"
    private const val KEY_PART = "watch_live"
    private const val KEY_SENT = "watch_live_sent_rev"
    /** The phone flavor's widget snapshot (`widgets/WidgetData.kt`): the rest of what the watch shows. */
    private const val KEY_SNAPSHOT = "widget_snapshot"
    /** What an approval shows of its content at most; longer is cut and only Deny is offered. */
    const val MAX_DETAIL = 600

    // ---------- the pure part (unit-tested) ----------

    /** A running live activity as the watch shows it (its selected choice applied); null when it ended. */
    fun toWatch(a: LiveActivity): WatchLive? {
        if (a.ended || a.id.isBlank()) return null
        val look = a.look()
        val actions = a.actions.filter { it.kind == "server" || it.kind == "stop" }
            .map { WatchLiveAction(it.id, it.label, it.kind) }
        return WatchLive(
            id = a.id,
            title = look.title,
            subtitle = look.text,
            context = look.context,
            source = a.source,
            icon = look.icon,
            tone = look.tone,
            countdownTo = look.countdown?.toMs ?: 0L,
            countdownLabel = look.countdown?.label.orEmpty(),
            since = look.sinceMs ?: 0L,
            endsAt = a.endsAtMs ?: 0L,
            needsYou = needsYou(look.tone, actions),
            actions = actions,
        )
    }

    /**
     * Whether an activity asks the owner for an answer: a warning tone and an
     * action the add-on handles (a coding agent's permission prompt; a train
     * has only Earlier / Next / Stop).
     */
    fun needsYou(tone: String, actions: List<WatchLiveAction>): Boolean =
        (tone == "warn" || tone == "bad") && actions.any { it.kind == "server" }

    /** The live activities the watch gets, most pressing first. */
    fun liveFor(list: List<LiveActivity>, nowMs: Long): List<WatchLive> =
        WatchLive.rank(list.mapNotNull(::toWatch).filter { it.runningAt(nowMs) }, nowMs).take(WatchLivePart.MAX_LIVE)

    /**
     * A Now approval card the watch can answer; null for anything else (a pick is answered in the thread).
     * One a connected app asks for ([NowItem.asker]) comes [WatchApproval.cut] with its [WatchApproval.asker]:
     * the watch offers only its no and "Open on phone" (its yes is given on its card there).
     */
    fun approvalOf(item: NowItem): WatchApproval? {
        if (item.kind != "approval") return null
        val approve = (listOfNotNull(item.primary) + item.secondary).firstOrNull { it.action == "approve" } ?: return null
        val detail = item.blocks.mapNotNull { b ->
            when (b) {
                is NowBlock.Text -> b.text
                is NowBlock.Facts -> b.items.joinToString("\n")
                else -> null
            }
        }.filter { it.isNotBlank() }.joinToString("\n")
        // The server cuts a long content with "…" itself; either way it can't be read in full here.
        val long = detail.length > MAX_DETAIL || item.blocks.any { it is NowBlock.Text && it.text.endsWith("…") }
        val cut = long || item.asker.isNotBlank()
        return WatchApproval(
            id = item.id,
            sessionId = item.ref?.takeIf { it.type == "thread" }?.id.orEmpty(),
            callId = (approve.args["call_id"] as? JsonPrimitive)?.contentOrNull.orEmpty(),
            title = item.title,
            detail = if (long) detail.take(MAX_DETAIL - 1).trimEnd() + "…" else detail,
            why = item.why,
            cut = cut,
            yes = approve.label,
            no = (listOfNotNull(item.primary) + item.secondary).firstOrNull { it.action == "deny" }?.label.orEmpty(),
            asker = item.asker,
        )
    }

    /**
     * A connected app's held call as the watch's approval (server docs/connector.md, "Held
     * calls"): the same card words as on the phone; [WatchApproval.id] `held:<id>` tells the
     * phone to answer it on its own route, and its session `held-<id>` makes "Open on phone"
     * open Now (it has no conversation). Always [WatchApproval.cut] with its asker: the watch offers
     * only the no; its yes is given on its card on the phone ([answer] refuses one anyway).
     */
    fun approvalOf(call: HeldCall): WatchApproval {
        val v = call.view
        val detail = (listOfNotNull(v.body?.trim()?.takeIf { it.isNotEmpty() }) +
            v.details.map { (k, value) -> if (k.isBlank()) value.trim() else "${k.trim()}: ${value.trim()}" }).joinToString("\n")
        val long = detail.length > MAX_DETAIL || v.body?.trimEnd()?.endsWith("…") == true
        return WatchApproval(
            id = HELD_PREFIX + call.id,
            sessionId = HeldCalls.SESSION_PREFIX + call.id,
            callId = call.id,
            title = v.title,
            detail = if (long) detail.take(MAX_DETAIL - 1).trimEnd() + "…" else detail,
            cut = true,
            yes = v.yes,
            no = v.no,
            asker = call.card.asker.ifBlank { call.app }.ifBlank { "An app" },
        )
    }

    /** The approvals the watch was told of itself ([askedOnWatch]) and when: the phone's own notification of one stays on the phone. */
    private val toldOnWatch = java.util.concurrent.ConcurrentHashMap<String, Long>()
    /** A list this soon after the question may have been made before it. */
    private const val TOLD_GRACE_MS = 5_000L

    /** A request made on the watch in [conversation] waits for [prompt]: as the watch's approval, the same one Now lists. */
    fun askedOnWatch(conversation: String, prompt: WearApprovalPrompt, nowMs: Long = System.currentTimeMillis()): WatchApproval {
        val id = APPROVAL_PREFIX + conversation
        toldOnWatch[id] = nowMs
        return WatchApproval(
            id = id, sessionId = conversation, callId = prompt.toolCallId, title = prompt.title.ifBlank { prompt.toolName.orEmpty() },
            detail = prompt.body, cut = prompt.cut, yes = prompt.yes, no = prompt.no, asker = prompt.asker,
        )
    }

    /** The watch [took] the card of the need [key], or didn't. */
    fun told(key: String, took: Boolean) {
        if (took) toldOnWatch[key] = System.currentTimeMillis() else toldOnWatch.remove(key)
    }

    /** The watch shows [key] by itself: a bridged copy would buzz it twice. */
    fun toldOnWatch(key: String): Boolean = toldOnWatch.containsKey(key)

    /** What waits on the watch from one Now answer: the held calls (someone waits on them) first, then Now's approvals. */
    fun approvalsOf(p: NowPayload, nowMs: Long): List<WatchApproval> =
        (HeldCalls.waiting(p.held, nowMs).map(::approvalOf) + p.items.mapNotNull(::approvalOf)).take(WatchLivePart.MAX_APPROVALS)

    /**
     * The day's points for the watch: what is happening, the reminders that ask (approvals come on their own),
     * what is ahead; one whose time passed goes by itself on the watch ([WatchPoint.until]).
     */
    fun dayOf(p: NowPayload, now: ZonedDateTime): List<WatchPoint> {
        val line = DayModel.line(p, now.toLocalTime())
        val day = line.day?.let { runCatching { LocalDate.parse(it) }.getOrNull() } ?: now.toLocalDate()
        val dayEnd = day.plusDays(1).atTime(DAY_TURNS, 0).atZone(now.zone).toInstant().toEpochMilli()
        fun ms(hhmm: String?): Long? = DayModel.minutesOf(hhmm)?.let { min ->
            // Before the day turns, a small hour belongs to the night after it.
            val date = if (min < DAY_TURNS * 60) day.plusDays(1) else day
            date.atTime(min / 60, min % 60).atZone(now.zone).toInstant().toEpochMilli()
        }
        val happening = line.happening.map { WatchPoint(it.title, it.until?.let { u -> "until $u" }.orEmpty(), it.kind, until = ms(it.until) ?: dayEnd) }
        val asks = DayModel.cards(line, emptyList(), p.items, emptyList()).cards.filter { it.ref?.type == "task" }
            .map { WatchPoint(it.title, "", "reminder", asks = true, until = dayEnd) }
        val ahead = line.ahead.flatMap { point ->
            // "about 18:30" is a guess: only a set time makes it pass.
            val at = ms(point.time).takeIf { !point.about }
            point.items.map { WatchPoint(it.title, DayModel.timeWords(point), it.kind, until = at?.let { t -> t + PASSED_MS } ?: dayEnd) }
        }
        return (happening + asks + ahead).take(WatchLivePart.MAX_DAY)
    }

    /** What needs the owner, from the day; null from a server without the list. */
    fun needsOf(p: NowPayload): List<WatchNeed>? = p.line?.needs?.map { n ->
        val draft = p.items.firstOrNull { it.id == n.card }?.blocks?.filterIsInstance<NowBlock.Draft>()?.firstOrNull()?.takeIf { it.missing.isEmpty() && "loop:${it.loopId}" == n.key }
        need(n.key, n.title, n.text, n.acts.map { WatchNeedAct(it.id, it.action, it.label) },
            draft?.options.orEmpty().map { WatchReply(it.label, it.text) }, draft?.madeAt.orEmpty())
    }?.take(WatchLivePart.MAX_NEEDS)

    /** What Dana suggests, from the day: the first step in all its words, or cut (then it is done on the phone). */
    fun ideasOf(p: NowPayload): List<WatchIdea> = p.line?.ideas?.items.orEmpty().take(WatchLivePart.MAX_IDEAS).map { i ->
        val step = i.steps.firstOrNull()
        val words = step?.calls.orEmpty().joinToString("\n\n") { c ->
            (listOf(c.title, step?.text?.takeIf { step.calls.size == 1 } ?: c.body) + c.facts.map { (k, v) -> "$k: ${IdeaModel.fact(v)}" }).filter { it.isNotBlank() }.joinToString("\n")
        }
        val cut = words.length > WatchLivePart.MAX_IDEA_WORDS || words.trimEnd().endsWith("…")
        WatchIdea(
            i.id, i.title, i.why, if (words.length > WatchLivePart.MAX_IDEA_WORDS) words.take(WatchLivePart.MAX_IDEA_WORDS - 1).trimEnd() + "…" else words,
            step?.button.orEmpty().takeIf { words.isNotBlank() }.orEmpty(), 0, cut
        )
    }

    /** The same, from the `shade` event. */
    fun needsOf(state: ShadeState): List<WatchNeed> = state.needs.filter { it.key.isNotEmpty() && it.title.isNotBlank() }.map { n ->
        need(n.key, n.title, n.text, n.acts.filter { it.label.isNotBlank() }.map { WatchNeedAct(it.id, it.action, it.label) },
            n.answer?.let { a -> ReadyAnswer.optionsOf(JsonObject(mapOf("answer" to a))).map { WatchReply(it.label, it.text) } }.orEmpty(), n.answer?.text("made_at").orEmpty())
    }.take(WatchLivePart.MAX_NEEDS)

    /** The things on the list a chat can be about (their server's `@addon.context` has the same name as their key). */
    private val TALKS = setOf("loop", "task", "left_on")

    private fun need(key: String, title: String, text: String, acts: List<WatchNeedAct>, replies: List<WatchReply>, madeAt: String): WatchNeed {
        // Only words that can be read whole there are sent from there.
        val whole = replies.filter { it.text.isNotBlank() }.takeIf { all -> madeAt.isNotBlank() && all.all { it.text.length <= WatchLivePart.MAX_IDEA_WORDS } }.orEmpty()
        return WatchNeed(
            key, title, if (text.length > WatchLivePart.MAX_NEED_TEXT) text.take(WatchLivePart.MAX_NEED_TEXT - 1).trimEnd() + "…" else text, acts,
            whole, if (whole.isEmpty()) "" else madeAt,
            WatchTalk(key.substringBefore(':'), key.substringAfter(':'), title).takeIf { it.kind in TALKS && it.id.isNotBlank() && ':' in key },
        )
    }

    /** [part] with the list the server just sent: an approval no longer on it is gone. */
    fun withNeeds(part: WatchLivePart, needs: List<WatchNeed>, nowMs: Long = System.currentTimeMillis()): WatchLivePart {
        val keys = needs.mapTo(HashSet()) { it.key }
        toldOnWatch.entries.removeIf { it.key !in keys && nowMs - it.value >= TOLD_GRACE_MS }
        return part.copy(needs = needs, approvals = part.approvals.filter { it.id in keys })
    }

    /** An approval on the list whose words the watch doesn't have yet. */
    fun lacksApproval(part: WatchLivePart): Boolean = part.needs.orEmpty().count { it.key.startsWith(APPROVAL_PREFIX) || it.key.startsWith(HELD_PREFIX) }
        .coerceAtMost(WatchLivePart.MAX_APPROVALS) > part.approvals.size

    private const val APPROVAL_PREFIX = "approval:"

    /** The hour the day turns (server docs/day.md). */
    private const val DAY_TURNS = 4
    /** A timed point stays this long after its time, until the phone says where it went. */
    private const val PASSED_MS = 15 * 60_000L

    /** The sentence the watch shows when the server refused an answer. */
    fun refusal(e: Exception): String = when {
        e is Said -> e.words
        e is HeldGone -> if (e.status == "expired") "It expired before you answered." else "It was already answered."
        e is CardOnly || (e is ApiException && e.code == 403) -> "Not approved. Open it on your phone to read it all and approve it."
        e is IOException -> "Dana isn't reachable."
        e is ApiException && e.code == 409 -> "Already answered, or Dana is still working."
        e is ApiException && (e.code == 404 || e.code == 400) -> "That isn't waiting any more."
        else -> "That didn't work."
    }

    /** An approve of a connected app's request from the watch: refused, it is approved on its card on the phone. */
    class CardOnly : Exception("Approved only on its card")

    /** A held call answered elsewhere first, or expired ([status] how it ended; "" unknown). */
    class HeldGone(val status: String) : Exception("Held call already $status")

    /** Not done, with the sentence that says why. */
    class Said(val words: String) : Exception("Not done")

    private const val HELD_PREFIX = "held:"

    // ---------- the phone ----------

    private fun prefs(context: Context) = ServerConfig.prefs(context)

    private fun part(context: Context): WatchLivePart = WatchLivePart.decode(prefs(context).getString(KEY_PART, null))

    /** [snapshot] with the current live part, for the watch. */
    fun withLive(context: Context, snapshot: DanaSnapshot): DanaSnapshot = snapshot.withLive(part(context))

    /** The snapshot carrying [rev] went to the watch. */
    fun sent(context: Context, rev: String) = prefs(context).edit { putString(KEY_SENT, rev) }

    /** The phone's live list changed (a push, an answer): the watch follows when what it shows changed. */
    fun onLive(context: Context, list: List<LiveActivity>) {
        if (io.github.ronganam.dana.BuildConfig.KIOSK || io.github.ronganam.dana.BuildConfig.TV) return
        val now = System.currentTimeMillis()
        update(context, part(context).copy(live = liveFor(list, now)), force = false)
    }

    /** The server's list of what needs the owner changed: the watch and the home screen's widget follow. */
    fun onNeeds(context: Context, state: ShadeState) {
        if (io.github.ronganam.dana.BuildConfig.KIOSK || io.github.ronganam.dana.BuildConfig.TV) return
        val old = part(context)
        val next = withNeeds(old, needsOf(state))
        if (next == old) return
        update(context, next, force = false)
        // Its words come with the day.
        if (lacksApproval(next)) DanaWidgets.refresh(context) else DanaWidgets.needsChanged(context)
    }

    /** How long ago the day the watch shows was read from the server, in ms. */
    fun snapshotAge(context: Context): Long =
        System.currentTimeMillis() - (DanaSnapshot.decode(prefs(context).getString(KEY_SNAPSHOT, null))?.agenda?.readAt ?: 0L)

    /** What needs the owner, as last heard; null when never. */
    fun needs(context: Context): List<WatchNeed>? = part(context).needs

    /** [key] was just answered here: gone before the server says so. */
    fun dropNeed(context: Context, key: String) {
        val p = part(context)
        p.needs?.let { n -> update(context, p.copy(needs = n.filter { it.key != key }), force = false) }
    }

    /** Another pairing: nothing of the old one stays. */
    fun forget(context: Context) = prefs(context).edit(commit = true) { remove(KEY_PART) }

    /**
     * Read the live activities and the day (its approvals, its points) from the server. [send]:
     * then send the snapshot (always when [force], as when the watch asks;
     * else only when the part changed); without it the caller sends the
     * snapshot itself (the widget refresh, with the day it already [read]).
     */
    suspend fun refresh(context: Context, send: Boolean = true, force: Boolean = false, read: NowPayload? = null) {
        if (io.github.ronganam.dana.BuildConfig.KIOSK || io.github.ronganam.dana.BuildConfig.TV) return
        val api = ServerConfig.load(context).api()
        val now = System.currentTimeMillis()
        val old = part(context)
        val live = runCatching { liveFor(api.live.list(), now) }
            .onFailure { if (it is CancellationException) throw it; Log.d(TAG, "Live not read: ${it.message}") }
            .getOrElse { old.live }
        val next = runCatching { read ?: NowApi.parse(api.now.nowText()) }
            .onFailure { if (it is CancellationException) throw it; Log.d(TAG, "Now not read: ${it.message}") }
            .fold({ WatchLivePart(live, approvalsOf(it, now), dayOf(it, ZonedDateTime.now()), needsOf(it), ideasOf(it)) }, { old.copy(live = live) })
        if (send) update(context, next, force) else prefs(context).edit { putString(KEY_PART, next.encode()) }
    }

    private fun update(context: Context, next: WatchLivePart, force: Boolean) {
        prefs(context).edit { putString(KEY_PART, next.encode()) }
        if (!force && next.rev == prefs(context).getString(KEY_SENT, null)) return
        val stored = DanaSnapshot.decode(prefs(context).getString(KEY_SNAPSHOT, null)) ?: DanaSnapshot()
        WearCards.sendSnapshot(context, stored)
    }

    /** The owner answered on the watch: act on the server, then send the watch what is waiting now. */
    suspend fun answer(context: Context, request: WatchAnswer): WatchAnswerReply {
        val api = ServerConfig.load(context).api()
        val reply = try {
            when (request.kind) {
                WatchAnswer.LIVE -> if (request.action == "stop") {
                    if (!api.live.stop(request.id)) throw IOException("Not stopped")
                    io.github.ronganam.dana.push.LiveActivities.replace(context, request.id, null)
                } else {
                    io.github.ronganam.dana.push.LiveActivities.replace(context, request.id, api.live.act(request.id, request.action))
                }
                WatchAnswer.APPROVAL -> {
                    require(request.action == "approve" || request.action == "deny") { "Unknown answer ${request.action}" }
                    if (request.id.startsWith(HELD_PREFIX)) {
                        // A connected app's request is approved only on its card on the phone, never from the watch
                        // (a watch from before this rule may still send it): nothing is sent.
                        if (request.action == "approve") throw CardOnly()
                        val id = request.callId.ifBlank { request.id.removePrefix(HELD_PREFIX) }
                        // Deny only: approving takes the card's proof it was read, which only the card on the phone makes.
                        val outcome = api.held.deny(HeldCalls.answerPath(id))
                        // Answered elsewhere first, or it expired: say so (the next snapshot takes it away).
                        if (outcome.already) throw HeldGone(outcome.status)
                    } else {
                        val args: JsonObject = buildJsonObject { put("call_id", request.callId); put("device", "watch") }
                        api.now.act(request.id, request.action, args)
                    }
                }
                WatchAnswer.NEED -> if (request.action == WatchAnswer.SEND) {
                    val need = part(context).needs?.firstOrNull { it.key == request.id && it.madeAt == request.callId }
                    val words = need?.replies?.getOrNull(request.step)?.text ?: throw Said(context.getString(R.string.moment_gone))
                    WearMoments.reply(context, api, request.id.substringAfter(':'), words, request.callId)?.let { throw Said(it) }
                    io.github.ronganam.dana.push.Shade.drop(context, request.id)
                } else api.now.act(request.id, request.action)
                WatchAnswer.MOMENT -> WearMoments.act(context, api, request)?.let { throw Said(it) }
                WatchAnswer.IDEA -> {
                    api.ideas.act(request.id, request.action, if (request.action == "do") IdeasApi.doArgs(request.step, null, "watch") else JsonObject(emptyMap()))
                    LiveRefresh.ping("ideas")
                }
                else -> throw IllegalArgumentException("Unknown kind ${request.kind}")
            }
            WatchAnswerReply(ok = true, ref = request.ref)
        } catch (e: CancellationException) {
            throw e
        } catch (e: Exception) {
            Log.w(TAG, "Watch answer ${request.kind} ${request.action} failed", e)
            WatchAnswerReply(ok = false, error = refusal(e), ref = request.ref)
        }
        runCatching { refresh(context, send = true, force = true) }.onFailure { if (it is CancellationException) throw it }
        return reply
    }
}
