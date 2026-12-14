package io.github.ronganam.dana.ui.components.answerui

import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.FlowRow
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.alpha
import androidx.compose.ui.draw.clip
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import io.github.ronganam.dana.data.answerui.ActionsBlock
import io.github.ronganam.dana.data.answerui.AnswerButton
import io.github.ronganam.dana.data.answerui.AnswerSurface
import io.github.ronganam.dana.ui.components.accentFill
import io.github.ronganam.dana.ui.components.content
import io.github.ronganam.dana.ui.theme.circuitColors

/**
 * The buttons of the [actions] a host can do: what it can't (no [AnswerUiActions.onAsk]
 * or [AnswerUiActions.onOpen]) is left out, and with none left nothing is
 * drawn. An `ask` button waits (dimmed) while Dana answers or waits for an answer.
 */
private fun ActionsBlock.doable(actions: AnswerUiActions?): List<AnswerButton> = buttons.filter {
    when (it.kind) {
        AnswerButton.ASK -> actions?.onAsk != null
        AnswerButton.OPEN -> actions?.onOpen != null
        else -> false
    }
}

/**
 * An answer's buttons (`docs/design.md` §3, "Buttons"), fully rounded and
 * 48dp: at most one filled (the accent gradient), tonal (the accent
 * container), or text in the accent. Their words are the model's, in their
 * own direction.
 */
@Composable
internal fun AnswerActions(surface: AnswerSurface, block: ActionsBlock, style: AnswerUiStyle, actions: AnswerUiActions?) {
    val buttons = block.doable(actions)
    if (actions == null || buttons.isEmpty()) return
    Column(Modifier.fillMaxWidth()) {
        BlockTitle(block.title, style)
        FlowRow(horizontalArrangement = Arrangement.spacedBy(8.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
            buttons.forEach { b ->
                val enabled = b.kind == AnswerButton.OPEN || actions.askEnabled
                AnswerButtonView(b, enabled, style) {
                    when (b.kind) {
                        AnswerButton.ASK -> actions.onAsk?.invoke(surface, b)
                        AnswerButton.OPEN -> actions.onOpen?.invoke(b.open)
                    }
                }
            }
        }
    }
}

@Composable
private fun AnswerButtonView(button: AnswerButton, enabled: Boolean, style: AnswerUiStyle, onClick: () -> Unit) {
    val c = circuitColors
    val cs = MaterialTheme.colorScheme
    val (fill, ink) = when (button.style) {
        AnswerButton.FILLED -> Modifier.background(accentFill(enabled)) to c.onAccentFilled
        AnswerButton.TEXT -> Modifier to c.accent
        else -> Modifier.background(cs.primaryContainer) to cs.onPrimaryContainer
    }
    Box(
        Modifier
            .heightIn(min = 48.dp)
            // A filled one dims through its own fill.
            .alpha(if (enabled || button.style == AnswerButton.FILLED) 1f else 0.5f)
            .clip(RoundedCornerShape(24.dp))
            .then(fill)
            .clickable(enabled = enabled, role = Role.Button, onClick = onClick)
            .padding(horizontal = if (button.style == AnswerButton.TEXT) 16.dp else 24.dp, vertical = 12.dp),
        contentAlignment = Alignment.Center
    ) {
        Text(button.label, style = style.supporting.content().copy(fontWeight = FontWeight.Medium), color = ink, maxLines = 2)
    }
}
