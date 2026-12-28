"""What Dana reads of the projects and notes when she goes over everything (docs/looks.md): what has a date that is
near or passed, and notes changed since the last look that hold a plan: a date, or things still to tick off."""

import datetime
from typing import Any, Dict, Optional

from core import authorship, cards
from core.addons import News, NewsContext
from core.addons.helpers import at_most, on_day
from core.db import connection
from core.users import User
from addons.knowledge import entries, projects
from addons.knowledge.addon import addon

AHEAD = 14
MOST = 15
UNTICKED = "- [ ]"


@addon.news(rank=60)
def news(user: User, ctx: NewsContext) -> Optional[News]:
    until = (ctx.now.date() + datetime.timedelta(days=AHEAD)).isoformat()
    since = ctx.since.astimezone(datetime.timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
    where, args = entries.visible_sql(user)
    seen, seen_args = projects.visible_sql(user, "p")
    with connection() as conn:
        # scoped: visible_sql is the entries (and below the projects) this user may see
        rows = [dict(r) for r in conn.execute(
            f"SELECT e.id, e.title, e.body, e.due_at, e.updated_at, e.written_by_app, e.app_text, p.title AS project FROM entries e LEFT JOIN projects p ON p.id = e.project_id "
            f"WHERE {where} AND e.status IN ('open', 'in_progress') AND COALESCE(p.status, 'active') = 'active' "
            f"AND ((e.due_at != '' AND substr(e.due_at, 1, 10) <= ?) OR (e.updated_at >= ? AND (e.due_at != '' OR instr(e.body, ?) > 0))) "
            f"ORDER BY e.due_at", (*args, until, since, UNTICKED))]
        ends = [dict(r) for r in conn.execute(
            f"SELECT p.id, p.title, p.target_date FROM projects p WHERE {seen} AND p.status = 'active' AND p.target_date != '' "
            f"AND substr(p.target_date, 1, 10) <= ? ORDER BY p.target_date", (*seen_args, until))]
    changed = [r for r in rows if str(r["updated_at"] or "") >= since]
    dated = [_line(r, ctx.now) for r in rows if r not in changed]
    dated += [f"Project “{p['title']}”: its date is {_day(p['target_date'], ctx.now)} [project_id {p['id']}]" for p in ends]
    return News(at_most([_line(r, ctx.now) for r in changed], MOST, "search_knowledge"),
                at_most(dated, MOST, "list_projects"))


def _day(value: str, now: datetime.datetime) -> str:
    try:
        return on_day(datetime.date.fromisoformat(value[:10]), now.date())
    except ValueError:
        return value


def _line(r: Dict[str, Any], now: datetime.datetime) -> str:
    body = str(r["body"] or "")
    left = [x.split(UNTICKED, 1)[1].strip() for x in body.splitlines() if UNTICKED in x]
    said = f"still to do: {'; '.join(left)}" if left else body
    return (f"“{r['title']}”" + (f", in {r['project']}" if r["project"] else "") + (f", date {_day(r['due_at'], now)}" if r["due_at"] else "")
            + authorship.by_app(r) + (f": {cards.clip(said, 220)}" if said else "") + f" [item_id {r['id']}]")
