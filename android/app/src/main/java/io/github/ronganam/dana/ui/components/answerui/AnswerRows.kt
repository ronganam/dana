package io.github.ronganam.dana.ui.components.answerui

import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.BoxWithConstraints
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.RowScope
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.width
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import io.github.ronganam.dana.data.answerui.FactsBlock
import io.github.ronganam.dana.data.answerui.ListBlock
import io.github.ronganam.dana.data.answerui.TableBlock
import io.github.ronganam.dana.ui.components.ContentTitle
import io.github.ronganam.dana.ui.components.circuit.groupItemShape
import io.github.ronganam.dana.ui.theme.Group
import io.github.ronganam.dana.ui.theme.circuitColors

/** Narrower than this per column, a table is drawn as stacked rows. */
private val TABLE_COLUMN_MIN = 96.dp

/**
 * [count] joined rows on a tonal group (`docs/design.md` §3, "Group and
 * rows"): 24dp outside corners, 8dp where rows meet, 2dp between them.
 */
@Composable
private fun Joined(count: Int, style: AnswerUiStyle, row: @Composable (Int) -> Unit) {
    Column(Modifier.fillMaxWidth(), verticalArrangement = Arrangement.spacedBy(Group.gap)) {
        repeat(count) { i ->
            Column(Modifier.fillMaxWidth().clip(groupItemShape(i, count)).background(style.group)) { row(i) }
        }
    }
}

/**
 * One row's padding and height, the same columns in every block; [dense]
 * rows (facts, a table's) are a step shorter than a list item's.
 */
@Composable
private fun AnswerRow(style: AnswerUiStyle, modifier: Modifier = Modifier, dense: Boolean = false, content: @Composable RowScope.() -> Unit) {
    Row(
        modifier.fillMaxWidth().heightIn(min = if (dense) style.rowHeight - 8.dp else style.rowHeight).padding(horizontal = 16.dp, vertical = 10.dp),
        verticalAlignment = Alignment.CenterVertically,
        content = content
    )
}

/**
 * A list: each item a joined row with its title, one supporting line and
 * one trailing value (tabular). An item with a Dana path opens it when
 * [onOpen] is given (the row is the link, no chevron).
 */
@Composable
internal fun AnswerList(block: ListBlock, style: AnswerUiStyle, onOpen: ((String) -> Unit)?) {
    val c = circuitColors
    Column(Modifier.fillMaxWidth()) {
        BlockTitle(block.title, style)
        Joined(block.items.size, style) { i ->
            val item = block.items[i]
            val open = item.open.takeIf { it.startsWith("/") && onOpen != null }
            AnswerRow(style, if (open != null) Modifier.clickable(role = Role.Button) { onOpen?.invoke(open) } else Modifier) {
                ContentTitle(
                    item.title,
                    Modifier.weight(1f),
                    supporting = item.supporting.ifBlank { null },
                    titleStyle = style.body.copy(fontWeight = FontWeight.Medium),
                    supportingStyle = style.supporting,
                    titleColor = c.ink,
                    supportingColor = c.inkSoft,
                    titleLines = 2
                )
                if (item.value.isNotBlank()) {
                    Spacer(Modifier.width(12.dp))
                    Text(item.value, style = style.body.value(), color = c.ink, maxLines = 1)
                }
            }
        }
    }
}

/** Facts: label · value rows (the label in ink soft, the value in its own direction). */
@Composable
internal fun AnswerFacts(block: FactsBlock, style: AnswerUiStyle) {
    val c = circuitColors
    Column(Modifier.fillMaxWidth()) {
        BlockTitle(block.title, style)
        Joined(block.facts.size, style) { i ->
            val fact = block.facts[i]
            AnswerRow(style, dense = true) {
                Text(
                    fact.label, style = style.supporting.value(), color = c.inkSoft, textAlign = TextAlign.Left,
                    maxLines = 2, overflow = TextOverflow.Ellipsis, modifier = Modifier.weight(0.4f)
                )
                Spacer(Modifier.width(12.dp))
                // The label keeps the interface's left edge and the value its right one, in any script
                // (docs/design.md §4 rule 3), as on the web.
                Text(fact.value, style = style.body.value(), color = c.ink, textAlign = TextAlign.Right, modifier = Modifier.weight(0.6f))
            }
        }
    }
}

/**
 * A table: the column labels over joined rows, number-like columns at the
 * end with tabular figures. When the columns don't fit (under 96dp each) the
 * rows stack: the first cell as the row's title, the others as label ·
 * value lines under it.
 */
@Composable
internal fun AnswerTable(block: TableBlock, style: AnswerUiStyle) {
    Column(Modifier.fillMaxWidth()) {
        BlockTitle(block.title, style)
        BoxWithConstraints(Modifier.fillMaxWidth()) {
            if (maxWidth / block.columns.size < TABLE_COLUMN_MIN) StackedTable(block, style) else WideTable(block, style)
        }
    }
}

@Composable
private fun WideTable(block: TableBlock, style: AnswerUiStyle) {
    val c = circuitColors
    // The first column holds the names: a little more room than the values.
    val weights = block.columns.indices.map { if (it == 0) 1.4f else 1f }
    Column(Modifier.fillMaxWidth()) {
        Row(Modifier.fillMaxWidth().padding(horizontal = 16.dp).padding(bottom = 6.dp), horizontalArrangement = Arrangement.spacedBy(12.dp)) {
            block.columns.forEachIndexed { i, col ->
                Text(
                    col.label,
                    style = style.supporting.value().copy(textAlign = if (col.atEnd) TextAlign.Right else TextAlign.Left),
                    color = c.inkSoft, maxLines = 1, overflow = TextOverflow.Ellipsis,
                    modifier = Modifier.weight(weights[i])
                )
            }
        }
        Joined(block.rows.size, style) { r ->
            AnswerRow(style, dense = true) {
                block.columns.forEachIndexed { i, col ->
                    if (i > 0) Spacer(Modifier.width(12.dp))
                    Text(
                        block.rows[r][i],
                        style = (if (i == 0) style.body.copy(fontWeight = FontWeight.Medium) else style.body).value()
                            .copy(textAlign = if (col.atEnd) TextAlign.Right else TextAlign.Left),
                        color = c.ink, maxLines = 2, overflow = TextOverflow.Ellipsis,
                        modifier = Modifier.weight(weights[i])
                    )
                }
            }
        }
    }
}

@Composable
private fun StackedTable(block: TableBlock, style: AnswerUiStyle) {
    val c = circuitColors
    Joined(block.rows.size, style) { r ->
        val row = block.rows[r]
        Column(Modifier.fillMaxWidth().padding(horizontal = 16.dp, vertical = 12.dp), verticalArrangement = Arrangement.spacedBy(4.dp)) {
            Text(row[0], style = style.body.copy(fontWeight = FontWeight.Medium).value(), color = c.ink, textAlign = TextAlign.Left, modifier = Modifier.fillMaxWidth())
            block.columns.drop(1).forEachIndexed { j, col ->
                val cell = row[j + 1]
                if (cell.isNotBlank()) Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.Top) {
                    Text(col.label, style = style.supporting.value(), color = c.inkSoft, textAlign = TextAlign.Left, maxLines = 1, modifier = Modifier.weight(0.4f))
                    Spacer(Modifier.width(12.dp))
                    Text(
                        cell, style = style.supporting.value().copy(textAlign = if (col.atEnd) TextAlign.Right else TextAlign.Left),
                        color = c.ink, modifier = Modifier.weight(0.6f)
                    )
                }
            }
        }
    }
}
