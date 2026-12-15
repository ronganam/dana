package io.github.ronganam.dana.ui.viewmodels

import io.github.ronganam.dana.data.money.MoneyApi
import io.github.ronganam.dana.data.money.MoneyLedger
import io.github.ronganam.dana.data.money.TrackedMoney
import io.github.ronganam.dana.data.money.TrackedPoint
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.Job
import kotlinx.coroutines.async
import kotlinx.coroutines.awaitAll
import kotlinx.coroutines.coroutineScope
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.flow.update
import kotlinx.coroutines.launch
import kotlinx.serialization.json.JsonObject

/**
 * State of the dashboard views (Overview, Spending, Cash flow, Investments,
 * Meal card): their own payloads, loaded on demand and again when
 * [MoneyController.revision] moves.
 *
 * Each payload is kept with the request it answered ([data]: name →
 * [Loaded]); a view reads one with [got], which returns it only while that
 * request is still the one wanted, so a month switch (or a new horizon)
 * shows skeletons, never the previous month's numbers, while a refresh of
 * the same request keeps the old answer on screen until the new one lands
 * (like the web's `got(name)`).
 */
class MoneyDashState(val money: MoneyController) {

    data class Loaded(val request: String, val body: JsonObject)

    private val _data = MutableStateFlow<Map<String, Loaded>>(emptyMap())
    val data: StateFlow<Map<String, Loaded>> = _data.asStateFlow()

    private val _horizon = MutableStateFlow(90)
    /** Days of the bank balance chart's forecast (90 / 180 / 365); the past shown is as long. */
    val horizon: StateFlow<Int> = _horizon.asStateFlow()

    private val _invDays = MutableStateFlow(365)
    /** The portfolio value chart's range (30 / 90 / 365 days); the payload holds a year. */
    val invDays: StateFlow<Int> = _invDays.asStateFlow()

    private val _everything = MutableStateFlow(false)
    /** Spending's 12 months: false = Everyday (one-offs left out), true = Everything. */
    val everything: StateFlow<Boolean> = _everything.asStateFlow()

    private val _xp = MutableStateFlow(io.github.ronganam.dana.data.money.ExplorePath())
    /** Spending's explorer: the slice drilled into (its group / category is the page's focus). */
    val xp: StateFlow<io.github.ronganam.dana.data.money.ExplorePath> = _xp.asStateFlow()

    private val _flow = MutableStateFlow(io.github.ronganam.dana.data.money.FlowChoice())
    /** Spending's Flow chart: its period and split, the part opened, what the user hid. */
    val flow: StateFlow<io.github.ronganam.dana.data.money.FlowChoice> = _flow.asStateFlow()

    private val _openBills = MutableStateFlow<Set<String>>(emptySet())
    /** Coming up's card bills opened into their parts (keys from [billKey]). */
    val openBills: StateFlow<Set<String>> = _openBills.asStateFlow()

    /** Past / future value lookup on Tracked money (`GET /over-time?at=YYYY-MM-DD`). */
    private val _trackedAt = MutableStateFlow<TrackedPoint?>(null)
    val trackedAt: StateFlow<TrackedPoint?> = _trackedAt.asStateFlow()

    private val _trackedAtError = MutableStateFlow<String?>(null)
    val trackedAtError: StateFlow<String?> = _trackedAtError.asStateFlow()

    private val _trackedAtLoading = MutableStateFlow(false)
    val trackedAtLoading: StateFlow<Boolean> = _trackedAtLoading.asStateFlow()
    private var trackedAtJob: Job? = null

    fun setHorizon(days: Int) { _horizon.value = days }
    fun setInvDays(days: Int) { _invDays.value = days }
    fun setEverything(on: Boolean) { _everything.value = on }
    fun setXp(path: io.github.ronganam.dana.data.money.ExplorePath) { _xp.value = path }
    fun setFlow(change: (io.github.ronganam.dana.data.money.FlowChoice) -> io.github.ronganam.dana.data.money.FlowChoice) = _flow.update(change)
    fun toggleBill(key: String) = _openBills.update { if (key in it) it - key else it + key }

