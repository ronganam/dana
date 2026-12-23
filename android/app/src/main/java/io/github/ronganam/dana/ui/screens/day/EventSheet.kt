package io.github.ronganam.dana.ui.screens.day

import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.ModalBottomSheet
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.ui.Modifier
import androidx.compose.ui.semantics.heading
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.unit.dp
import io.github.ronganam.dana.ui.components.content
import io.github.ronganam.dana.ui.screens.common.LoadingLine
import io.github.ronganam.dana.ui.theme.circuitColors
import io.github.ronganam.dana.ui.viewmodels.OpenEvent
import java.time.LocalDate

/** A calendar event tapped on the day line: its name, when it is and where. */
@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun EventSheet(open: OpenEvent, today: LocalDate, onDismiss: () -> Unit) {
    val c = circuitColors
    ModalBottomSheet(onDismissRequest = onDismiss, containerColor = MaterialTheme.colorScheme.surfaceContainerLow) {
        Column(Modifier.fillMaxWidth().verticalScroll(rememberScrollState()).padding(start = 24.dp, end = 24.dp, bottom = 32.dp)) {
            val e = open.event
            Text(
                e?.title ?: open.title, style = MaterialTheme.typography.headlineSmall.content().copy(textAlign = TextAlign.Left), color = c.ink,
                modifier = Modifier.fillMaxWidth().semantics { heading() }
            )
            when {
                e != null -> {
                    DayModel.eventWhen(e, today)?.let { Detail("When", it) }
                    e.location?.let { Detail("Where", it) }
                }
                open.failed -> Text(
                    "Your calendar couldn't be read.", style = MaterialTheme.typography.bodyLarge, color = c.inkSoft, modifier = Modifier.padding(top = 16.dp)
                )
                else -> LoadingLine(Modifier.padding(top = 16.dp))
            }
        }
    }
}

@Composable
private fun Detail(label: String, value: String) {
    Column(Modifier.padding(top = 16.dp)) {
        Text(label, style = MaterialTheme.typography.bodyMedium, color = circuitColors.inkSoft)
        Text(value, style = MaterialTheme.typography.bodyLarge.content().copy(textAlign = TextAlign.Left), color = circuitColors.ink, modifier = Modifier.fillMaxWidth().padding(top = 2.dp))
    }
}
