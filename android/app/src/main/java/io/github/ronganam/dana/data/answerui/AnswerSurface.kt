package io.github.ronganam.dana.data.answerui

import io.github.ronganam.dana.data.network.ApiJson
import io.github.ronganam.dana.data.network.LenientList
import kotlinx.serialization.SerialName
import kotlinx.serialization.Serializable
import kotlinx.serialization.json.JsonElement
import kotlinx.serialization.json.JsonObject

/**
 * Answers with UI (server `docs/answer-ui.md`; fixture
 * `server/tests/fixtures/answer_ui_web.json`): the resolved surface the
 * server stores on an assistant message as `ui` and sends on the `final`
 * run event. Display values only — the server formats every number and
 * word; the app draws them with its own components and never formats. These
 * classes are their own wire form: omitted fields take the defaults, unknown
 * keys are ignored, a block of a type this app doesn't know (or that doesn't
 * parse) is dropped, so a newer server never breaks an older app.
 */

/** The wire version this app draws; a newer surface is left out (the reply text says it all on its own). */
const val ANSWER_UI_VERSION = 1

@Serializable
data class AnswerSurface(
    val v: Int = ANSWER_UI_VERSION,
    val id: String = "",
    /** Made in a turn that read text written by others: a tap from it starts a tainted turn (the server's concern). */
    val tainted: Boolean = false,
    val blocks: LenientList<AnswerBlock> = emptyList()
) {
    /**
     * What this app can draw: its own version, an id, and the blocks that
     * have something to show (an actions block keeps its usable buttons,
     * at most one of them filled); null when nothing is left.
     */
    fun drawable(): AnswerSurface? {
        if (v !in 1..ANSWER_UI_VERSION || id.isBlank()) return null
        val shown = blocks.mapNotNull { it.shown() }
        return if (shown.isEmpty()) null else copy(blocks = shown)
    }

    fun toJson(): JsonElement = ApiJson.encodeToJsonElement(serializer(), this)

    companion object {
        /** A message's or an event's `ui` as the app draws it; null when absent, malformed or nothing is drawable. */
        fun from(element: JsonElement?): AnswerSurface? {
            val obj = element as? JsonObject ?: return null
            return runCatching { ApiJson.decodeFromJsonElement(serializer(), obj) }.getOrNull()?.drawable()
        }
    }
}

/** One block of a surface; [id] is `b1`, `b2`…, [title] "" when it has none. */
@Serializable
sealed interface AnswerBlock {
    val id: String
    val title: String

    /** This block as drawn (cleaned up), or null when it has nothing to show. */
    fun shown(): AnswerBlock?
}

/** A bar or line chart: numbers for the geometry, the server's words for them. */
sealed interface AnswerChart : AnswerBlock {
    /** `number` · `currency` · `percent`. */
    val unit: String
    val points: List<ChartPoint>
    val reference: ChartReference?
    /** The axis top, nice-rounded by the server. */
    val max: Double
    /** The gridlines (three), bottom to top. */
    val ticks: List<ChartTick>
    /** One sentence for screen readers: every label and value. */
    val summary: String
}

@Serializable
data class ChartPoint(val label: String = "", val value: Double = 0.0, val display: String = "", val highlight: Boolean = false)

@Serializable
data class ChartReference(val value: Double = 0.0, val display: String = "", val label: String = "")

@Serializable
data class ChartTick(val value: Double = 0.0, val display: String = "")

@Serializable
@SerialName("bar_chart")
data class BarChartBlock(
    override val id: String = "",
    override val title: String = "",
    override val unit: String = "number",
    override val points: LenientList<ChartPoint> = emptyList(),
    override val reference: ChartReference? = null,
    override val max: Double = 0.0,
    override val ticks: LenientList<ChartTick> = emptyList(),
    override val summary: String = ""
) : AnswerChart {
    override fun shown(): AnswerBlock? = takeIf { points.isNotEmpty() }
}

