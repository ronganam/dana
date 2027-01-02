package io.github.ronganam.dana.data.wear

import android.content.Context
import android.net.Uri
import android.util.Log
import androidx.core.content.edit
import com.google.android.gms.wearable.CapabilityClient
import com.google.android.gms.wearable.Wearable
import io.github.ronganam.dana.BuildConfig
import io.github.ronganam.dana.R
import io.github.ronganam.dana.data.network.ApiException
import io.github.ronganam.dana.data.network.ApiJson
import io.github.ronganam.dana.data.network.ApiService
import io.github.ronganam.dana.data.network.text
import io.github.ronganam.dana.data.sync.LiveRefresh
import io.github.ronganam.dana.protocol.WatchAnswer
import io.github.ronganam.dana.protocol.WatchMoment
import io.github.ronganam.dana.protocol.WatchMomentOption
import io.github.ronganam.dana.protocol.WatchTalk
import io.github.ronganam.dana.protocol.WearPaths
import io.github.ronganam.dana.push.ReadyAnswers
import io.github.ronganam.dana.push.Shade
import io.github.ronganam.dana.push.ShadeAct
import io.github.ronganam.dana.push.ShadeState
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.CompletableDeferred
import kotlinx.coroutines.withTimeoutOrNull
import kotlinx.serialization.Serializable
import kotlinx.serialization.builtins.MapSerializer
import kotlinx.serialization.builtins.serializer
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.booleanOrNull

/**
 * The cards of the server for the watch (`wrist` in a push event's data, one or several; server docs/wrist.md): sent to a watch in
 * reach, which then buzzes and shows it instead of a copy of the phone's notification; taken away when it was answered or
 * is over; and its buttons done, with the phone's credentials ([act]).
 */
object WearMoments {
    private const val TAG = "WearMoments"
    /** A watch that hasn't taken the card by then gets the bridged notification. */
    private const val TOLD_MS = 2_000L
    private const val PREFS = "wear_moments"
    private const val KEY = "cards"
    /** One nobody took away is forgotten after this. */
    private const val KEEP_MS = 3L * 24 * 3600 * 1000
    private const val SEND_DRAFT = "send_draft"
    /** What the card of a suggestion from a call, and of one of Dana's ideas, is called: this and its id. */
    private const val SUGGESTION = "sug:"
    const val IDEA = "idea:"
    private val lock = Any()

    /** A card on the watch: as the server sent it, when, and the thing on the user's list it is about ("" for none). */
    @Serializable
    data class Kept(val card: JsonObject, val at: Long, val need: String = "")

    private val keptSerializer = MapSerializer(String.serializer(), Kept.serializer())

    // ---------- the pure part (unit-tested) ----------

    /** The cards in an event, the one that matters most first. */
    fun cardsOf(event: JsonObject): List<JsonObject> = (event["wrist"] as? JsonArray ?: listOfNotNull(event["wrist"])).filterIsInstance<JsonObject>()
        .filter { !it.text("id").isNullOrBlank() && !it.text("title").isNullOrBlank() }

    /** The card of an event about one thing; null without one, or with several. */
    fun cardOf(event: JsonObject): JsonObject? = cardsOf(event).singleOrNull()

    /** What the watch gets of [card]. */
    fun toWatch(card: JsonObject, at: Long, buzz: Boolean): WatchMoment {
        val title = card.text("title").orEmpty()
        return WatchMoment(
            id = card.text("id").orEmpty(), kicker = card.text("kicker").orEmpty(), title = title, text = card.text("text").orEmpty(),
            options = options(card).map { WatchMomentOption(it.text("label").orEmpty(), it.text("text").orEmpty(), link(it).orEmpty()) },
            no = (card["no"] as? JsonObject)?.text("label").orEmpty(),
            talk = (card["talk"] as? JsonObject)?.let { WatchTalk(it.text("kind").orEmpty(), it.text("id").orEmpty(), title) }?.takeIf { it.kind.isNotBlank() },
            until = ShadeState.millis(card.text("until")), full = (card["full"] as? JsonPrimitive)?.booleanOrNull == true, buzz = buzz, at = at,
        )
    }

    /** [event] with cards that wait for the raised wrist. */
    fun calm(event: JsonObject): JsonObject =
        if (event["wrist"] == null) event else JsonObject(event + ("wrist" to JsonArray(cardsOf(event).map { JsonObject(it - "full") })))

    private fun options(card: JsonObject): List<JsonObject> = (card["options"] as? JsonArray).orEmpty().filterIsInstance<JsonObject>()

