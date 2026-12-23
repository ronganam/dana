"""What Dana noticed for the demo household (core/demo.py): made-up things of the demo's other add-ons that she told,
kept waiting, showed quietly or left out. Written as rows, so nothing is sent; matters add their own."""

import datetime
from typing import Optional, Tuple

from core import speak, speak_choices, speak_store
from core.addons import DemoContext
from core.speak_store import BRIEFING, DEADLINE, DROPPED, QUIET, SAID
from core.users import User
from addons.essentials.addon import addon

# (hours ago, kind, title, text, how Dana knows, link, state, reason, moment, answer)
SAYS: Tuple[Tuple[float, str, str, str, str, str, str, str, str, Optional[str]], ...] = (
    (3, "phone.loop_due", "Grandma Rose is waiting for the trip photos", "You said you'd send them tonight",
     "From your call with her", "/loops", SAID, "It could not wait", DEADLINE, None),
    (6, "money.price", "Music streaming costs more now", "$11.99 a month, it was $10.99",
     "From your card's last two charges", "/money", QUIET, speak.SHOWN, "", None),
    (27, "money.renewal", "The bike insurance renews in 12 days", "About $148, as last year",
     "It comes once a year, on the same day", "/money", SAID, "It was in your briefing", BRIEFING, "useful"),
    (30, "phone.call_suggestions", "Ideas from a call with Riley Brooks", "1 reminder to look at",
     "The call ended", "/calls", DROPPED, "It came too late to matter", "", None),
    (52, "money.card_bill", "The card bill is a little higher this month", "$412, usually about $380",
     "From what is on the card until now", "/money", SAID, speak.SAID_AT["evening"], "evening", "knew"),
)


@addon.demo
def demo_noticed(user: User, ctx: DemoContext) -> int:
    """Five things for the first demo user, and one kind that became quieter. Nothing for the others."""
    if ctx.index:
        return 0
    kinds = speak.kinds(user)
    rows = [s for s in SAYS if s[1] in kinds]
    with speak_store.write() as conn:
        for hours, kind, title, text, why, link, state, reason, moment, answer in rows:
            at = ctx.ago(hours=hours)
            say_id = speak_store.add(conn, user, kind=kind, key="demo", title=title, text=text, why=why, link=link, data={},
                                     message=None, state=state, reason=reason, moment=moment, by=None, until=None, now=at)
            if answer:
                later = speak_store.utc(at + datetime.timedelta(minutes=5))
                speak_store.set_answer(conn, user, say_id, answer, later, later)
        if "money.card_bill" in kinds:
            speak_store.set_level(conn, user, "money.card_bill", speak_choices.QUIET,
                                  "The last two told you nothing new", ctx.ago(hours=50))
    return len(rows)
