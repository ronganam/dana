"""Kept answers (core/kept.py, core/kept_api.py) with a scripted model: a plan, then refreshes that call no model and show changed
data; nothing there today, "tomorrow" and too few rows for a chart; tools that write refused; blocks of the model's own words
refused; dates in a call planned again once on a new day; a failing or missing tool and a spent budget keep the old answer; other
users' answers; the limit; the wire fixture (tests/fixtures/kept_web.json).
Run: bin/test test_kept  (WRITE_WEB_FIXTURE=1 rewrites tests/fixtures/kept_web.json)
"""
import asyncio
import contextlib
import datetime
import json
import os
import sys
from typing import Any, Dict, Iterator, List
from unittest.mock import patch

import testenv  # first: clean env, temp DB removed at exit, no .env (see testenv.py)
testenv.isolate("kept_test")

from aiohttp import web  # noqa: E402
from aiohttp.test_utils import TestClient, TestServer  # noqa: E402

from core import answer_ui, budget, clock, db, kept, kept_api, llm, users  # noqa: E402
from core.addons import Addon, store  # noqa: E402
from core.auth import setup_auth  # noqa: E402
import addons  # noqa: E402,F401 — registers every addon

db.migrate()
users.bootstrap()
ROBIN, GAL = users.first_admin(), users.create("Gal")
FIXTURE = testenv.FIXTURES / "kept_web.json"  # read by the Android app's tests
results: List[bool] = []
RAN: List[str] = []
SEEN: List[Dict[str, Any]] = []     # what each model call was given
SCRIPT: List[Any] = []              # the model's next answers
NOW = [clock.now().replace(hour=12, minute=0, second=0, microsecond=0)]
FOOD: Dict[str, float] = {"Groceries": 820.0, "Restaurants": 340.0}
VISITS: List[Any] = []
F = answer_ui.Field

lab = Addon("lab", title="Lab", description="made up")


@lab.tool()
def lab_spent(conn: Any, period: str = "this_month") -> str:
    """What was spent.

    Args:
        period: this_month, or a month YYYY-MM.
    """
    RAN.append(period)
    if FOOD.get("broken"):
        return "Error: could not be reached (timeout)."
    if FOOD:
        answer_ui.offer("Food", [{"name": k, "total": v} for k, v in FOOD.items()],
                        fields=[F("name", "Category"), F("total", "Spent", "currency", currency="ILS")])
    return "Spent on food."


@lab.tool()
async def lab_visits(conn: Any) -> str:
    """Visits to come, then the rooms (two datasets, the first only when there is a visit)."""
    RAN.append("visits")
    if VISITS:
        answer_ui.offer("Visits", [{"title": t, "day": d, "time": h} for t, d, h in VISITS],
                        fields=[F("title", "Visit"), F("day", "Day", "date"), F("time", "Time")])
    answer_ui.offer("Rooms", [{"room": "Garden", "light": "On"}], fields=[F("room", "Room"), F("light", "Light")])
    return "Visits."


@lab.tool()
def lab_steps(conn: Any) -> str:
    """Steps of the week."""
    answer_ui.offer("Steps", [{"day": d, "steps": n} for d, n in (("Mon", 8120), ("Tue", 10450), ("Wed", 6300), ("Thu", 9875))],
                    fields=[F("day", "Day"), F("steps", "Steps", "number")], values={"goal": answer_ui.Value("Goal", 8000)})
    return "Steps."


@lab.tool()
async def lab_costly(conn: Any) -> str:
    """Asks a model itself."""
    if SEEN and "again" in RAN:
        await llm.complete([{"role": "user", "content": "x"}], purpose="find_out")
    answer_ui.offer("Costly", [{"a": "x"}], fields=[F("a", "A")])
    return "ok"


@lab.tool(is_write=True)
def lab_write(conn: Any) -> str:
    """Write something."""
    RAN.append("write")
    return "written"


def check(name: str, cond: Any, detail: Any = "") -> None:
    results.append(bool(cond))
    print(f"[{'PASS' if cond else 'FAIL'}] {name}" + (f" — {detail}" if detail != "" and not cond else ""))


def step(*calls: Any) -> Dict[str, Any]:
    """One answer of the model: the tools it calls."""
    return {"role": "assistant", "content": None, "tool_calls": [
        {"id": f"c{n}", "type": "function", "function": {"name": name, "arguments": json.dumps(args)}} for n, (name, args) in enumerate(calls)]}


