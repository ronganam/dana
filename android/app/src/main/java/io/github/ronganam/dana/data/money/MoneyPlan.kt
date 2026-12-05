package io.github.ronganam.dana.data.money

import kotlinx.serialization.json.JsonObject

// The Plan view's data (server docs/money.md → "Money over time", "Choices",
// "Default watches") and what a transaction's detail says about a flagged charge.

/** Why a charge stands out (`flag` of `GET transactions/{id}`): [reason] large | first_time | duplicate. */
data class TxnFlag(val reason: String, val why: String) {
    /** "Bigger than usual: about 14× the usual ₪105.00 there" (the web's flagText). */
    val text: String get() = "${HEADS[reason] ?: "Stands out"}: $why"

    companion object {
        private val HEADS = mapOf("large" to "Bigger than usual", "first_time" to "A first charge", "duplicate" to "Charged twice")
        fun parse(o: JsonObject?): TxnFlag? = o?.let { TxnFlag(it.string("reason"), it.string("why")) }
    }
}

/** What else in Dana a charge may be (`explanation`): the sentence and the matches it came from. */
data class TxnExplanation(val text: String, val matches: List<Evidence>) {
    /** One match: [source] call | notification | entry | …, [refType] / [refId] where it opens. */
    data class Evidence(val source: String, val title: String, val detail: String, val at: String?, val refType: String?, val refId: String?) {
        /** "the call with Gal · 14 Nov". */
        fun line(): String = listOfNotNull(title.ifBlank { null }, at?.take(10)?.let { MoneyLedger.shortDate(it) }).joinToString(" · ")
    }

    companion object {
        fun parse(o: JsonObject?): TxnExplanation? = o?.str("text")?.let { text ->
            TxnExplanation(text, o.arr("matches").objects { m ->
                val ref = m.obj("ref")
                Evidence(m.string("source"), m.string("title"), m.string("detail"), m.str("at"), ref?.str("type"), ref?.str("id"))
            })
        }
    }
}

/**
 * The user's answer to a flagged charge (`choices` row): [scope] charge | merchant,
 * [choice] expected | one_off | not_mine | quiet, [label] "₪1,500.00 at …, 17 Nov 2026".
 */
data class MoneyChoice(val id: String, val scope: String, val ref: String, val choice: String, val choiceLabel: String, val label: String, val createdAt: String?) {
    companion object {
        /** The four answers, in the API's order, in the web's words. */
        val CHOICES = listOf("expected" to "Expected", "one_off" to "A one-off", "not_mine" to "Not mine", "quiet" to "Don't flag this merchant")

        fun parse(o: JsonObject?): MoneyChoice? = o?.str("id")?.let {
            MoneyChoice(it, o.string("scope"), o.string("ref"), o.string("choice"), o.str("choice_label") ?: o.string("choice"), o.string("label"), o.str("created_at"))
        }

        fun parseList(o: JsonObject): List<MoneyChoice> = o.arr("choices").objects { parse(it) }
    }
}

/** A default money watch (`GET alerts`): [watchId] null when none was made (no Watches addon, or deleted). */
data class MoneyAlert(val kind: String, val title: String, val event: String, val watchId: String?) {
    /** The title without its "Money: " prefix. */
    val label: String get() = title.removePrefix("Money: ")

    companion object {
        fun parseList(o: JsonObject): List<MoneyAlert> = o.arr("alerts").objects { MoneyAlert(it.string("kind"), it.string("title"), it.string("event"), it.str("watch_id")) }
    }
}

/** An account Dana can't read, added by hand (a pension): its value in agorot as of [valueAt]. */
data class OwnAccount(val id: String, val label: String, val value: Long, val valueAt: String?) {
    companion object {
        fun parse(o: JsonObject?): OwnAccount? = o?.str("id")?.let { OwnAccount(it, o.string("label"), o.longValue("value"), o.str("value_at")) }
    }
}

/**
 * One day of Tracked money (agorot): the parts and their [total] (null when
 * unknown); [low] / [high] the projection's range; [kind] past | future for `at`.
 */
data class TrackedPoint(
    val date: String,
    val bank: Long?,
    val investments: Long?,
    val cardBills: Long?,
    val total: Long?,
    val partial: Boolean,
    val low: Long? = null,
    val high: Long? = null,
    val kind: String? = null
) {
    /** "Bank ₪12,000 · Investments ₪50,000 · Card bills −₪6,000" (the web's trackedParts). */
    fun parts(): String = buildList {
        add(bank?.let { "Bank ${MoneyFormat.whole(it)}" } ?: "Bank unknown")
        investments?.let { add("Investments ${MoneyFormat.whole(it)}") }
        cardBills?.takeIf { it != 0L }?.let { add("Card bills ${MoneyLedger.MINUS}${MoneyFormat.whole(it, MoneyFormat.Sign.NONE)}") }
    }.joinToString(" · ")

    companion object {
        fun parse(o: JsonObject?): TrackedPoint? = o?.str("date")?.let {
            TrackedPoint(
                it, o.long("bank"), o.long("investments"), o.long("card_bills"), o.long("total"), o.flag("partial"),
                o.long("low"), o.long("high"), o.str("kind")
            )
        }
    }
}

/**
 * `GET over-time`: Tracked money (bank + investments − card bills not paid
 * yet; never net worth). [series] month ends up to today, [projection] the
 * next month ends, [at] one asked day, [own] the hand-added accounts.
 */
data class TrackedMoney(
    val label: String,
    val about: String,
    val now: TrackedPoint?,
    val series: List<TrackedPoint>,
    val projection: List<TrackedPoint>,
    val at: TrackedPoint?,
    val banks: Int,
    val cards: Int,
    val investments: Int,
    val own: List<OwnAccount>
) {
    /** As the bank balance chart draws it: known month ends as the history, today + the projection (with its range) ahead. */
    fun balance(): MoneyBalance? {
        val history = series.mapNotNull { p -> p.total?.let { BalancePoint(p.date, it) } }
        val n = now
        val ahead = projection.filter { it.total != null }
        val fc = if (ahead.isNotEmpty() && n?.total != null) listOf(BalancePoint(n.date, n.total, n.total, n.total)) +
            ahead.map { BalancePoint(it.date, it.total!!, it.low ?: it.total, it.high ?: it.total) } else emptyList()
        if (history.isEmpty() && fc.isEmpty()) return null
        return MoneyBalance(
            history,
            if (fc.isEmpty()) null else MoneyForecast(n!!.date, n.total!!, fc.last().date, fc, emptyList(), null, null, emptyList(), 0)
        )
    }

    /** The point of [date] among the series and the projection (the chart's readout). */
    fun pointOn(date: String): TrackedPoint? = (series + projection).firstOrNull { it.date == date } ?: now?.takeIf { it.date == date }

    companion object {
        fun parse(o: JsonObject): TrackedMoney {
            val acc = o.obj("accounts")
            return TrackedMoney(
                label = o.str("label") ?: "Tracked money",
                about = o.string("about"),
                now = TrackedPoint.parse(o.obj("now")),
                series = o.arr("series").objects { TrackedPoint.parse(it) },
                projection = o.arr("projection").objects { TrackedPoint.parse(it) },
                at = TrackedPoint.parse(o.obj("at")),
                banks = acc?.intValue("bank") ?: 0,
                cards = acc?.intValue("card") ?: 0,
                investments = acc?.intValue("investment") ?: 0,
                own = acc?.arr("own").objects { OwnAccount.parse(it) }
            )
        }
    }
}