    /** What a button that only opens something opens on the phone (`MainActivity` reads it); null for one that does something. */
    private fun link(option: JsonObject): String? {
        val (name, value) = option.text("navigate")?.let { "to" to it } ?: option.text("open")?.let { "open" to it } ?: return null
        return "dana://go?$name=" + java.net.URLEncoder.encode(value, "UTF-8").replace("+", "%20")
    }

    /** A card's button that starts the way somewhere: the phone's own notification has it too. */
    data class Way(val label: String, val place: String)

    fun way(event: JsonObject): Way? = cardOf(event)?.let(::options).orEmpty().firstNotNullOfOrNull { o -> o.text("navigate")?.let { Way(o.text("label").orEmpty(), it) } }

    /** A card's own buttons, for the phone's notification of the same thing: those that need nothing more than a press. */
    fun acts(event: JsonObject): List<ShadeAct> = cardOf(event)?.let { options(it) + listOfNotNull(it["no"] as? JsonObject) }.orEmpty().mapNotNull { o ->
        val act = (o["act"] as? JsonObject)?.takeIf { it["args"] == null } ?: return@mapNotNull null
        ShadeAct(act.text("id").orEmpty(), act.text("action").orEmpty(), o.text("label").orEmpty())
    }

    /** The Now action behind the button [request] pressed on [card]; null when it has none. */
    fun actOf(card: JsonObject, request: WatchAnswer): JsonObject? {
        val button = if (request.action == WatchAnswer.NO) card["no"] as? JsonObject else options(card).getOrNull(request.step)
        return button?.get("act") as? JsonObject
    }

    /** The cards of [kept] whose thing is no longer on the user's list. */
    fun settled(kept: Map<String, Kept>, state: ShadeState): List<String> {
        if (state.partial) return emptyList()
        val listed = state.needs.mapTo(HashSet()) { it.key } + state.more
        return kept.filterValues { it.need.isNotBlank() && it.need !in listed && it.at < state.atMs }.keys.toList()
    }

    /** The suggestions' cards of [kept] whose suggestion no longer waits ([pending]: the ids of those that do). */
    fun answered(kept: Map<String, Kept>, pending: Set<String>): List<String> = kept.keys.filter { it.startsWith(SUGGESTION) && it.removePrefix(SUGGESTION) !in pending }

    /** Whether the card [id] was the last one about the thing on the user's list that it is about. */
    fun last(kept: Map<String, Kept>, id: String): Boolean = kept[id]?.need.orEmpty().let { need -> need.isNotBlank() && kept.none { it.key != id && it.value.need == need } }

    // ---------- the phone ----------

    private fun load(context: Context): Map<String, Kept> = context.getSharedPreferences(PREFS, Context.MODE_PRIVATE).getString(KEY, null)
        ?.let { runCatching { ApiJson.decodeFromString(keptSerializer, it) }.getOrNull() }.orEmpty()

    private fun change(context: Context, how: (Map<String, Kept>) -> Map<String, Kept>) = synchronized(lock) {
        context.getSharedPreferences(PREFS, Context.MODE_PRIVATE).edit(commit = true) { putString(KEY, ApiJson.encodeToString(keptSerializer, how(load(context)))) }
    }

    /**
     * Show the cards of [event] on the watch; [need]: the thing on the user's list they are about; [buzz] false when another
     * one of the same moment buzzes. Of several only the first is felt, and it comes last, so it is the one on top. True when
     * a watch took them whose app shows them: the phone's notification then stays here.
     */
    suspend fun offer(context: Context, event: JsonObject, need: String?, buzz: Boolean): Boolean {
        if (BuildConfig.KIOSK || BuildConfig.TV) return false
        val cards = cardsOf(event).ifEmpty { return false }
        val app = context.applicationContext
        val now = System.currentTimeMillis()
        // Kept first: a press can be as quick as the answer that the watch has it.
        change(app) { all -> all.filterValues { now - it.at in 0 until KEEP_MS } + cards.associate { it.text("id").orEmpty() to Kept(it, now, need.orEmpty()) } }
        val took = withTimeoutOrNull(TOLD_MS) {
            cards.asReversed().all { send(app, WearPaths.MOMENT, toWatch(it, now, buzz && it === cards.first()).encode()) }
        } ?: false
        if (!need.isNullOrBlank()) WatchLiveBridge.told(need, took)
        return took
    }

