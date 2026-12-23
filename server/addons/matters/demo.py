"""The matters add-on's sample data for the demo household (core/demo.py): made-up bookings, orders and bills in English
and Hebrew. What does not add up about them is found by the add-on's own checks; nothing is read, asked or sent."""

import datetime
from dataclasses import replace
from typing import Dict, List, NamedTuple, Optional

from core import speak_store
from core.addons import DemoContext
from core.speak_store import HELD, SAID
from core.users import User
from addons.matters import checks, store
from addons.matters.addon import addon
from addons.matters.checks import LATE, Seen
from addons.matters.closing import Proof
from addons.matters.moments import Moment
from addons.matters.prefilter import Incoming
from addons.matters.records import CONFIRMED, DELIVERED, ON_THE_WAY, Matter


class Sample(NamedTuple):
    """A matter told ``ago`` days ago by a message of ``source``. ``start`` / ``due``: days from now, ``at``: its hour."""
    type: str
    party: str
    evidence: str
    ago: float
    source: str = "gmail"
    status: str = CONFIRMED
    what: str = ""
    start: Optional[int] = None
    at: str = ""
    due: Optional[int] = None
    amount: Optional[int] = None
    reference: str = ""
    proof: str = ""


SAMPLES = (
    Sample("quote", "Juniper Plumbing", "Replacing the kitchen tap: $180 in total, parts included", 12, amount=18000,
           what="Kitchen tap"),
    Sample("invoice", "Juniper Plumbing", "Invoice for the kitchen tap. Total due: $260", 1, amount=26000,
           what="Kitchen tap", due=13),
    Sample("refund", "Example Shoes", "We received your return. $64 will be back on your card within 14 days", 19,
           amount=6400, reference="RT-20418", due=-5),
    Sample("booking", "מסעדת הגן", "השולחן שלך לשניים מחכה ביום ההזמנה בשעה 20:00", 2, "whatsapp", what="שולחן לשניים",
           start=3, at="20:00"),
    Sample("delivery", "Green Paws", "Your order GP-7731 is on its way and should arrive in two days", 1, status=ON_THE_WAY,
           reference="GP-7731", due=1),
    Sample("warranty", "Bright Lamps", "Your two-year warranty for the desk lamp", 40, what="Desk lamp", due=75),
    Sample("delivery", "Bookshop on Main", "Your parcel was delivered to the front door", 6, status=DELIVERED,
           reference="BM-1182", proof="They wrote that it was delivered"),
)


def _matter(s: Sample, ctx: DemoContext) -> Matter:
    def day(ahead: Optional[int], hour: str = "") -> Optional[Moment]:
        if ahead is None:
            return None
        return Moment(ctx.now.date() + datetime.timedelta(days=ahead), datetime.time.fromisoformat(hour) if hour else None)
    at = ctx.ago(days=s.ago)
    return Matter(type=s.type, party=s.party, evidence=s.evidence, status=s.status, what=s.what, starts_at=day(s.start, s.at),
                  due_at=day(s.due), amount=s.amount, currency="USD" if s.amount else "", reference=s.reference, first=at, told=at)


@addon.demo
def demo_matters(user: User, ctx: DemoContext) -> int:
    """Seven matters for the first demo user: one that does not add up, one late, one closed. Nothing for the others."""
    if ctx.index:
        return 0
    made: List[Matter] = []
    for n, s in enumerate(SAMPLES):
        m = _matter(s, ctx)
        m = replace(m, id=store.create(user, m))
        store.add_source(user, m.id, Incoming(source=s.source, ref=f"demo-{n}", text="", sender=s.party, sender_key=f"demo-{n}",
                                              at=""), ctx.ago(days=s.ago), own=True)
        if s.proof:
            store.close(user, m.id, Proof("demo", s.proof))
        else:
            made.append(m)
    seen = Seen(ctx.now, others=made, charges=(), through=ctx.now.date())
    said: Dict[str, str] = {LATE: HELD}
    with_flags = [(m, f) for m in made for f in store.keep_flags(user, m.id, checks.run(m, seen))]
    with speak_store.write() as conn:
        for m, f in with_flags:
            state = said.get(f.kind, SAID)
            speak_store.add(conn, user, kind=f"{store.ADDON}.{f.kind}", key=f.key, title=f.title, text=f.text,
                            why=f"From {m.party}'s mail", link=f"/screens/{store.ADDON}/matter?id={m.id}", data={"matter": m.id},
                            message=None, state=state, moment="next" if state == HELD else "midday",
                            reason="Waits for a good moment" if state == HELD else "Waited for a good moment",
                            by=None, until=None, now=ctx.ago(hours=1 if state == HELD else 22))
    return len(SAMPLES)
