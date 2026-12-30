package io.github.ronganam.dana.ui.screens.now

import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.interaction.MutableInteractionSource
import androidx.compose.foundation.interaction.collectIsFocusedAsState
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ExperimentalLayoutApi
import androidx.compose.foundation.layout.FlowRow
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.offset
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.selection.selectable
import androidx.compose.foundation.selection.selectableGroup
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.BasicTextField
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.RadioButton
import androidx.compose.material3.SegmentedButton
import androidx.compose.material3.SegmentedButtonDefaults
import androidx.compose.material3.SingleChoiceSegmentedButtonRow
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.remember
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.SolidColor
import androidx.compose.ui.semantics.LiveRegionMode
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.liveRegion
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.KeyboardCapitalization
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.text.style.TextDirection
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import io.github.ronganam.dana.data.models.NowBlock
import io.github.ronganam.dana.ui.components.isolate
import io.github.ronganam.dana.ui.screens.common.isolatedParts
import io.github.ronganam.dana.ui.theme.circuitColors

/** What a prepared answer's block does (`DraftsController`); [edit] is read while composing. */
class DraftHandlers(
    val edit: (key: String) -> DraftEdit? = { null },
    val type: (cardId: String, NowBlock.Draft, String) -> Unit = { _, _, _ -> },
    val choose: (cardId: String, NowBlock.Draft, Int) -> Unit = { _, _, _ -> },
    val send: (cardId: String, NowBlock.Draft) -> Unit = { _, _ -> },
    val another: (cardId: String, NowBlock.Draft) -> Unit = { _, _ -> },
    /** The chat about the question, where Dana looks for what is missing. */
    val find: (NowBlock.Draft) -> Unit = {},
    /** The filled button's words when it isn't "Send" ("Copy and open Slack"). */
    val sendWords: String? = null
) {
    /** The same with another way to send. */
    fun sending(words: String? = null, send: (cardId: String, NowBlock.Draft) -> Unit) = DraftHandlers(edit, type, choose, send, another, find, words)
}

/**
 * An answer Dana prepared, in the words that will go out: to whom and in
 * which app, the switch between two answers, the whole text in a field the
 * user edits (it grows, then scrolls), what the user has that day, what is
 * still missing, then Send, "Write another" and "Ask Dana to find it". [open] false (a card with several): one line that opens it.
 * [addressed] false: it stands under the name of who gets it, so "To …" is not said again.
 */
@OptIn(ExperimentalLayoutApi::class)
@Composable
fun DraftBlock(cardId: String, served: NowBlock.Draft, handlers: DraftHandlers, open: Boolean, onOpen: () -> Unit, modifier: Modifier = Modifier, addressed: Boolean = true) {
    val c = circuitColors
    val edit = handlers.edit(served.key)
    val block = DraftModel.block(served, edit)
    // The button's own padding goes outside the text edge, so its words line up with the other lines.
    if (!open) Box(modifier.offset(x = (-12).dp)) { TextAction(isolatedParts(DraftModel.foldedWords(block)), c.accent, onClick = onOpen) }
    else Column(modifier.fillMaxWidth().padding(top = 8.dp, bottom = 8.dp)) {
        val busy = edit?.busy
        val chosen = DraftModel.chosen(served, edit)
        if (addressed) Text(
            isolatedParts(DraftModel.toWords(block)),
            style = MaterialTheme.typography.bodyMedium.copy(fontWeight = FontWeight.Medium), color = c.ink,
            modifier = Modifier.fillMaxWidth().padding(bottom = 8.dp)
        )
        if (block.options.size > 1) AnswerSwitch(
            block.options.indices.map { DraftModel.optionWords(block, it) }, chosen, enabled = busy == null, spoken = { DraftModel.optionLabel(block, it) }
        ) { handlers.choose(cardId, served, it) }
        ReplyField(
            DraftModel.text(served, edit), spoken = "Your answer to ${isolate(block.to)}", placeholder = "Write your answer", enabled = busy == null
        ) { handlers.type(cardId, served, it) }
        if (block.note.isNotBlank()) Text(
            block.note, style = MaterialTheme.typography.bodyMedium.copy(textDirection = TextDirection.Content), color = c.inkSoft,
            modifier = Modifier.fillMaxWidth().padding(top = 8.dp)
        )
        DraftModel.missingWords(block)?.let {
            Text(
                it, style = MaterialTheme.typography.bodyMedium, color = c.ink,
                modifier = Modifier.fillMaxWidth().padding(top = 8.dp)
            )
        }
        edit?.note?.let { n ->
            Text(
                n.text, style = MaterialTheme.typography.bodyMedium, color = if (n.failed) MaterialTheme.colorScheme.error else c.ink,
                modifier = Modifier.fillMaxWidth().padding(top = 8.dp).semantics { liveRegion = LiveRegionMode.Polite }
            )
        }
        FlowRow(
            Modifier.fillMaxWidth().padding(top = 12.dp), horizontalArrangement = Arrangement.spacedBy(4.dp), itemVerticalAlignment = Alignment.CenterVertically
        ) {
            // While it works the button's own words say so.
            FilledAction(
                if (busy == DraftBusy.SENDING) "Sending…" else handlers.sendWords ?: "Send", enabled = DraftModel.canSend(served, edit),
                spoken = DraftModel.sendLabel(block).takeIf { busy != DraftBusy.SENDING && handlers.sendWords == null }
            ) { handlers.send(cardId, served) }
            TextAction(
                if (busy == DraftBusy.WRITING) "Writing another…" else "Write another", c.accent, enabled = busy == null,
                spoken = DraftModel.anotherLabel(block).takeIf { busy != DraftBusy.WRITING }
            ) { handlers.another(cardId, served) }
            if (block.missing.isNotEmpty()) TextAction("Ask Dana to find it", c.accent, enabled = busy == null) { handlers.find(block) }
        }
    }
}

