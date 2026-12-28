"""Sample ideas for the demo household (core/demo.py). Made up; nothing is read, asked or sent."""

import datetime
from typing import Any, Dict, List

from core import approval_text
from core.addons import DemoContext
from core.users import User
from addons.looks import store


def _step(user: User, label: str, tool: str, args: Dict[str, Any], text: str = "", yes: str = "") -> Dict[str, Any]:
    card = approval_text.describe(tool, args, user)
    card["facts"] = [f for f in card.get("facts") or [] if f[0] != "Chat"]  # the demo's people have no chats to pin
    return {"label": label, "button": yes or label, "calls": [{"tool": tool, "args": args, "text": text, "sends": bool(text),
                                                              "card": {k: card.get(k) for k in ("title", "body_label", "body", "facts", "yes")}}]}


def samples(user: User, now: datetime.datetime) -> List[Dict[str, Any]]:
    friday = (now + datetime.timedelta(days=3)).replace(hour=19, minute=30, second=0, microsecond=0)
    return [
        {"key": "chat:gal:dinner", "kind": "reply", "title": "Tell Gal Friday works at 19:30",
         "why": "Gal asked about dinner this morning. Your Friday is free after the dentist, which ends at 18:00.",
         "sources": ["WhatsApp", "Google Calendar"], "page": "", "by": now + datetime.timedelta(hours=6), "until": None,
         "steps": [_step(user, "Yes", "send_whatsapp_message", {"chat_id": "Gal", "text": "Friday works, 19:30 at yours?"}, "text", "Send"),
                   _step(user, "Another day", "send_whatsapp_message", {"chat_id": "Gal", "text": "Friday is hard for me. Saturday evening?"}, "text", "Send")]},
        {"key": "mail:warranty", "kind": "money", "title": "Claim the lamp's warranty before it ends",
         "why": "It ends in 4 days. You put the reminder off six times; the form needs the order number, which is in the mail from March.",
         "sources": ["Gmail", "Tasks"], "by": now + datetime.timedelta(days=4), "until": None, "steps": [],
         "page": "**Bright Lamps, desk lamp**\n\n- Order: BL-20418\n- Bought: 12 March\n- What is wrong: the switch\n\nThe form asks for these three and a photo of the switch."},
        {"key": "task:framing", "kind": "remind", "title": "Take the picture to be framed on Thursday",
         "why": "The shop is next to your dentist and open until 19:00.", "sources": ["Tasks", "Google Calendar"], "page": "", "by": None, "until": None,
         "steps": [_step(user, "Remind me then", "add_task", {"title": "Take the picture to be framed", "due_date": friday.date().isoformat()})]},
    ]


def fill(user: User, ctx: DemoContext) -> int:
    look_id = store.start(user, store.MIDDAY, ctx.ago(hours=5))
    made = [store.add_idea(user, look_id, i) for i in samples(user, ctx.now)]
    store.end(user, look_id, "done", note="I read 14 new messages and 6 mails. Three things are worth doing today.",
              reads=[{"title": "WhatsApp", "new": 14, "open": 2, "opened": 3}, {"title": "Gmail", "new": 6, "open": 0, "opened": 2},
                     {"title": "Google Calendar", "new": 0, "open": 5, "opened": 1}],
              held=[{"title": "Answer the parents' group", "why": "Somebody answered already"}])
    return len(made)
