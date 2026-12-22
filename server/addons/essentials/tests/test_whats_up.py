"""The ``whats_up`` tool (essentials): what is going on for a user, from the home screen's own
source (core/now.py ``build``, core/briefing.py, core/live.py), and the routing line that sends
"what's going on" to it.

Robin has an approval waiting in the shared thread, today's briefing and a live activity; Gal has
none of them and sees none of Robin's (everyone has essentials, so isolation is checked both ways).

Run: bin/test test_whats_up
"""

import asyncio
import json

import testenv  # first: clean env, temp DB removed at exit, no .env (see testenv.py)
testenv.isolate("whats_up_test")

from core import clock, db, users  # noqa: E402

db.migrate()
users.bootstrap()

from addons import bootstrap as addons_bootstrap  # noqa: E402
addons_bootstrap.bootstrap()

from core import agent, answer_ui, live, now, runs, session  # noqa: E402
from core.addons import registry  # noqa: E402
from core.addons.addon import get_addon  # noqa: E402
from core.db import get_db_connection  # noqa: E402
from core.live import Activity  # noqa: E402

failures = 0


def check(name: str, cond: object, detail: object = "") -> None:
    global failures
    print(f"[{'PASS' if cond else 'FAIL'}] {name}" + (f" — {detail}" if detail and not cond else ""))
    failures += 0 if cond else 1


ROBIN = users.first_admin()
GAL = users.create("Gal Cohen")


def setup() -> None:
    session.create_new_session_db(ROBIN.id, "main")
    session.set_pending(ROBIN.id, "main", {"status": "pending_approval", "tool_name": "send_whatsapp_message",
                                           "tool_args": {"chat": "Maya", "text": "On my way"},
                                           "user_text": "tell Maya I'm on my way"})
    with get_db_connection() as conn:
        conn.execute("INSERT INTO briefings (user_id, date, headline, points, created_at) VALUES (?, ?, ?, ?, ?)",
                     (ROBIN.id, clock.now().date().isoformat(), "A light day",
                      json.dumps(["Dentist at 16:00", "Rain after noon"]), clock.now().isoformat()))
        conn.commit()


async def main() -> None:
    setup()
    await live.start(ROBIN, get_addon("essentials"), "pasta", Activity(title="Pasta timer", text="4 min left"))
    robin = json.loads(await registry.execute(ROBIN, "whats_up", {}))
    gal = json.loads(await registry.execute(GAL, "whats_up", {}))
    check("whats_up: the approval waiting, in words", [a.get("kind") for a in robin["waiting_for_approval"]]
          == ["approval"] and robin["waiting_for_approval"][0]["title"], robin["waiting_for_approval"])
    check("whats_up: approvals are not repeated among what needs the user",
          all(i.get("kind") != "approval" for i in robin["needs_you"]))
    check("whats_up: today's briefing", robin["briefing"] == {"headline": "A light day",
                                                              "points": ["Dentist at 16:00", "Rain after noon"]})
    check("whats_up: what is live", robin["live"] == [{"source": "Essentials", "title": "Pasta timer",
                                                       "text": "4 min left"}], robin["live"])
    check("whats_up: the shape the home screen has (now, headline, today, notifications)",
          {"now", "headline", "needs_you", "today", "notifications_needing_you"} <= set(robin) and robin["now"])
    check("whats_up: Gal sees none of Robin's", gal["waiting_for_approval"] == [] and gal["briefing"] is None
          and gal["live"] == [], gal)
    check("whats_up: its result is read as others' text (notifications can be on it)",
          registry.returns_untrusted("whats_up"))
    real_build = now.build

    async def with_day(user):
        screen = await real_build(user)
        screen["line"].update(anytime=[{"title": "Pay the water bill"}], ahead=[
            {"key": "t", "time": "16:00", "items": [{"title": "Dentist"}]},
            {"key": "arrive:Home", "label": "When you get home", "items": [{"title": "Water the plants"}]}])
        return screen
    now.build = with_day
    run = runs.Run(ROBIN, "s_test", "message")
    token = runs._current_run.set(run)
    try:
        with answer_ui.collect() as offered:
            await registry.execute(ROBIN, "whats_up", {})
    finally:
        runs._current_run.reset(token)
        now.build = real_build
    check("whats_up: the rest of today is offered to show() as rows",
          [list(d.rows) for d in offered] == [[{"title": "Pay the water bill", "time": None, "when": "No set time"},
                                         {"title": "Dentist", "time": "16:00", "when": None},
                                         {"title": "Water the plants", "time": None, "when": "When you get home"}]],
          [d.rows for d in offered])
    prompt = agent.instructions(ROBIN)
    check("routing: \"what's going on\" goes to whats_up", "WHAT'S GOING ON" in prompt and "`whats_up`" in prompt)


asyncio.run(main())
print(f"\n{'All passed' if not failures else f'{failures} FAILED'}")
raise SystemExit(1 if failures else 0)