    fun loadTrackedAt(date: String) {
        val d = date.trim()
        if (d.isEmpty()) return
        trackedAtJob?.cancel()
        _trackedAtLoading.value = true
        _trackedAtError.value = null
        trackedAtJob = money.ctx.scope.launch {
            try {
                val o = money.api.get("/over-time", mapOf("months" to 12, "at" to d))
                _trackedAt.value = TrackedMoney.parse(o).at
            } catch (e: Exception) {
                if (e is CancellationException) throw e
                _trackedAt.value = null
                _trackedAtError.value = MoneyLedger.errorText(e)
            } finally {
                _trackedAtLoading.value = false
            }
        }
    }

    fun clearTrackedAt() {
        trackedAtJob?.cancel()
        _trackedAt.value = null
        _trackedAtError.value = null
        _trackedAtLoading.value = false
    }

    /** What each view loads, by name. */
    private fun needs(view: MoneyView, month: String, current: Boolean): List<String> = when (view) {
        MoneyView.OVERVIEW -> listOf("insights", "trends") + if (current) listOf("balance") else emptyList()
        MoneyView.SPENDING -> listOf("pace", "explore", "trends", "merchants")
        MoneyView.CASHFLOW -> listOf("cashflow", "balance", "recurring", "overtime", "choices", "alerts")
        MoneyView.INVESTMENTS -> listOf("portfolio")
        MoneyView.MEALS -> listOf("meals")
        else -> emptyList()
    }

    /** The request of a payload for the month (and horizon): path + query, as [MoneyApi.get] takes them. */
    fun request(name: String, month: String): Pair<String, Map<String, Any?>> = when (name) {
        "insights" -> "/insights" to mapOf("month" to month)
        "pace" -> "/pace" to mapOf("month" to month)
        "balance" -> "/balance" to mapOf("days" to _horizon.value)
        "cashflow" -> "/cashflow" to mapOf("n" to 12, "end" to month)
        "trends" -> "/trends" to mapOf("month" to month)
        "months" -> "/months" to mapOf("n" to 12, "end" to month)
        "explore" -> "/explore" to _xp.value.query(month, _everything.value)
        "flow" -> "/flow" to _flow.value.query(month)
        "flowslice" -> "/flow/slice" to _flow.value.query(month) + _flow.value.path?.query.orEmpty()
        "merchants" -> "/merchants" to mapOf("period" to month, "limit" to 12)
        "recurring" -> "/recurring" to emptyMap()
        "overtime" -> "/over-time" to mapOf("months" to 12)
        "choices" -> "/choices" to emptyMap()
        "alerts" -> "/alerts" to emptyMap()
        "portfolio" -> "/portfolio" to mapOf("days" to 365, "trades" to 50)
        "meals" -> "/meals" to mapOf("months" to 12)
        else -> error("unknown money payload $name")
    }

    private fun key(name: String, month: String): String = request(name, month).let { (p, q) -> p + MoneyApi.qs(q) }

    /** A payload for [month] when it answers the request wanted now, else null (show a skeleton). */
    fun got(data: Map<String, Loaded>, name: String, month: String): JsonObject? =
        data[name]?.takeIf { it.request == key(name, month) }?.body

    /**
     * Load what [view] shows for [month] (a LaunchedEffect keyed on view,
     * month, revision and horizon). Failures are logged, not shown: the
     * shared payloads' error covers an unreachable server.
     */
    suspend fun load(view: MoneyView, month: String) {
        val current = month == io.github.ronganam.dana.data.money.MoneyText.thisMonth()
        loadNames(needs(view, month, current), month)
    }

    /** Load payloads by name (the Flow chart loads its own, so opening a part fetches only that). */
    suspend fun loadNames(names: List<String>, month: String) {
        coroutineScope {
            names.map { name ->
                async {
                    val (path, query) = request(name, month)
                    val want = path + MoneyApi.qs(query)
                    try {
                        val body = money.api.get(path, query)
                        if (key(name, money.month.value) == want) _data.update { it + (name to Loaded(want, body)) }
                    } catch (e: Exception) {
                        if (e is CancellationException) throw e
                        android.util.Log.w("Money", "Couldn't load $name: ${e.message}")
                    }
                }
            }.awaitAll()
        }
    }

    /** The account changed: drop everything loaded. */
    fun forget() {
        _data.value = emptyMap()
        _openBills.value = emptySet()
        _xp.value = io.github.ronganam.dana.data.money.ExplorePath()
        _flow.value = io.github.ronganam.dana.data.money.FlowChoice()
        clearTrackedAt()
    }

    companion object {
        /** A card bill's key in [openBills]. */
        fun billKey(date: String, accountId: String?, label: String) = "$date|${accountId.orEmpty()}|$label"
    }
}
