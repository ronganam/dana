package io.github.ronganam.dana.ui.screens.jobs

import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.outlined.WorkOutline
import androidx.compose.runtime.Composable
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import io.github.ronganam.dana.data.jobs.JobCard
import io.github.ronganam.dana.data.jobs.JobChip
import io.github.ronganam.dana.data.jobs.JobTone
import io.github.ronganam.dana.data.jobs.closedLine
import io.github.ronganam.dana.ui.components.StatusPill
import io.github.ronganam.dana.ui.screens.watching.PlaceRow
import io.github.ronganam.dana.ui.theme.Hue
import io.github.ronganam.dana.ui.theme.circuitColors
import io.github.ronganam.dana.ui.theme.hues

/** A job's glyph (a briefcase), the same on every row. */
val JobGlyph = Icons.Outlined.WorkOutline

/**
 * The colour a chip's tone wears: needs you warm (the only warm), working
 * the accent (Dana is on it now), waiting neutral, on track sky, done sage,
 * stopped muted. The words are always the server's.
 */
@Composable
fun toneColor(tone: JobTone): Color {
    val c = circuitColors
    return when (tone) {
        JobTone.NEEDS -> c.warm
        JobTone.WORKING -> c.accent
        JobTone.WAITING -> c.inkSoft
        JobTone.OK -> hues.of(Hue.SKY)
        JobTone.DONE -> hues.of(Hue.SAGE)
        JobTone.STOPPED, JobTone.OTHER -> c.mute
    }
}

/** The job's chip as the server sends it: its label, its tone's colour. Nothing when it has no label. */
@Composable
fun JobChipView(chip: JobChip, modifier: Modifier = Modifier) {
    if (chip.label.isNotBlank()) StatusPill(chip.label, toneColor(chip.kind), modifier)
}

/**
 * One job as a row (the list, Now's "Dana is on it"): the briefcase in a
 * tonal circle (warm when it needs you), the title on the interface's left
 * edge, the state line (one line; a closed job: what came of it · when) and
 * the chip at the end.
 */
@Composable
fun JobRow(card: JobCard, selected: Boolean = false, onClick: () -> Unit) {
    val c = circuitColors
    val needs = card.chip.kind == JobTone.NEEDS
    val closed = card.isClosed
    PlaceRow(
        title = card.title.ifBlank { "Job" },
        supporting = when {
            closed -> io.github.ronganam.dana.ui.screens.common.isolatedParts(listOf(closedLine(card), card.closedLabel).filter { it.isNotBlank() }.joinToString(" · "))
            else -> card.state
        }.ifBlank { null },
        selected = selected,
        titleColor = if (closed) c.inkSoft else c.ink,
        leading = { JobLead(needs = needs, quiet = closed) },
        trailing = { JobChipView(card.chip) },
        onClick = onClick,
    )
}

/** A job row's lead: the briefcase in a 40dp tonal circle, warm when it needs you, muted once closed. */
@Composable
fun JobLead(needs: Boolean, quiet: Boolean = false) {
    val c = circuitColors
    if (quiet) io.github.ronganam.dana.ui.screens.watching.ToneIcon(JobGlyph, Hue.SKY, quiet = true)
    else io.github.ronganam.dana.ui.screens.now.IconCircle(JobGlyph, if (needs) c.warm else c.accent)
}