@Serializable
@SerialName("line_chart")
data class LineChartBlock(
    override val id: String = "",
    override val title: String = "",
    override val unit: String = "number",
    override val points: LenientList<ChartPoint> = emptyList(),
    override val reference: ChartReference? = null,
    override val max: Double = 0.0,
    override val ticks: LenientList<ChartTick> = emptyList(),
    override val summary: String = ""
) : AnswerChart {
    override fun shown(): AnswerBlock? = takeIf { points.size >= 2 }
}

/** A list item; [open] is a Dana path ("" when it opens nothing). */
@Serializable
data class AnswerListItem(val title: String = "", val supporting: String = "", val value: String = "", val open: String = "")

@Serializable
@SerialName("list")
data class ListBlock(
    override val id: String = "",
    override val title: String = "",
    val items: LenientList<AnswerListItem> = emptyList()
) : AnswerBlock {
    override fun shown(): AnswerBlock? = copy(items = items.filter { it.title.isNotBlank() }).takeIf { it.items.isNotEmpty() }
}

/** A table column; [align] `end` for number-like fields. */
@Serializable
data class TableColumn(val label: String = "", val align: String = "start") {
    val atEnd: Boolean get() = align == "end"
}

@Serializable
@SerialName("table")
data class TableBlock(
    override val id: String = "",
    override val title: String = "",
    val columns: LenientList<TableColumn> = emptyList(),
    val rows: LenientList<List<String>> = emptyList()
) : AnswerBlock {
    /** Every row as wide as the columns (a short one padded with "", a long one cut). */
    override fun shown(): AnswerBlock? {
        if (columns.isEmpty()) return null
        val fitted = rows.map { r -> List(columns.size) { r.getOrElse(it) { "" } } }
        return if (fitted.isEmpty()) null else copy(rows = fitted)
    }
}

@Serializable
data class AnswerFact(val label: String = "", val value: String = "")

@Serializable
@SerialName("facts")
data class FactsBlock(
    override val id: String = "",
    override val title: String = "",
    val facts: LenientList<AnswerFact> = emptyList()
) : AnswerBlock {
    override fun shown(): AnswerBlock? = copy(facts = facts.filter { it.value.isNotBlank() }).takeIf { it.facts.isNotEmpty() }
}

/**
 * A button under the answer: [ASK] sends its [label] as the user's message
 * (with `tap`), [OPEN] goes to the Dana path [open]. [style] `filled` ·
 * `tonal` · `text`.
 */
@Serializable
data class AnswerButton(
    val id: String = "",
    val label: String = "",
    val kind: String = ASK,
    val open: String = "",
    val style: String = TONAL
) {
    val usable: Boolean
        get() = id.isNotBlank() && label.isNotBlank() && (kind == ASK || (kind == OPEN && open.startsWith("/")))

    companion object {
        const val ASK = "ask"
        const val OPEN = "open"
        const val FILLED = "filled"
        const val TONAL = "tonal"
        const val TEXT = "text"
    }
}

@Serializable
@SerialName("actions")
data class ActionsBlock(
    override val id: String = "",
    override val title: String = "",
    val buttons: LenientList<AnswerButton> = emptyList()
) : AnswerBlock {
    /** Usable buttons only, at most three, one filled (a later filled one turns tonal). */
    override fun shown(): AnswerBlock? {
        val usable = buttons.filter { it.usable }.take(3)
        val firstFilled = usable.indexOfFirst { it.style == AnswerButton.FILLED }
        val fixed = usable.mapIndexed { i, b -> if (b.style == AnswerButton.FILLED && i != firstFilled) b.copy(style = AnswerButton.TONAL) else b }
        return copy(buttons = fixed).takeIf { fixed.isNotEmpty() }
    }
}

/** An `ask` button's tap, sent with its label (`POST /api/assistant/message` `tap`): which surface, which button. */
@Serializable
data class AnswerTap(val ui: String, val button: String)
