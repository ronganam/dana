"""What Dana reads of the people when she goes over everything (docs/looks.md): birthdays that are near, and what is
planned for them. Not who the user has not talked to for long: that is nobody's idea of help."""

import datetime
from typing import Optional

from core import cards
from core.addons import News, NewsContext
from core.addons.helpers import on_day
from core.db import connection
from core.users import User
from addons.people import cadence, person_tasks, values
from addons.people.addon import addon

DAYS, WEEK_DAYS = 14, 30


@addon.news(rank=40)
def news(user: User, ctx: NewsContext) -> Optional[News]:
    today, near = ctx.now.date(), []
    for p in cadence.list_people(user, limit=1000):
        days = values.upcoming_birthday(p.get("birthday") or "", today, WEEK_DAYS if ctx.week else DAYS)
        if days is not None and (p["pinned"] or p["relation"] or p["stats"].get("contact_days")):
            near.append((days, p))
    out = []
    with connection() as conn:
        for days, p in sorted(near, key=lambda x: (x[0], x[1]["name"])):
            tasks = person_tasks.tasks_for(conn, user, p["id"])
            day = today + datetime.timedelta(days=days)
            out.append(f"Birthday of {p['name']}" + (f" ({p['relation']})" if p["relation"] else "") + f": {on_day(day, today)}. "
                       + ("Reminders about them: " + "; ".join(f"“{cards.clip(t['title'], 80)}”" for t in tasks[:3]) if tasks
                          else "No reminder about them") + f" [person {p['id']}]")
    return News(open=out)
