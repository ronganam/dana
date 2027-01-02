"""The ``phone`` addon (Phone)."""

from typing import Any, Mapping, Optional

from core.addons import Addon, Field, Fix, InvalidValue, PromptPart, LlmJob, Page, Nav, Need, SayKind, Touches, store as connections
from core.users import User
from addons.phone import draft_block
from addons.phone.config import PREPARE_ANSWERS
from addons.phone.event_types import PHONE_EVENTS

CALLS_GUIDE = (
    "When asked to retrieve details from past calls or voice memos:\n"
    "  1. If the user asks about 'recent calls' in general, use list_recent_calls first.\n"
    "  2. If the user asks about calls with a specific person (e.g. 'what did Mom say?'), "
    "use search_calls with just the person's name (e.g. 'אמא') or list_recent_calls to find calls from them.\n"
    "  3. If the user asks about a specific topic (e.g. 'what did they say about the fish?'), "
    "search_calls can combine person + topic as separate words (e.g. 'אמא דגים').\n"
    "  4. Once you have a call ID, use get_call_transcript to read the full transcript and answer specific questions. "
)


def check_values(user: User, given: Mapping[str, Any], credentials: Mapping[str, Any],
                 settings: Mapping[str, Any], by: Optional[User]) -> None:
    """Refuse a "Prepare answers" that is not true / false."""
    if not isinstance(settings.get(PREPARE_ANSWERS, True), bool):
        raise InvalidValue(PREPARE_ANSWERS, "Prepare answers is on (true) or off (false).")


def _changed(user: User) -> None:
    """Off, or without prepared answers: those that wait go."""
    conn = connections.get(user, "phone")
    if conn is None or conn.settings.get(PREPARE_ANSWERS) is False:
        draft_block.forget_all(user)


addon = Addon("phone", web=(Page("inbox", panel="inbox.js", style="inbox.css", nav=Nav("Messages", icon="messages-square", order=30, primary=True)),
                   Page("board", panel="board.js", style="board.css"),
                   Page("loops", panel="loops.js", style="loops.css"),
                   Page("calls", panel="calls.js", style="calls.css", nav=Nav("Calls", icon="phone", order=90))), order=70, default_on=True, modules=('calls.tools', 'notification_tools', 'news'), llm_jobs={"call_transcript": LlmJob("fast", "Call transcription", background=True), "call_speakers": LlmJob("fast", "Who said what in a call", background=True), "call_analysis": LlmJob("fast", "Call analysis", background=True), "notification_triage": LlmJob("fast", "Notification sorting", background=True), "notification_summary": LlmJob("fast", "Inbox summaries", background=True), "suggestion_match": LlmJob("fast", "Suggestion vs your tasks", background=True)}, title="Phone", icon="smartphone",
    needs=(Need("app", "Dana for Android on your phone, with notification access", "Sends your notifications and call recordings, gets Dana's push"),
           Need("hardware", "a phone or recorder app that saves call recordings to a folder", "Call transcripts and the tasks and events suggested from them", optional=True),
           Need("account", "a transcription model: an OpenAI or Gemini key, or your own Whisper server", "Transcribes call recordings (Claude does not hear audio)", optional=True),
           Need("app", "the ntfy app on your phone (UnifiedPush)", "Direct push to the phone, through ntfy.sh or your own ntfy server; without it events wait for the app's next check", optional=True),
           Need("account", "a Firebase project of your own (its service-account key, a server setting)", "Direct push through Firebase instead, only for an app you build with your own Firebase project", optional=True),
           Need("account", "a TypeSafe key (a server setting)", "Sorts notifications in the Inbox; without it they stay unsorted", optional=True)),
    settings=(Field(PREPARE_ANSWERS, "Prepare an answer to a question that waited 15 minutes, for the user to change and send themselves",
                    required=False, default=True, label="Prepare answers",
                    help="In your words, after looking for what it needs in what you connected (calendar, mail, chats, payments…). You tap Send; how many a day is in How Dana tells you. Needs the add-on How you write."),),
    validate=check_values,
    on_change=_changed,
    server_settings=(Field("typesafe_api_key", "TypeSafe's key: notifications in the Inbox are sorted by TypeSafe (without it, by the LLM)",
                           required=False, env="TYPESAFE_API_KEY", label="TypeSafe key", url="https://typesafe.ai",
                           help="From your TypeSafe account's API keys page"),
                     Field("fcm_service_account", "Firebase service-account key (JSON) for direct push to an app built with your own Firebase project",
                           required=False, env="FCM_SERVICE_ACCOUNT_JSON", label="Firebase service-account key (JSON)",
                           help="Firebase console → Project settings → Service accounts → Generate new private key; paste the file's text"),
                     Field("fcm_project_id", "The Firebase project id, when it is not the one in the service-account key",
                           required=False, env="FCM_PROJECT_ID", label="Firebase project id")),
    touches=Touches(hosts=("your phone's ntfy server (ntfy.sh by default)", "fcm.googleapis.com", "oauth2.googleapis.com", "api.typesafe.ai"), acts_outside=True,
                    reads=("calendar", "gmail", "homeassistant", "knowledge", "people", "tasks", "telegram_account", "whatsapp")),
    description="The Android phone: notifications Inbox, calls and suggestions, push",
                    features=("Your phone's notifications sorted in an Inbox, with summaries",
                              "Call recordings transcribed, with suggested tasks and events",
                              "Push notifications from Dana on your phone"),
                    reconnect_fix=Fix.screen("devices", "Open Devices"),
                    events=PHONE_EVENTS,
                    says=(SayKind("answer_ready", "Someone waits for your answer", level="now", per_day=10, counted="Prepared answers", needs=True),
                          SayKind("loop_due", "An answer, a call or a promise is due", level="now", needs=True),
                          SayKind("loop_done", "Something that waits looks done: is it?", level="now", needs=True, per_day=20, counted="“Done?” about what waits"),
                          SayKind("call_suggestions", "Suggestions from a call that ended", level="now", needs=True, per_day=20, counted="Suggestions from calls")),
                    prompt_parts=(
                        PromptPart("tools", "call/voice memo history", rank=60),
                        PromptPart("read_examples", "searching calls", rank=20),
                        PromptPart("id_examples", "phone numbers", rank=20),
                        PromptPart("undoable", "dismissing or snoozing notifications", rank=60),
                        PromptPart("guides", CALLS_GUIDE, rank=20),
                    ))
