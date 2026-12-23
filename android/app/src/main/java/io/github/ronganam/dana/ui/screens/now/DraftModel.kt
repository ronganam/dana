package io.github.ronganam.dana.ui.screens.now

import io.github.ronganam.dana.data.models.NowBlock

/*
 * Pure rules of an answer Dana prepared (server docs/now.md, the `draft`
 * block): which text the field shows, what the user typed in each option, and
 * when Send works. Tested in DraftModelTest; the state is kept by
 * DraftsController, so typing survives polling, a rotation and a fold.
 */

enum class DraftBusy { SENDING, WRITING }

/** One line under the field: what the server or the connection said. [failed] in the error colour. */
data class DraftNote(val text: String, val failed: Boolean)

/**
 * What the user did with one prepared answer (by its loop): the option they
 * [chosen] and what they typed in each ([texts], by option index). [block] is
 * the block those belong to: while there is typing or a request, a newer one
 * from the server waits (the server refuses a text that no longer fits).
 * [stale]: the blocks [block] replaced, which a late answer may still carry.
 */
data class DraftEdit(
    val block: NowBlock.Draft? = null,
    val stale: Set<String?> = emptySet(),
    val chosen: Int = 0,
    val texts: Map<Int, String> = emptyMap(),
    val busy: DraftBusy? = null,
    val note: DraftNote? = null
)

object DraftModel {

    /** The block to show: the one being worked on, else what the server sent. */
    fun block(served: NowBlock.Draft, edit: DraftEdit?): NowBlock.Draft =
        edit?.block?.takeIf { edit.texts.isNotEmpty() || edit.busy != null || served.madeAt in edit.stale } ?: served

    fun chosen(served: NowBlock.Draft, edit: DraftEdit?): Int = (edit?.chosen ?: 0).coerceIn(block(served, edit).options.indices)

    /** What the field holds, and what Send sends. */
    fun text(served: NowBlock.Draft, edit: DraftEdit?): String {
        val i = chosen(served, edit)
        return edit?.texts?.get(i) ?: block(served, edit).options[i].text
    }

    fun canSend(served: NowBlock.Draft, edit: DraftEdit?): Boolean = edit?.busy == null && text(served, edit).isNotBlank()

    fun typed(served: NowBlock.Draft, edit: DraftEdit?, text: String): DraftEdit {
        val i = chosen(served, edit)
        val b = block(served, edit)
        val texts = edit?.texts.orEmpty().let { if (text == b.options[i].text) it - i else it + (i to text) }
        return (edit ?: DraftEdit()).copy(block = b, chosen = i, texts = texts, note = null)
    }

    /** The other option; what was typed in this one stays with it. */
    fun chose(served: NowBlock.Draft, edit: DraftEdit?, index: Int): DraftEdit =
        (edit ?: DraftEdit()).copy(block = block(served, edit), chosen = index, note = null)

    fun started(served: NowBlock.Draft, edit: DraftEdit?, busy: DraftBusy): DraftEdit =
        (edit ?: DraftEdit()).copy(block = block(served, edit), busy = busy, note = null)

    /** It didn't work: everything typed is still there. */
    fun stopped(edit: DraftEdit?, note: DraftNote): DraftEdit = (edit ?: DraftEdit()).copy(busy = null, note = note)

    /** A new block took the place of what was shown ("Write another", or they wrote more). */
    fun replaced(served: NowBlock.Draft, edit: DraftEdit?, new: NowBlock.Draft, note: DraftNote? = null): DraftEdit =
        DraftEdit(block = new, stale = edit?.stale.orEmpty() + served.madeAt + block(served, edit).madeAt, note = note)

    /** Of several prepared answers one is open: the one the user [picked] or typed in, else the first. */
    fun openOne(drafts: List<NowBlock.Draft>, picked: String?, edit: (String) -> DraftEdit?): String? =
        picked?.takeIf { id -> drafts.any { it.loopId == id } }
            ?: (drafts.firstOrNull { edit(it.loopId)?.texts?.isNotEmpty() == true } ?: drafts.firstOrNull())?.loopId

    // --- Words ---------------------------------------------------------------------------

    fun toWords(b: NowBlock.Draft): String = listOf("To ${b.to}", b.app).filter { it.isNotBlank() && it != "To " }.joinToString(" · ")

    /** The option's name on the switch. */
    fun optionWords(b: NowBlock.Draft, index: Int): String = b.options[index].label.ifBlank { "Answer ${index + 1}" }

    // What a screen reader says for the block's controls: each on its own, without the lines above it.

    fun sendLabel(b: NowBlock.Draft): String =
        listOfNotNull("Send", b.to.takeIf(String::isNotBlank)?.let { "to $it" }, b.app.takeIf(String::isNotBlank)?.let { "on $it" }).joinToString(" ")

    fun anotherLabel(b: NowBlock.Draft): String = if (b.to.isBlank()) "Write another answer" else "Write another answer to ${b.to}"

    fun optionLabel(b: NowBlock.Draft, index: Int): String =
        "Answer ${index + 1} of ${b.options.size}" + b.options[index].label.takeIf(String::isNotBlank)?.let { ": $it" }.orEmpty()

    fun missingWords(b: NowBlock.Draft): String? = b.missing.takeIf { it.isNotEmpty() }?.let { "You need to add: ${it.joinToString(", ")}" }

    /** A folded one (a card with several). */
    fun foldedWords(b: NowBlock.Draft): String = if (b.to.isBlank()) "Show the answer" else "Show the answer to ${b.to}"
}