/** The switch between two answers: side by side; with large text one under the other, each name whole. */
@Composable
internal fun AnswerSwitch(names: List<String>, chosen: Int, enabled: Boolean, spoken: (Int) -> String = { "${it + 1} of ${names.size}: ${names[it]}" }, onChoose: (Int) -> Unit) {
    if (largeText()) Column(Modifier.fillMaxWidth().padding(bottom = 8.dp).selectableGroup()) {
        names.forEachIndexed { i, name ->
            Row(
                Modifier.fillMaxWidth().heightIn(min = 48.dp).clip(RoundedCornerShape(12.dp))
                    .selectable(selected = i == chosen, enabled = enabled, role = Role.RadioButton) { onChoose(i) }
                    .semantics { contentDescription = spoken(i) },
                verticalAlignment = Alignment.CenterVertically
            ) {
                RadioButton(selected = i == chosen, onClick = null, enabled = enabled, modifier = Modifier.padding(end = 12.dp))
                Text(
                    name, color = circuitColors.ink, modifier = Modifier.weight(1f),
                    style = MaterialTheme.typography.bodyLarge.copy(textDirection = TextDirection.Content)
                )
            }
        }
    }
    else SingleChoiceSegmentedButtonRow(Modifier.fillMaxWidth().padding(bottom = 8.dp)) {
        names.forEachIndexed { i, name ->
            SegmentedButton(
                selected = i == chosen, onClick = { onChoose(i) }, enabled = enabled,
                shape = SegmentedButtonDefaults.itemShape(i, names.size),
                modifier = Modifier.heightIn(min = 48.dp).semantics { contentDescription = spoken(i) },
                label = {
                    Text(
                        name, maxLines = 1, overflow = TextOverflow.Ellipsis,
                        style = MaterialTheme.typography.labelLarge.copy(textDirection = TextDirection.Content)
                    )
                }
            )
        }
    }
}

/** The message a prepared answer is to, whole, in its own direction. */
@Composable
fun TheirWords(text: String, modifier: Modifier = Modifier) {
    Text(
        "‘$text’", style = MaterialTheme.typography.bodyMedium.copy(textDirection = TextDirection.Content, textAlign = TextAlign.Start),
        color = circuitColors.inkSoft, modifier = modifier.fillMaxWidth()
    )
}

/** The text that goes out: in its own direction, as tall as it is up to twelve lines, then it scrolls. */
@Composable
internal fun ReplyField(
    text: String, spoken: String, placeholder: String, enabled: Boolean, onFocus: (Boolean) -> Unit = {}, onChange: (String) -> Unit
) {
    val c = circuitColors
    val source = remember { MutableInteractionSource() }
    val focused by source.collectIsFocusedAsState()
    LaunchedEffect(focused) { onFocus(focused) }
    val shape = RoundedCornerShape(16.dp)
    BasicTextField(
        value = text,
        onValueChange = onChange,
        enabled = enabled,
        textStyle = MaterialTheme.typography.bodyLarge.copy(color = if (enabled) c.ink else c.inkSoft, textDirection = TextDirection.Content),
        cursorBrush = SolidColor(c.accent),
        minLines = 2,
        maxLines = 12,
        interactionSource = source,
        keyboardOptions = KeyboardOptions(capitalization = KeyboardCapitalization.Sentences),
        modifier = Modifier.fillMaxWidth().semantics { contentDescription = spoken },
        decorationBox = { inner ->
            Box(
                Modifier.fillMaxWidth().heightIn(min = 56.dp).clip(shape).background(MaterialTheme.colorScheme.surfaceContainerHighest)
                    .border(1.dp, if (focused) c.accent else MaterialTheme.colorScheme.outline, shape).padding(horizontal = 16.dp, vertical = 12.dp)
            ) {
                if (text.isEmpty()) Text(placeholder, style = MaterialTheme.typography.bodyLarge, color = c.inkSoft)
                // The field fills its box, so Hebrew starts at the right.
                Box(Modifier.fillMaxWidth(), propagateMinConstraints = true) { inner() }
            }
        }
    )
}