    /** Whether a watch that shows cards took it. */
    private suspend fun send(app: Context, path: String, words: String): Boolean {
        val answer = CompletableDeferred<Boolean>()
        Wearable.getCapabilityClient(app).getCapability(WatchMoment.CAPABILITY, CapabilityClient.FILTER_REACHABLE)
            .addOnFailureListener { answer.complete(false) }
            .addOnSuccessListener { able ->
                if (able.nodes.isEmpty()) answer.complete(false)
                var left = able.nodes.size
                able.nodes.forEach { node ->
                    Wearable.getMessageClient(app).sendMessage(node.id, path, words.toByteArray())
                        .addOnSuccessListener { answer.complete(true) }
                        .addOnFailureListener { e -> Log.w(TAG, "Couldn't send $path to ${node.displayName}", e); if (--left == 0) answer.complete(false) }
                }
            }
        return answer.await()
    }

    /** The card [id] was answered, or is over: the watch takes it away. */
    fun over(context: Context, id: String?) {
        if (BuildConfig.KIOSK || BuildConfig.TV || id == null) return
        val app = context.applicationContext
        if (id !in load(app)) return
        change(app) { it - id }
        val bytes = WatchMoment(id).encode().toByteArray()
        Wearable.getNodeClient(app).connectedNodes.addOnSuccessListener { nodes ->
            nodes.forEach { Wearable.getMessageClient(app).sendMessage(it.id, WearPaths.MOMENT_DONE, bytes) }
        }
    }

    /** The need [key] was handled here. */
    fun handled(context: Context, key: String) = load(context).filterValues { it.need == key }.keys.forEach { over(context, it) }

    /** The suggestions that still wait are [pending]: the cards of the others go. */
    fun suggestions(context: Context, pending: Set<String>) = answered(load(context), pending).forEach { over(context, it) }

    /** The user's list as the server has it now. */
    fun inStep(context: Context, state: ShadeState) = settled(load(context), state).forEach { over(context, it) }

    fun forget(context: Context) = load(context).keys.forEach { over(context, it) }

    /** A button was pressed on the watch: null when it was done, else why not, in a sentence. */
    suspend fun act(context: Context, api: ApiService, request: WatchAnswer): String? {
        val kept = load(context)[request.id]?.takeIf { "${it.at}" == request.callId } ?: return context.getString(R.string.moment_gone)
        val act = actOf(kept.card, request) ?: return context.getString(R.string.moment_gone)
        val item = act.text("id").orEmpty()
        val action = act.text("action").orEmpty()
        val args = act["args"] as? JsonObject ?: JsonObject(emptyMap())
        val refused = if (action == SEND_DRAFT) reply(context, api, args.text("loop_id").orEmpty(), args.text("text").orEmpty(), args.text("made_at").orEmpty())
            else try {
                api.now.act(item, action, args)
                null
            } catch (e: CancellationException) {
                throw e
            } catch (e: ApiException) {
                // The server's own sentence says what became of it.
                e.message?.takeIf { it.isNotBlank() } ?: WatchLiveBridge.refusal(e)
            } catch (e: Exception) {
                Log.w(TAG, "$action: ${e.javaClass.simpleName}")
                // It may have been done: nobody knows.
                if (e is java.net.ConnectException || e is java.net.UnknownHostException) context.getString(R.string.idea_unreachable)
                else context.getString(R.string.idea_no_word)
            }
        LiveRefresh.ping("shade")
        if (refused != null) return refused
        Shade.manager(context).cancel(request.id, 1)
        // Of several about one thing (a call's suggestions), the others still wait.
        if (last(load(context), request.id)) Shade.drop(context, kept.need)
        over(context, request.id)
        return null
    }

    /** Send a prepared answer in exactly these words: null when it went, else why not. */
    suspend fun reply(context: Context, api: ApiService, loopId: String, text: String, madeAt: String): String? =
        ReadyAnswers.send(api.now, loopId, text, madeAt, context.getString(R.string.answer_no_word)).takeIf { !it.sent }?.words

    /** Where a card's link leads: `dana://go?to=…` a place to drive to, `?open=…` a page of Dana ([pageOf]); null for another link. */
    fun placeOf(link: Uri): String? = link.takeIf { it.host == GO }?.getQueryParameter("to")?.takeIf { it.isNotBlank() }
    fun pageOf(link: Uri): String? = link.takeIf { it.host == GO }?.getQueryParameter("open")?.takeIf { it.isNotBlank() }

    private const val GO = "go"
}
