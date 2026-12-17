package io.github.ronganam.dana.ui.components

import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.widthIn
import androidx.compose.runtime.Composable
import androidx.compose.runtime.remember
import androidx.compose.ui.Modifier
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.dp
import io.github.ronganam.dana.data.chat.ApprovalReading
import io.github.ronganam.dana.data.connector.HeldCall
import io.github.ronganam.dana.data.connector.HeldCalls
import io.github.ronganam.dana.data.connector.HeldRefusal
import io.github.ronganam.dana.ui.components.circuit.StepRow
import io.github.ronganam.dana.ui.components.circuit.StepState
import io.github.ronganam.dana.ui.screens.chat.ApprovalCardView
import io.github.ronganam.dana.ui.screens.chat.CARD_MAX
import io.github.ronganam.dana.ui.viewmodels.HeldController

/**
 * A connected app's held call (server docs/connector.md, "Held calls") as the chat's own
 * approval card: the question naming the app and the target ("Let Claude delete the reminder
 * ‘Milk’?"), the words, the card's yes and no. The yes hands on the card's proof it was read
 * ([ApprovalReading.Read]); while the server refuses it ([refusal]: every connected app paused)
 * the card says why and offers only its no. Sent, its buttons wait; answered, it gives way
 * to how it ended on a step line, as a chat approval does ("Claude asked to delete the reminder
 * ‘Milk’: done." with the start of the result under it), until the card leaves.
 */
@Composable
fun HeldCallCard(
    call: HeldCall,
    answer: HeldController.Answer?,
    onApprove: (ApprovalReading.Read) -> Unit,
    onDeny: () -> Unit,
    modifier: Modifier = Modifier,
    maxWidth: Dp = CARD_MAX,
    /** The server would not take its yes now (every app paused, or `read_first`): its sentence, and no yes. */
    refusal: HeldRefusal? = null,
) {
    if (answer is HeldController.Answer.Ended) {
        val o = answer.outcome
        val label = if (o.status.isBlank()) "It was already answered, or it expired." else HeldCalls.outcome(call.card, o.status)
        StepRow(
            label = label,
            state = when (o.status) {
                "approved" -> StepState.Done
                "failed" -> StepState.Failed
                else -> StepState.Next
            },
            reason = HeldCalls.outcomeNote(o),
            modifier = modifier.widthIn(max = maxWidth).fillMaxWidth().padding(horizontal = 16.dp, vertical = 8.dp)
        )
    } else {
        val view = remember(call) { call.view }
        ApprovalCardView(view, onApprove, onDeny, modifier, enabled = answer == null, maxWidth = maxWidth, blocked = refusal?.detail)
    }
}
