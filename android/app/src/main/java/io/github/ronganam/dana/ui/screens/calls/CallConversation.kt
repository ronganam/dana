package io.github.ronganam.dana.ui.screens.calls

import androidx.compose.foundation.background
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.selection.SelectionContainer
import androidx.compose.material3.FilledTonalButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.unit.dp
import io.github.ronganam.dana.data.models.CallTurn
import io.github.ronganam.dana.ui.components.content
import io.github.ronganam.dana.ui.components.isRtlText
import io.github.ronganam.dana.ui.theme.LocalHues
import io.github.ronganam.dana.ui.viewmodels.CallsController

/*
 * What was said in a call, as a chat: the user's words at the end on the
 * violet container, the other side's at the start. The web's Calls page draws
 * the same turns the same way (addons/phone/web/calls-core.js `chatOf`).
 */

internal enum class ChatSide { ME, THEM, NOTE }

/**
 * One bubble. [name] shows over it when the page's header does not already say who is on the other side (a third
 * voice, or none that is the contact); [speaker] is who a screen reader says; [ownHue] a voice beside the two of the call.
 */
internal data class ChatLine(val side: ChatSide, val name: String?, val speaker: String, val ownHue: Boolean, val text: String)

internal fun chatOf(turns: List<CallTurn>): List<ChatLine> {
    val said = turns.filter { it.text.isNotBlank() }
    val justTwo = said.any { it.who == "contact" } && said.none { it.who == "other" }
    return said.map { t ->
        when (t.who) {
            "me" -> ChatLine(ChatSide.ME, null, "You", false, t.text)
            "" -> ChatLine(ChatSide.NOTE, null, "", false, t.text)
            else -> ChatLine(ChatSide.THEM, t.name.takeIf { !justTwo && it.isNotBlank() }, t.name, t.who == "other", t.text)
        }
    }
}

/** The open call's turns; a server that does not send them gives its transcript's lines, with nobody named. */
internal fun CallsController.CallTranscript.said(): List<CallTurn> =
    turns.ifEmpty { text.orEmpty().lines().map { it.trim() }.filter { it.isNotEmpty() }.map { CallTurn(text = it) } }

private val MineShape = RoundedCornerShape(topStart = 20.dp, topEnd = 20.dp, bottomStart = 20.dp, bottomEnd = 6.dp)
private val TheirsShape = RoundedCornerShape(topStart = 20.dp, topEnd = 20.dp, bottomStart = 6.dp, bottomEnd = 20.dp)

/** One turn of a named conversation; [turnTaken] when the side before it was the other one (a little more air). */
@Composable
internal fun CallBubble(line: ChatLine, turnTaken: Boolean) {
    val c = MaterialTheme.colorScheme
    val hues = LocalHues.current
    if (line.side == ChatSide.NOTE) {
        Text(
            line.text, style = MaterialTheme.typography.bodyMedium.content(), color = c.onSurfaceVariant, textAlign = TextAlign.Center,
            modifier = Modifier.fillMaxWidth().padding(vertical = 10.dp, horizontal = 24.dp)
        )
        return
    }
    val mine = line.side == ChatSide.ME
    val edge = if (mine) Alignment.CenterEnd else Alignment.CenterStart
    Box(Modifier.fillMaxWidth().padding(top = if (turnTaken) 10.dp else 6.dp), contentAlignment = edge) {
        Box(Modifier.fillMaxWidth(0.84f), contentAlignment = edge) {
            Column(
                Modifier.widthIn(max = 560.dp).clip(if (mine) MineShape else TheirsShape)
                    .background(if (mine) c.primaryContainer else c.surfaceContainerLow)
                    .semantics { if (line.name == null) contentDescription = line.speaker }
                    .padding(horizontal = 16.dp, vertical = 10.dp),
                horizontalAlignment = if (isRtlText(line.text)) Alignment.End else Alignment.Start
            ) {
                line.name?.let {
                    Text(
                        it, style = MaterialTheme.typography.labelLarge.content(),
                        color = if (line.ownHue) hues.text(hues.forName(it)) else c.onSurfaceVariant,
                        modifier = Modifier.padding(bottom = 2.dp)
                    )
                }
                Words(line.text, if (mine) c.onPrimaryContainer else c.onSurface)
            }
        }
    }
}

/** Words nobody is named for (a call from before the voices were told apart), as plain paragraphs. */
@Composable
internal fun CallWords(text: String) {
    Box(Modifier.fillMaxWidth().padding(vertical = 6.dp), contentAlignment = if (isRtlText(text)) Alignment.CenterEnd else Alignment.CenterStart) {
        Words(text, MaterialTheme.colorScheme.onSurface)
    }
}

/** Selectable, in the text's own direction and on its own side. */
@Composable
private fun Words(text: String, color: androidx.compose.ui.graphics.Color) {
    SelectionContainer {
        Text(
            text, style = MaterialTheme.typography.bodyLarge.content(), color = color,
            textAlign = if (isRtlText(text)) TextAlign.Right else TextAlign.Left
        )
    }
}

/** Over an old call's words: listen again and say who said what. */
@Composable
internal fun NameVoicesOffer(onName: () -> Unit) {
    Column(Modifier.fillMaxWidth().padding(bottom = 8.dp)) {
        Text(
            "This call is from before Dana told the voices apart.",
            style = MaterialTheme.typography.bodyMedium, color = MaterialTheme.colorScheme.onSurfaceVariant
        )
        FilledTonalButton(onClick = onName, modifier = Modifier.padding(top = 8.dp)) { Text("Show who said what") }
    }
}
