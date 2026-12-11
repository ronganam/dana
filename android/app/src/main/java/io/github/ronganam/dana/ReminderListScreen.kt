package io.github.ronganam.dana

import androidx.activity.compose.BackHandler
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxHeight
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.safeContentPadding
import androidx.compose.foundation.layout.widthIn
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.itemsIndexed
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.outlined.Snooze
import androidx.compose.material3.Button
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.res.pluralStringResource
import androidx.compose.ui.unit.dp
import io.github.ronganam.dana.data.models.Task
import io.github.ronganam.dana.ui.components.MetaLabel
import io.github.ronganam.dana.ui.components.circuit.groupItemShape
import io.github.ronganam.dana.ui.screens.reminders.ReminderItem

/*
 * The reminder screen for whatever rings now ([ReminderActivity]): one
 * reminder is the alarm screen ([ReminderScreen]); several are a list, each
 * row done or snoozed on its own, with one snooze for all that is left.
 */

/** The snooze picker's subject in a list: every reminder left. */
private const val ALL = "\u0000all"

/**
 * What [ReminderActivity] shows for [reminders]. One: [ReminderScreen], as it
 * always was. Several (and from then on, until the screen closes):
 * [ReminderListScreen], whose rows and "Snooze all" open the same snooze
 * picker for one reminder or for all of them.
 *
 * [onQuiet]: the user started handling the list (the alarm stops).
 * [onDismiss] gets true from the list (its reminders stay in the shade).
 */
@Composable
fun RingingRemindersScreen(
    reminders: List<RingingReminder>,
    onComplete: (taskId: String) -> Unit,
    onSnooze: (taskIds: List<String>, MenuNode.Leaf) -> Unit,
    onDismiss: (keep: Boolean) -> Unit,
    onQuiet: () -> Unit,
    onInteractionStateChanged: (Boolean) -> Unit
) {
    // Once a list, it stays one: the layout never changes under the finger as rows leave.
    var wasSeveral by rememberSaveable { mutableStateOf(false) }
    LaunchedEffect(reminders.size) { if (reminders.size > 1) wasSeveral = true }
    val several = wasSeveral || reminders.size > 1
    // The snooze picker's subject: a task id, [ALL], or none (the list).
    var picking by rememberSaveable { mutableStateOf<String?>(null) }
    val picked = reminders.firstOrNull { it.taskId == picking }
    val only = reminders.singleOrNull()

    when {
        reminders.isEmpty() -> Box(Modifier.fillMaxSize().background(MaterialTheme.colorScheme.background))
        !several && only != null -> ReminderScreen(
            taskTitle = only.taskTitle,
            priority = only.priority,
            triggerType = only.triggerType,
            onComplete = { onComplete(only.taskId) },
            onSnoozeSelected = { onSnooze(listOf(only.taskId), it) },
            onDismiss = { onDismiss(false) },
            onInteractionStateChanged = onInteractionStateChanged
        )
        picked != null -> {
            BackHandler { picking = null }
            ReminderScreen(
                taskTitle = picked.taskTitle,
                priority = picked.priority,
                triggerType = picked.triggerType,
                onComplete = { picking = null; onComplete(picked.taskId) },
                onSnoozeSelected = { picking = null; onSnooze(listOf(picked.taskId), it) },
                onDismiss = { picking = null },
                onInteractionStateChanged = {},
                dismissLabel = "Back"
            )
        }
        picking == ALL -> {
            BackHandler { picking = null }
            SnoozeDialScreen(
                kicker = "Snooze all",
                priority = null,
                title = pluralStringResource(R.plurals.reminders_ringing, reminders.size, reminders.size),
                onComplete = null,
                onSnoozeSelected = { leaf -> picking = null; onSnooze(reminders.map { it.taskId }, leaf) },
                dismissLabel = "Back",
                onDismiss = { picking = null },
                onInteractionStateChanged = {}
            )
        }
        else -> ReminderListScreen(
            reminders = reminders,
            onComplete = { onQuiet(); onComplete(it) },
            onSnooze = { onQuiet(); picking = it },
            onSnoozeAll = { onQuiet(); picking = ALL },
            onDismiss = { onDismiss(true) }
        )
    }
}

/**
 * Several reminders that ring together: how many, then every one as a
 * Reminders row ([ReminderItem]: the ring completes it with the list's
 * motion, the title in its own direction, why it rang under it) with its own
 * snooze at the end; the list scrolls when it is long. Under it the one filled
 * action, the snooze for everything left, and Dismiss.
 */
@Composable
fun ReminderListScreen(
    reminders: List<RingingReminder>,
    onComplete: (taskId: String) -> Unit,
    onSnooze: (taskId: String) -> Unit,
    onSnoozeAll: () -> Unit,
    onDismiss: () -> Unit
) {
    val now = remember { java.time.LocalTime.now() }
    Box(Modifier.fillMaxSize().background(MaterialTheme.colorScheme.background)) {
        Column(
            Modifier
                .align(Alignment.TopCenter)
                .fillMaxHeight()
                .widthIn(max = 600.dp)
                .fillMaxWidth()
                .safeContentPadding()
                .padding(horizontal = 16.dp, vertical = 16.dp)
        ) {
            Column(Modifier.padding(horizontal = 8.dp)) {
                MetaLabel("Now · ${"%02d:%02d".format(now.hour, now.minute)}", color = MaterialTheme.colorScheme.primary)
                Spacer(Modifier.height(8.dp))
                Text(
                    pluralStringResource(R.plurals.reminders_ringing, reminders.size, reminders.size),
                    style = MaterialTheme.typography.headlineLarge,
                    color = MaterialTheme.colorScheme.onBackground
                )
            }
            Spacer(Modifier.height(20.dp))
            LazyColumn(Modifier.weight(1f).fillMaxWidth()) {
                itemsIndexed(reminders, key = { _, r -> r.taskId }) { i, r ->
                    ReminderItem(
                        task = Task(id = r.taskId, title = r.taskTitle, priority = r.priority),
                        line = r.text?.takeIf { it.isNotBlank() } ?: triggerWords(r.triggerType),
                        late = false,
                        onOpen = { onSnooze(r.taskId) },
                        onComplete = { onComplete(r.taskId) },
                        shape = groupItemShape(i, reminders.size),
                        titleLines = 2,
                        trailing = {
                            IconButton(onClick = { onSnooze(r.taskId) }) {
                                Icon(Icons.Outlined.Snooze, contentDescription = "Snooze", tint = MaterialTheme.colorScheme.onSurfaceVariant)
                            }
                        },
                        modifier = Modifier.padding(top = if (i == 0) 0.dp else 2.dp).animateItem()
                    )
                }
            }
            Spacer(Modifier.height(16.dp))
            Button(onClick = onSnoozeAll, modifier = Modifier.fillMaxWidth().height(56.dp)) {
                Icon(Icons.Outlined.Snooze, contentDescription = null, modifier = Modifier.padding(end = 8.dp))
                Text(if (reminders.size > 1) "Snooze all" else "Snooze", style = MaterialTheme.typography.titleMedium)
            }
            Spacer(Modifier.height(4.dp))
            TextButton(onClick = onDismiss, modifier = Modifier.fillMaxWidth().heightIn(min = 48.dp)) {
                Text("Dismiss", color = MaterialTheme.colorScheme.onSurfaceVariant)
            }
        }
    }
}
