package io.github.ronganam.dana.ui.components.answerui

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.Immutable
import androidx.compose.runtime.key
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.dp
import io.github.ronganam.dana.data.answerui.ActionsBlock
import io.github.ronganam.dana.data.answerui.AnswerButton
import io.github.ronganam.dana.data.answerui.AnswerSurface
import io.github.ronganam.dana.data.answerui.BarChartBlock
import io.github.ronganam.dana.data.answerui.FactsBlock
import io.github.ronganam.dana.data.answerui.LineChartBlock
import io.github.ronganam.dana.data.answerui.ListBlock
import io.github.ronganam.dana.data.answerui.TableBlock
import io.github.ronganam.dana.ui.components.content
import io.github.ronganam.dana.ui.theme.circuitColors
import io.github.ronganam.dana.ui.theme.tabular

/**
 * What an answer's buttons and links do where it is drawn. [onAsk] sends an
 * `ask` button (null hides them: a surface that can't send), [onOpen] goes
 * to a Dana path (null hides `open` buttons and leaves list items unlinked).
 * [askEnabled] is false while Dana answers or waits for an answer.
 */
@Immutable
class AnswerUiActions(
    val onAsk: ((AnswerSurface, AnswerButton) -> Unit)?,
    val onOpen: ((String) -> Unit)?,
    val askEnabled: Boolean = true
)

/**
 * The sizes an answer is drawn at: the phone's (the thread, the assistant
 * sheet, the kiosk) or the TV's 10-foot scale. [axis] is the charts' labels
 * (12sp on the phone, `docs/design.md` "Label"); [group] the tonal groups'
 * colour, a step above what the answer sits on.
 */
@Immutable
class AnswerUiStyle(
    val title: TextStyle,
    val body: TextStyle,
    val supporting: TextStyle,
    val axis: TextStyle,
    val chartHeight: Dp,
    val rowHeight: Dp,
    val group: Color
) {
    companion object {
        /** The phone's sizes; [group] for a host on a raised surface (the assistant sheet: `surfaceContainerHigh`). */
        @Composable
        fun phone(group: Color = MaterialTheme.colorScheme.surfaceContainerLow): AnswerUiStyle {
            val t = MaterialTheme.typography
            return AnswerUiStyle(
                title = t.titleMedium.copy(fontWeight = FontWeight.SemiBold),
                body = t.bodyLarge,
                supporting = t.bodyMedium,
                axis = t.labelSmall,
                chartHeight = 176.dp,
                rowHeight = 56.dp,
                group = group
            )
        }
    }
}

/**
 * Dana's answer with UI (server `docs/answer-ui.md`), under the reply: its
 * blocks one under the other, each drawn with Dana's own components
 * (`android/DESIGN.md`, "Answer UI"). The server resolved every value and
 * word; nothing is formatted here. Every content text takes its own
 * direction.
 */
@Composable
fun AnswerUi(
    surface: AnswerSurface,
    modifier: Modifier = Modifier,
    actions: AnswerUiActions? = null,
    style: AnswerUiStyle = AnswerUiStyle.phone()
) {
    Column(modifier.fillMaxWidth(), verticalArrangement = Arrangement.spacedBy(20.dp)) {
        surface.blocks.forEach { block ->
            key(block.id) {
                when (block) {
                    is BarChartBlock -> AnswerBarChart(block, style)
                    is LineChartBlock -> AnswerLineChart(block, style)
                    is ListBlock -> AnswerList(block, style, actions?.onOpen)
                    is TableBlock -> AnswerTable(block, style)
                    is FactsBlock -> AnswerFacts(block, style)
                    is ActionsBlock -> AnswerActions(surface, block, style, actions)
                }
            }
        }
    }
}

/** A block's title ("" draws nothing): sentence case, a step above the body, in its own direction but on the
 *  interface's left edge (docs/design.md §4 rule 3). */
@Composable
internal fun BlockTitle(title: String, style: AnswerUiStyle) {
    if (title.isNotBlank()) Text(
        title,
        style = style.title.content(),
        color = circuitColors.ink,
        textAlign = TextAlign.Left,
        maxLines = 2,
        overflow = TextOverflow.Ellipsis,
        modifier = Modifier.fillMaxWidth().padding(bottom = 8.dp)
    )
}

/** A content value: its own direction, tabular figures (amounts, times, counts line up). */
internal fun TextStyle.value(): TextStyle = content().tabular()