def keep(title: str, *blocks: Dict[str, Any]) -> Dict[str, Any]:
    return step(("keep", {"title": title, "blocks": list(blocks)}))


async def model(messages: Any, tools: Any, **kw: Any) -> Any:
    SEEN.append({"messages": json.loads(json.dumps(messages)), "tools": [t["function"]["name"] for t in tools], **kw})
    line = SCRIPT.pop(0)
    if isinstance(line, Exception):
        raise line
    return line


def told(n: int = -1) -> List[str]:
    """What the tools said to the model before its call ``n``."""
    return [m["content"] for m in SEEN[n]["messages"] if m["role"] == "tool"]


async def ask(words: str, *script: Any, user: Any = ROBIN) -> Dict[str, Any]:
    """Keep the answer to ``words``, the model answering ``script``; as it is when the work is over."""
    SCRIPT[:] = script
    SEEN.clear()
    RAN.clear()
    kid = kept.add(user, words)["id"]
    await kept._work[kid]
    return next(k for k in kept.listed(user) if k["id"] == kid)


async def later(k: Dict[str, Any], *script: Any, **by: float) -> Dict[str, Any]:
    """``k`` as a widget reads it ``by`` (hours=…) later; the model would answer ``script``."""
    NOW[0] += datetime.timedelta(**by)
    SCRIPT[:] = script
    SEEN.clear()
    RAN.clear()
    return await kept.current(ROBIN, k["id"]) or {}


BARS = {"type": "bar_chart", "title": "Food this month", "dataset": "d1", "x": "name", "y": "total", "highlight": "max"}


def clear() -> None:
    for user in (ROBIN, GAL):
        for k in kept.listed(user):
            kept.remove(user, k["id"])


async def test_refresh() -> None:
    k = await ask("What did I spend on food this month?", step(("lab_steps", {}), ("lab_spent", {})),
                  keep("Food this month", {**BARS, "dataset": "d2"}))
    check("asked once: ready, titled, drawn", k["state"] == "ready" and k["title"] == "Food this month" and k["error"] == ""
          and [p["display"] for p in k["blocks"][0]["points"]] == ["₪820", "₪340"] and len(SEEN) == 2, k)
    check("as background work under its own name, with the tools that only read", SEEN[0]["purpose"] == "kept_answer"
          and {"lab_spent", "keep", "cannot"} <= set(SEEN[0]["tools"]) and not {"lab_write", "show"} & set(SEEN[0]["tools"]), SEEN[0]["tools"])
    same = await later(k, minutes=4)
    check("read within 5 minutes: as it was, nothing runs", same == k and not RAN)
    FOOD["Groceries"] = 910.0
    k2 = await later(k, minutes=2)
    check("older: the call its block draws runs again, no model, the new number", k2["blocks"][0]["points"][0]["display"] == "₪910"
          and RAN == ["this_month"] and not SEEN and k2["at"] > k["at"], (k2, RAN))
    k3 = await later(k, days=3)
    check("no date in its calls: days later still no model", not SEEN and k3["error"] == "" and k3["at"] > k2["at"], k3)
    saved = dict(FOOD)
    FOOD["broken"] = 1
    k4 = await later(k, hours=1)
    check("the tool fails: the old answer with its old time, and why", k4["blocks"] == k3["blocks"] and k4["at"] == k3["at"] and k4["error"] == "Lab didn't answer.", k4)
    FOOD.clear()
    FOOD["Groceries"] = 12.0
    k5 = await later(k, minutes=1)
    check("one row left: a list, as a chart needs two; the error is gone", k5["blocks"][0]["type"] == "list" and k5["error"] == ""
          and k5["blocks"][0]["items"][0]["value"] == "₪12", k5)
    FOOD.clear()
    k6 = await later(k, hours=1)
    check("nothing there now: ready, no blocks, a new time (never last month's numbers)", (k6["state"], k6["blocks"], k6["error"]) == ("ready", [], "") and k6["at"] > k5["at"], k6)
    FOOD.update(saved)
    store.disconnect(ROBIN, "lab")
    k7 = await later(k, hours=1)
    check("its add-on is gone: ready with the old data, and why", k7["state"] == "ready" and k7["at"] == k6["at"] and "Lab" in k7["error"] and not RAN, k7)
    store.connect(ROBIN, "lab")
    kept.remove(ROBIN, k["id"])
    c = await ask("Costly", step(("lab_costly", {})), keep("Costly", {"type": "list", "dataset": "d1", "item": {"title": "a"}}))
    with patch.object(llm.litellm, "acompletion", side_effect=AssertionError("a model was called")):
        NOW[0] += datetime.timedelta(hours=1)
        SEEN.append({})
        RAN.append("again")
        c2 = await kept.current(ROBIN, c["id"])
    check("a tool that asks a model itself is refused it in a refresh", c2["at"] == c["at"] and c2["error"], c2)


