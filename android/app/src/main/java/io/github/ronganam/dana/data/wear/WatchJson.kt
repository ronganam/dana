package io.github.ronganam.dana.data.wear

import io.github.ronganam.dana.data.models.Task
import io.github.ronganam.dana.protocol.WearTaskItem

/** Reminders as the shared [WearTaskItem] the watch reads. */
object WatchJson {
    /** A task as the watch shows it. */
    fun Task.forWatch(): WearTaskItem = WearTaskItem(
        id = id, title = title, description = description, priority = priority, dueDate = dueDate,
        status = status, groupName = groupName, groupEmoji = groupEmoji
    )
}
