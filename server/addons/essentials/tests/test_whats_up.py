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
        screen["day"] = {"today": [{"title": "Pay the water bill"}],
                         "slots": [{"label": "Afternoon", "items": [{"time": "16:00", "title": "Dentist"}]},
                                   {"label": "Evening", "items": []}]}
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
                                         {"title": "Dentist", "time": "16:00", "when": "Afternoon"}]],
          [d.rows for d in offered])
    await same_as_before(with_day)
    prompt = agent.instructions(ROBIN)
    check("routing: \"what's going on\" goes to whats_up", "WHAT'S GOING ON" in prompt and "`whats_up`" in prompt)


async def whats_up_before(user, screen) -> str:
    """``whats_up``'s result as it was built before core.now.overview (commit e5d5ff29), from ``screen``."""
    from core import briefing

    def now_item(item):
        return {k: item[k] for k in ("kind", "title", "source", "why") if item.get(k)}

    def live_item(activity):
        shown = live.to_json(activity)
        return {k: shown[k] for k in ("source", "title", "text", "context", "chip") if shown.get(k)}
    items = screen.get("items") or []
    slots = [slot for slot in (screen.get("day") or {}).get("slots") or [] if slot.get("items")]
    day = [{"when": slot["label"], "items": [" ".join(str(x) for x in (i.get("time"), i.get("title")) if x)
                                             for i in slot["items"]]} for slot in slots]
    all_day = [str(i.get("title")) for i in (screen.get("day") or {}).get("today") or [] if i.get("title")]
    if all_day:
        day.insert(0, {"when": "Today (no set time)", "items": all_day})
    today = briefing.get_today(user)
    out = {
        "now": screen.get("now"),
        "headline": screen.get("lede") or "",
        "needs_you": [now_item(i) for i in items if i.get("kind") != "approval"],
        "waiting_for_approval": [now_item(i) for i in items if i.get("kind") == "approval"],
        "today": day,
        "briefing": {"headline": today.get("headline") or "", "points": today.get("points") or []} if today else None,
        "live": [live_item(a) for a in live.active(user)],
        "notifications_needing_you": (screen.get("notifications") or {}).get("needs_you", 0),
        "dana_setup": [i.get("title") for i in screen.get("setup") or [] if i.get("title")],
    }
    _, jobs = await registry.answer("jobs_summary", user)
    if jobs:
        out["jobs"] = [{k: j.get(k) for k in ("title", "chip", "state", "ask", "due")} for j in jobs[:10]]
    return json.dumps(out, ensure_ascii=False, default=str)


async def same_as_before(build) -> None:
    """Dana's own agent reads the same whats_up text as before it was built on core.now.overview."""
    screen = await build(ROBIN)
    real_build = now.build

    async def fixed(user):
        return screen
    now.build = fixed
    try:
        got = await registry.execute(ROBIN, "whats_up", {})
    finally:
        now.build = real_build
    want = await whats_up_before(ROBIN, screen)
    check("whats_up: Dana's own agent gets exactly the text it got before (e5d5ff29)",
          json.loads(got) == json.loads(want) and got == want and json.loads(got)["today"], (got, want))


asyncio.run(main())
print(f"\n{'All passed' if not failures else f'{failures} FAILED'}")
raise SystemExit(1 if failures else 0)