async def test_when() -> None:
    day = lambda n: (NOW[0].date() + datetime.timedelta(days=n)).isoformat()  # noqa: E731
    VISITS[:] = [("Plumber", day(2), "10:00"), ("Dentist", day(1), "16:30")]
    shows = {"type": "list", "dataset": "d1", "item": {"title": "title", "value": "time"}, "when": {"field": "day", "is": "tomorrow"}}
    k = await ask("What's on tomorrow?", step(("lab_visits", {})), keep("Tomorrow", shows,
                  {"type": "facts", "dataset": "d2", "fields": ["room", "light"]}))
    check("only tomorrow's rows", [i["title"] for i in k["blocks"][0]["items"]] == ["Dentist"], k)
    k = await later(k, days=1)
    check("a day later it is the next day's, without the model", [i["title"] for i in k["blocks"][0]["items"]] == ["Plumber"] and not SEEN, k)
    VISITS.clear()
    k2 = await later(k, hours=1)
    check("the call offers only its other dataset: never drawn in the first one's place; the old answer stays, and why",
          k2["blocks"] == k["blocks"] and k2["at"] == k["at"] and "changed" in k2["error"], k2)


async def test_refused() -> None:
    k = await ask("Do something", step(("lab_write", {})), step(("cannot", {"say": "Ask what you spent, or what is on this week."})))
    check("a tool that writes, asked for by name: not run", RAN == [] and "There is no tool lab_write" in told()[0], told())
    check("nothing answers it: failed, with what to ask instead", (k["state"], k["error"], k["blocks"], k["at"]) == ("failed", "Ask what you spent, or what is on this week.", [], None), k)
    k = await ask("My food", step(("lab_spent", {})), keep("Food", {"type": "facts", "facts": [{"label": "Food", "value": "₪820"}]}),
                  keep("Food", {"type": "list", "items": [{"title": "Groceries ₪820"}]}), keep("Food: 1160", BARS),
                  keep("Food", {"type": "actions", "buttons": [{"label": "More", "ask": True}]}), keep("Food", BARS))
    check("blocks of its own words, buttons and a number in the title are sent back, then a right one is kept",
          k["state"] == "ready" and len(told()) == 5 and all("Not kept" in t for t in told()[1:]) and "must draw a dataset" in told()[1], told())


async def test_dates() -> None:
    plan = lambda month: (step(("lab_spent", {"period": month})), keep("Food", BARS))  # noqa: E731
    k = await ask("Food in this month so far", *plan("2030-01"))
    same = await later(k, minutes=10)
    check("a date in the call, the same day: run again, no model", RAN == ["2030-01"] and not SEEN and same["at"] > k["at"])
    k = await later(k, *plan("2030-02"), days=1)
    check("a new day: planned again by the model, told what it kept", RAN == ["2030-02"] and len(SEEN) == 2 and k["error"] == ""
          and "2030-01" in SEEN[0]["messages"][1]["content"], (RAN, k))
    await later(k, hours=1)
    check("once: later that day no model", RAN == ["2030-02"] and not SEEN)
    failed = await later(k, RuntimeError("no network"), days=1)
    again = await later(k, hours=2)
    check("the model fails: the old answer, why, and not another try that day", failed["error"] == kept.TRY_LATER == again["error"]
          and failed["blocks"] == k["blocks"] and not SEEN and not RAN, (failed, again))
    with patch.object(budget, "holds", lambda _: True):
        spent = await later(k, days=1)
    k = await later(k, *plan("2030-03"), hours=1)
    check("the budget is spent: said so, and tried again when there is some", spent["error"] == kept.BUDGET_SPENT and k["error"] == "" and RAN == ["2030-03"], (spent, k))
    k = await ask("Anything", budget.Paused("spent"))
    check("a new question on a spent budget: failed, in plain words", (k["state"], k["error"]) == ("failed", kept.BUDGET_SPENT), k)


