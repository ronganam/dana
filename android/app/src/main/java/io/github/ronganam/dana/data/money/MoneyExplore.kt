package io.github.ronganam.dana.data.money

import kotlinx.serialization.json.JsonObject
import kotlin.math.abs
import kotlin.math.max
import kotlin.math.roundToInt

// Spending's explorer: `GET /api/money/explore?month=&mode=&group=&category=&merchant=`
// (server docs/money.md, "Explore"): one slice of the month's spending, its parts one
// level down and its charges. All spending → a group → a category → a merchant → its
// charges. The pure parts here mirror the web's (money-core.js `explore*`).

/** Where the explorer is: nothing = All spending. */
data class ExplorePath(val group: String? = null, val category: String? = null, val merchant: String? = null) {
    /** The page's focus (what Transactions filters on): the category, else the group. */
    val focus: String? get() = category ?: group

    fun query(month: String, everything: Boolean): Map<String, Any?> = buildMap {
        put("month", month)
        put("mode", if (everything) "everything" else "everyday")
        group?.let { put("group", it) }
        category?.let { put("category", it) }
        merchant?.let { put("merchant", it) }
    }
}

data class ExploreCrumb(val level: String, val key: String, val label: String)

data class ExplorePart(
    val key: String?,
    val label: String,
    val group: String?,
    val total: Long,
    val typical: Long?,
    val count: Int,
    val share: Double,
    val months: List<Long>,
    val drill: Boolean
)

data class ExploreCharge(
    val id: String,
    val merchant: String,
    val purchaseDate: String,
    val amount: Long,
    val categoryLabel: String?,
    val accountLabel: String?,
    val kind: String?
) {
    companion object {
        /** A payload's `charges`. */
        fun list(o: JsonObject): List<ExploreCharge> = o.arr("charges").objects { t ->
            ExploreCharge(
                id = t.string("id"), merchant = t.str("merchant") ?: t.str("description") ?: "—",
                purchaseDate = t.string("purchase_date"), amount = t.long("amount") ?: 0,
                categoryLabel = t.str("category_label"), accountLabel = t.str("account_label"), kind = t.str("kind")
            )
        }
    }
}

data class MoneyExplore(
    val month: String,
    val label: String,
    val inProgress: Boolean,
    val elapsed: Int,
    val days: Int,
    val mode: String,
    val months: List<Pair<String, String>>,
    val level: String,
    val path: List<ExploreCrumb>,
    val partsLevel: String?,
    val total: Long,
    val typical: Long?,
    val count: Int,
    val series: List<Long>,
    val parts: List<ExplorePart>,
    val charges: List<ExploreCharge>
) {
    companion object {
        fun parse(o: JsonObject) = MoneyExplore(
            month = o.string("month"),
            label = o.string("label"),
            inProgress = o.flag("in_progress"),
            elapsed = o.intValue("elapsed"),
            days = o.intValue("days"),
            mode = o.string("mode", "everyday"),
            months = o.arr("months").objects { it.string("month") to it.string("label") },
            level = o.string("level", "all"),
            path = o.arr("path").objects { ExploreCrumb(it.string("level"), it.string("key"), it.string("label")) },
            partsLevel = o.str("parts_level"),
            total = o.long("total") ?: 0,
            typical = o.long("typical"),
            count = o.intValue("count"),
            series = o.longs("series")?.map { it ?: 0 }.orEmpty(),
            parts = o.arr("parts").objects { p ->
                ExplorePart(
                    key = p.str("key"), label = p.string("label"), group = p.str("group"),
                    total = p.long("total") ?: 0, typical = p.long("typical"), count = p.intValue("count"),
                    share = p.dbl("share") ?: 0.0, months = p.longs("months")?.map { it ?: 0 }.orEmpty(),
                    drill = p.flag("drill")
                )
            },
            charges = ExploreCharge.list(o)
        )

        /** The path a page focus (a group or category key, "uncategorized") stands for; a key that is both is the group. */
        fun focusPath(focus: String?, groupOf: (String) -> String?): ExplorePath {
            if (focus.isNullOrEmpty()) return ExplorePath()
            if (focus == "uncategorized") return ExplorePath(group = "uncategorized")
            val g = groupOf(focus)
            return if (g == null || g == focus) ExplorePath(group = focus) else ExplorePath(group = g, category = focus)
        }
    }

    /** The path of a breadcrumb: -1 = All spending, else up to and with path[i]. */
    fun up(i: Int): ExplorePath {
        val kept = path.take(i + 1).associate { it.level to it.key }
        return ExplorePath(kept["group"], kept["category"], kept["merchant"])
    }

    /** One level down into a part (a merchant keeps the group and category above it). */
    fun drill(key: String): ExplorePath {
        val here = up(path.size - 1)
        return when (partsLevel) {
            "group" -> ExplorePath(group = key)
            "category" -> here.copy(category = key)
            "merchant" -> here.copy(merchant = key)
            else -> here
        }
    }

    /** A part's colour slot: groups their own hue; below, the first six parts p0…p5, the rest "rest". */
    fun slot(i: Int): String {
        val p = parts[i]
        if (partsLevel == "group") return MoneyDashGeometry.seriesOf(if (p.key == "uncategorized") null else p.key)
        return if (p.key == null || i >= 6) "rest" else "p$i"
    }

    /** The bars' series, biggest part first (the bottom of the stack); a merchant is one series in its group's hue. */
    val slots: List<String>
        get() = if (parts.isEmpty()) listOf(MoneyDashGeometry.seriesOf(path.firstOrNull()?.key?.takeIf { it != "uncategorized" }))
        else parts.indices.map { slot(it) }.distinct()

    /** The 12 months as a months payload for [MoneyDashGeometry.months] (with [slots]). */
    fun asMonths(): MoneyMonths {
        val ss = slots
        val lone = parts.isEmpty()
        return MoneyMonths(
            groups = ss.map { k ->
                GroupLabel(k, if (lone) path.lastOrNull()?.label.orEmpty()
                else parts.indices.filter { slot(it) == k }.let { if (it.size > 1) "The rest" else parts[it[0]].label })
            },
            months = months.mapIndexed { i, (m, label) ->
                val sums = mutableMapOf<String, Long>()
                if (lone) sums[ss[0]] = series.getOrElse(i) { 0 }
                else parts.forEachIndexed { j, p -> val k = slot(j); sums[k] = (sums[k] ?: 0) + p.months.getOrElse(i) { 0 } }
                MonthTotal(m, label, sums.values.sumOf { max(0L, it) }, sums)
            }
        )
    }

    /** The slice against typical in words ("up 24% on a typical ₪1,200"), "" without a typical. */
    fun vsTypical(): String {
        val t = typical ?: return ""
        if (t <= 0) return ""
        val d = total - t
        if (abs(d) < max(1000.0, t * 0.05)) return if (inProgress) "so far, a typical month is ${MoneyFormat.whole(t, MoneyFormat.Sign.NONE)}" else "about usual"
        val pct = (abs(d).toDouble() / t * 100).roundToInt()
        return "${if (inProgress) "so far " else ""}${if (d > 0) "up" else "down"} $pct% on a typical ${MoneyFormat.whole(t, MoneyFormat.Sign.NONE)}"
    }
}
