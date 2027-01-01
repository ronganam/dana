"""The ``tasks`` addon (Tasks)."""

from core.addons import Addon, LlmJob, Nav, Page, PromptPart, Need, SayKind, Touches
from addons.tasks import groups
from addons.tasks.event_types import TASK_EVENTS

# Connecting it gives the user the default task lists.
addon = Addon(
    "tasks", modules=("news",), order=20, default_on=True,
    web=(Page("tasks", panel="tasks.js", style="tasks.css", nav=Nav("Reminders", icon="check-square", order=5)),), llm_jobs={"task_emoji": LlmJob("fast", "Task emoji"), "task_group": LlmJob("fast", "Task grouping"), "task_match": LlmJob("fast", "New things vs your reminders", background=True)}, title="Tasks", icon="list-checks",
    needs=(Need("app", "Dana's phone app", "Reminders when you arrive at a place, leave it, get in the car or wake up", optional=True),
           Need("addon", "phone", "Reminders as notifications on your phone", optional=True)),
    touches=Touches(reads=("money", "people", "phone", "whatsapp")),
    description="Task lists, reminders and their triggers",
    features=("Tasks and lists, by chat or voice", "Reminders at a time, when you arrive somewhere or wake up"),
    examples=("Remind me tomorrow at 9 to call the bank", "What's on my list today?"), on_connect=groups.ensure_default_groups,
    events=TASK_EVENTS,
    # Its entry on the day's line is the task's own, with "Not done" (hooks.finished_today).
    says=(SayKind("marked_done", "Dana marked a reminder done", own_entry=True),
          SayKind("done_question", "A reminder looks done: is it?", level="now", needs=True, per_day=20, counted="“Done?” about reminders")),
    prompt_parts=(
        PromptPart("tools", "task list/todos", rank=30),
        PromptPart("undoable", "adding/completing/editing tasks", rank=10),
        PromptPart("done_examples", "'Moved the dentist to 9:00.'", rank=10),
        PromptPart("action_examples", "create a reminder", rank=30),
        PromptPart("routing_heading", "TASKS", rank=10),
        PromptPart("routing", "Use add_task for reminders and personal to-dos: a time_trigger for a time, location "
                   "for a place (arriving / leaving), car_trigger or wake_trigger for those moments. When the user "
                   "gives no time or moment, do not ask: add it without one and add_task picks the next natural "
                   "moment from their habits (getting home, leaving a place, this evening, waking up) and says which; "
                   "tell them in a few words so one word changes it. remind=false only for a plain list item they "
                   "say needs no reminder. ", rank=10),
        PromptPart("routing", "IMPORTANT: When you add a task, tell the user it was added as a 'task' or 'reminder' "
                   "or 'משימה' or 'תזכורת'. Never say 'added to your calendar' or 'ליומן' — tasks are NOT calendar "
                   "events. Say something like 'added as a reminder' or 'added to your task list' instead. ",
                   rank=40, needs=("calendar",)),
    ),
)