async def test_api() -> None:
    clear()
    app = web.Application()
    setup_auth(app)
    kept_api.setup(app)
    robin, gal = ({"Authorization": f"Bearer {users.issue_token(u.id, 'test')[0]}"} for u in (ROBIN, GAL))
    async with TestClient(TestServer(app)) as client:
        SCRIPT[:] = [step(("lab_spent", {})), keep("Food", BARS)]
        r = await client.post("/api/kept", json={"ask": " Food  this month? "}, headers=robin)
        new = await r.json()
        check("POST: 201, working", r.status == 201 and new == {"id": new["id"], "ask": "Food this month?", "title": "", "state": "working",
              "error": "", "blocks": [], "at": None, "live": True}, new)
        await kept._work[new["id"]]
        url = f"/api/kept/{new['id']}"
        RAN.clear()
        NOW[0] += datetime.timedelta(minutes=1)
        one = await (await client.get(url + "?fresh=1", headers=robin)).json()
        check("GET ?fresh=1: whatever its age", one["state"] == "ready" and RAN == ["this_month"], (one, RAN))
        theirs = [(await client.get(url, headers=gal)).status, (await client.delete(url, headers=gal)).status,
                  (await (await client.get("/api/kept", headers=gal)).json())["items"]]
        check("another user: 404, 404, none", theirs == [404, 404, []], theirs)
        bad = [(await client.post("/api/kept", json=b, headers=robin)).status for b in ({"ask": " "}, {"ask": "x" * 301}, {"ask": 5}, [])]
        check("no question, or one too long: 400", bad == [400] * 4, bad)
        with patch.object(kept, "_start", lambda *a: None):
            codes = [(await client.post("/api/kept", json={"ask": f"q{n}"}, headers=robin)).status for n in range(kept.LIMIT)]
            check("the thirteenth: 409; another user still may", codes == [201] * (kept.LIMIT - 1) + [409]
                  and (await client.post("/api/kept", json={"ask": "q"}, headers=gal)).status == 201, codes)
            check("DELETE", await (await client.delete(url, headers=robin)).json() == {"ok": True} and (await client.get(url, headers=robin)).status == 404)
    clear()


async def fixture() -> None:
    """One of each as ``GET /api/kept`` gives it, made-up."""
    clear()
    FOOD.clear()
    FOOD.update({"Groceries": 1820.0, "Restaurants": 640.0, "Delivery": 212.5})
    tomorrow = (NOW[0].date() + datetime.timedelta(days=1)).isoformat()
    VISITS[:] = [("Dentist", tomorrow, "16:30"), ("ארוחת ערב אצל ההורים", tomorrow, "19:30")]
    items = [
        await ask("What did I spend on food this month?", step(("lab_spent", {})), keep("Food this month", BARS)),
        await ask("How much did I walk this week?", step(("lab_steps", {})),
                  keep("Steps this week", {"type": "line_chart", "title": "Steps this week", "dataset": "d1", "x": "day", "y": "steps", "reference": "goal"})),
        await ask("מה יש לי מחר?", step(("lab_visits", {})), keep("מחר", {"type": "list", "dataset": "d1", "item": {"title": "title", "supporting": "time"},
                  "when": {"field": "day", "is": "tomorrow"}})),
        await ask("Is the garden light on?", step(("lab_visits", {})), keep("Garden light", {"type": "facts", "dataset": "d2", "fields": ["room", "light"]}))]
    with patch.object(kept, "_start", lambda *a: None):
        items.append(kept.add(ROBIN, "Which reminders are late?"))
    items.append(await ask("Will I be happy tomorrow?", step(("cannot", {"say": "Dana can't tell. Ask what is on tomorrow, or what you spent this month."}))))
    data = {"items": [{**k, "id": f"{n:012x}", "at": k["at"] and "2030-01-07T09:00:00+00:00"} for n, k in enumerate(items, start=1)]}
    if os.environ.get("WRITE_WEB_FIXTURE"):
        FIXTURE.write_text(json.dumps(data, ensure_ascii=False, indent=1) + "\n")
    check("fixture: tests/fixtures/kept_web.json is what the API gives (WRITE_WEB_FIXTURE=1 rewrites it)", json.loads(FIXTURE.read_text()) == data, data)


@contextlib.contextmanager
def world() -> Iterator[None]:
    with patch.object(llm, "complete_tools", model), patch.object(clock, "now", lambda: NOW[0]):
        yield


async def main() -> None:
    store.connect(ROBIN, "lab")
    with world():
        for test in (test_refresh, test_when, test_refused, test_dates, test_api, fixture):
            await test()


asyncio.run(main())
print(f"\n{sum(results)}/{len(results)} passed")
sys.exit(0 if all(results) else 1)
