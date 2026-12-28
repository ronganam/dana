package io.github.ronganam.dana.ui.screens.ideas

import io.github.ronganam.dana.data.models.Idea
import io.github.ronganam.dana.data.models.IdeaStep
import io.github.ronganam.dana.ui.screens.common.isolatedParts
import java.time.LocalDate
import java.time.LocalDateTime
import java.time.OffsetDateTime
import java.time.ZoneId
import java.time.format.DateTimeFormatter
import java.util.Locale

/** What the user did with one idea before its button: the step they chose and what they typed in each (by step). */
data class IdeaEdit(
    val step: Int = 0,
    val texts: Map<Int, String> = emptyMap(),
    /** A step is being done: nothing can be tapped twice. */
    val busy: Boolean = false,
    /** Why it did not work, in words. */
    val failed: String = ""
)

/** An idea just refused, where it stood: its Undo, and why it was no good. [answered]: that was said too. */
data class IdeaAfter(val idea: Idea, val at: Int, val message: String, val undoId: String?, val answered: Boolean = false)

/** Pure rules of the ideas' page (server docs/looks.md; tested in IdeasTest). */
object IdeaModel {

    fun step(idea: Idea, edit: IdeaEdit?): IdeaStep? = idea.steps.getOrNull(index(idea, edit))

    fun index(idea: Idea, edit: IdeaEdit?): Int = (edit?.step ?: 0).coerceIn(0, (idea.steps.size - 1).coerceAtLeast(0))

    /** What the message's field holds and what the button sends; null: the step has nothing to edit. */
    fun text(idea: Idea, edit: IdeaEdit?): String? = step(idea, edit)?.text?.let { edit?.texts?.get(index(idea, edit)) ?: it }

    /** Dana's own words back in the field: not something typed. */
    fun typed(idea: Idea, edit: IdeaEdit?, text: String): IdeaEdit {
        val i = index(idea, edit)
        val texts = edit?.texts.orEmpty().let { if (text == idea.steps.getOrNull(i)?.text) it - i else it + (i to text) }
        return (edit ?: IdeaEdit()).copy(step = i, texts = texts, failed = "")
    }

    fun canDo(idea: Idea, edit: IdeaEdit?): Boolean = edit?.busy != true && step(idea, edit) != null && text(idea, edit)?.isBlank() != true

    /** The idea open on the page: the one the user opened while it is there, else the first. */
    fun openOne(items: List<Idea>, picked: String?): String? = items.firstOrNull { it.id == picked }?.id ?: items.firstOrNull()?.id

    /** What reading it rests on and until when: "WhatsApp, Google Calendar · By tonight 18:05". */
    fun quietLine(idea: Idea): String = isolatedParts(listOf(idea.sources.joinToString(", "), idea.byText).filter { it.isNotBlank() }.joinToString(" · "))

    /** A step's fact as its card says it; a bare date in words. */
    fun fact(value: String): String = runCatching { LocalDate.parse(value).format(DAY) }.getOrDefault(value)

    /** "Dana suggests", and how many more there are after the first. */
    fun more(count: Int): String? = (count - 1).takeIf { it > 0 }?.let { "$it more" }

    /** When Dana last went over everything: "Looked at 12:00", "Looked yesterday at 20:30". */
    fun lookedWords(last: String?, now: LocalDateTime, zone: ZoneId = ZoneId.systemDefault()): String {
        val at = last?.let { runCatching { OffsetDateTime.parse(it).atZoneSameInstant(zone).toLocalDateTime() }.getOrNull() } ?: return "Dana hasn't looked yet"
        val time = at.format(CLOCK)
        return when (at.toLocalDate()) {
            now.toLocalDate() -> "Looked at $time"
            now.toLocalDate().minusDays(1) -> "Looked yesterday at $time"
            else -> "Looked ${at.format(SHORT_DAY)} at $time"
        }
    }

    /** What became of an idea that is no longer here. */
    fun pastWords(idea: Idea): String = when (idea.state) {
        Idea.DONE -> idea.reason.ifBlank { "Done" }
        Idea.NO -> idea.reason.ifBlank { "You said no" }
        "later" -> idea.laterText.ifBlank { "Put off" }
        else -> "Its time passed"
    }

    /** A done one stays done; any other can be shown again. */
    fun canReopen(idea: Idea): Boolean = idea.state != Idea.DONE

    private val CLOCK = DateTimeFormatter.ofPattern("HH:mm", Locale.ENGLISH)
    private val DAY = DateTimeFormatter.ofPattern("EEEE d MMMM", Locale.ENGLISH)
    private val SHORT_DAY = DateTimeFormatter.ofPattern("EEE d MMM", Locale.ENGLISH)
}
