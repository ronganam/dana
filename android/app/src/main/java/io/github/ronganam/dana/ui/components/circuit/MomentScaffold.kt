package io.github.ronganam.dana.ui.components.circuit

import androidx.activity.compose.BackHandler
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.BoxWithConstraints
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ColumnScope
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.RowScope
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.WindowInsets
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.safeDrawing
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.widthIn
import androidx.compose.foundation.layout.windowInsetsPadding
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.outlined.Close
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.semantics.heading
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextDirection
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import io.github.ronganam.dana.ui.theme.DanaSans
import io.github.ronganam.dana.ui.theme.circuitColors

/**
 * How a moment lays itself out: [wide] = two columns (the inner screen, ≥ 700dp
 * of window width), else one column (the cover screen, a phone).
 */
data class MomentLayout(val wide: Boolean, val width: Dp, val gutter: Dp)

/** From this window width up a moment uses two columns (the Fold's inner screen in either orientation). */
val MOMENT_TWO_COLUMNS = 700.dp

/**
 * A "moment": a page drawn over the whole shell, no rail, no bottom bar, no
 * pane chrome (the Morning page, the weekly review). The canvas runs edge to
 * edge; a slim top row holds the ✕ (48dp, "Close [title]") at the start and at
 * most two [actions] at the end; Back closes it too. The content gets the
 * [MomentLayout] to pick one column or two. [bottomBar] (the cover's sticky
 * action) sits under the content, above the system bar.
 */
@Composable
fun MomentScaffold(
    title: String,
    onClose: () -> Unit,
    modifier: Modifier = Modifier,
    actions: (@Composable RowScope.() -> Unit)? = null,
    bottomBar: (@Composable (MomentLayout) -> Unit)? = null,
    content: @Composable (MomentLayout) -> Unit
) {
    val c = circuitColors
    BackHandler(onBack = onClose)
    BoxWithConstraints(
        modifier
            .fillMaxSize()
            .background(MaterialTheme.colorScheme.background)
            .windowInsetsPadding(WindowInsets.safeDrawing)
    ) {
        val wide = maxWidth >= MOMENT_TWO_COLUMNS
        val layout = MomentLayout(wide, maxWidth, if (wide) 32.dp else 20.dp)
        Column(Modifier.fillMaxSize()) {
            Row(
                Modifier.fillMaxWidth().heightIn(min = 56.dp).padding(start = layout.gutter - 12.dp, end = layout.gutter - 12.dp),
                verticalAlignment = Alignment.CenterVertically
            ) {
                IconButton(onClick = onClose, modifier = Modifier.size(48.dp)) {
                    Icon(Icons.Outlined.Close, contentDescription = "Close $title", tint = c.ink)
                }
                Spacer(Modifier.weight(1f))
                if (actions != null) Row(verticalAlignment = Alignment.CenterVertically, content = actions)
            }
            Box(Modifier.weight(1f).fillMaxWidth()) { content(layout) }
            bottomBar?.invoke(layout)
        }
    }
}

/** A moment's display title (40sp): the greeting, "Your week", "Done". */
val MomentTitle = TextStyle(fontFamily = DanaSans, fontWeight = FontWeight.SemiBold, fontSize = 40.sp, lineHeight = 46.sp, letterSpacing = (-1).sp)

/** A moment's lead sentence (Dana's headline): 24sp, in its own direction. */
val MomentLead = TextStyle(
    fontFamily = DanaSans, fontWeight = FontWeight.Normal, fontSize = 24.sp, lineHeight = 32.sp, letterSpacing = (-0.2).sp,
    textDirection = TextDirection.Content
)

/** The display title and one supporting line under it (the date, the week). */
@Composable
fun MomentHeading(title: String, supporting: String?, modifier: Modifier = Modifier) {
    val c = circuitColors
    Column(modifier.fillMaxWidth()) {
        Text(title, style = MomentTitle, color = c.ink, modifier = Modifier.semantics { heading() })
        if (!supporting.isNullOrBlank()) Text(
            supporting,
            style = MaterialTheme.typography.bodyLarge.copy(textDirection = TextDirection.Content),
            color = c.inkSoft,
            modifier = Modifier.padding(top = 6.dp)
        )
    }
}

/**
 * One scrolling column of a moment, capped at a reading width ([maxWidth])
 * and padded by the layout's gutter; [bottom] keeps room under the last group.
 */
@Composable
fun MomentColumn(
    layout: MomentLayout,
    modifier: Modifier = Modifier,
    maxWidth: Dp = 680.dp,
    bottom: Dp = 32.dp,
    content: @Composable ColumnScope.() -> Unit
) {
    Box(modifier.fillMaxSize(), contentAlignment = Alignment.TopCenter) {
        Column(
            Modifier
                .fillMaxSize()
                .verticalScroll(rememberScrollState())
                .padding(PaddingValues(start = layout.gutter, end = layout.gutter, bottom = bottom)),
            horizontalAlignment = Alignment.CenterHorizontally
        ) {
            Column(Modifier.fillMaxWidth().widthIn(max = maxWidth), verticalArrangement = Arrangement.Top, content = content)
        }
    }
}
