"""What Dana already knows (addons/phone/known.py): a new suggestion is checked against the user's open
tasks, pending suggestions and recent dismissals — candidates in code, typed judgments (TypeSafe, else the
background model, with the deeper look for TypeSafe's unsettled answers), the decision table in code —
and becomes an update of an open task, a newer version of a pending suggestion, or nothing; accepting
an update (and "a new task instead"); retired suggestions stay restorable and out of the prompts'
feedback; pending suggestions whose moment passed are retired; a task the user writes folds the pending
suggestions of the same errand; the extraction points at what the user has (numbered in the prompts,
`about` → `payload.points_at`), the pointed item is judged first, and acted on alone only when no judge answered; isolation.

Robin (the first admin) and Gal have tasks and phone. The judges are fakes. Every name and task is made up.

Run: bin/test test_known_suggestions
"""

import asyncio
import datetime
import json
import sys
from typing import Any, Dict, List, Optional
from unittest.mock import patch

import testenv  # first: clean env, temp DB removed at exit, no .env (see testenv.py)
testenv.isolate("known_suggestions_test")

from core import clock, db, events, undo, usage, users  # noqa: E402
from core.addons import store  # noqa: E402
from core.db import get_db_connection  # noqa: E402
from addons.phone import hooks as phone_hooks, known  # noqa: E402,F401
from addons.phone.calls import actions, context as call_context, suggest  # noqa: E402
from addons.phone.notifications import judges  # noqa: E402
from addons.tasks import hooks as tasks_hooks, service as tasks_service  # noqa: E402,F401

db.migrate()
users.bootstrap()

results: List[bool] = []


def check(name: str, cond: Any, detail: Any = "") -> None:
    results.append(bool(cond))
    print(f"[{'PASS' if cond else 'FAIL'}] {name}" + (f" — {detail}" if detail and not cond else ""))


ROBIN = users.first_admin()
GAL = users.create("Gal")
for u in (ROBIN, GAL):
    for a in ("tasks", "phone"):
        if not store.is_connected(u, a):
            store.connect(u, a)


def task(user, title: str, **kw: Any) -> str:
    return tasks_service.create_task(user, title=title, **kw)


def suggestion(user, title: str, source: str = "n1", kind: str = "task", status: str = "pending",
               resolved_at: Optional[str] = None, **payload: Any) -> str:
    with get_db_connection() as conn:
        suggest.add_suggestions(conn, user, source, [{"kind": kind, "payload": {
            "title": title, "description": "From a call with Maya:\n“…”", **payload}}])
        sid = conn.execute("SELECT id FROM call_suggestions WHERE user_id = ? ORDER BY rowid DESC LIMIT 1",
                           (user.id,)).fetchone()[0]
        if status != "pending":
            conn.execute("UPDATE call_suggestions SET status = ?, resolved_at = ? WHERE id = ?",
                         (status, resolved_at or datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%d %H:%M:%S"),
                          sid))
        conn.commit()
    return sid


def row(sid: str) -> Dict[str, Any]:
    with get_db_connection() as conn:
        r = dict(conn.execute("SELECT * FROM call_suggestions WHERE id = ?", (sid,)).fetchone())
    r["payload"] = json.loads(r["payload"])
    return r


def clear(user) -> None:
    with get_db_connection() as conn:
        conn.execute("DELETE FROM call_suggestions WHERE user_id = ?", (user.id,))
        conn.execute("DELETE FROM tasks WHERE user_id = ?", (user.id,))
        conn.commit()


class Answers:
    """A fake judge: (new title word, known title word) → {same, matter}."""

    def __init__(self, table: Dict[tuple, Dict[str, float]]):
        self.table, self.asked = table, []

    def get(self, new: str, known_text: str) -> Dict[str, float]:
        self.asked.append((new, known_text))
        for (a, b), v in self.table.items():
            if a in new and b in known_text:
                return v
        return {"same": 0.05, "matter": 0.1}


def fake_typesafe(answers: Answers):
    async def send(state, questions, *, api_key, client=None, retries=3):
        a = answers.get(state["new_todo"]["text"], state["existing_todo"]["text"])
        return {q: {"noul": a[q]} for q in questions}
    return send


def fake_llm(answers: Answers, calls: List[str]):
    async def complete_json(prompt, schema, **kw):
        calls.append(kw.get("purpose"))
        new = prompt.split('New to-do: {"text": "')[1].split('"')[0]
        items = []
        for line in prompt.split("Known items:")[1].splitlines():
            if line.startswith('{"id"'):
                it = json.loads(line)
                items.append({"id": it["id"], **answers.get(new, it["text"])})
        return {"items": items}
    return complete_json


# --- Pure parts ---------------------------------------------------------------------------------

def test_candidates() -> None:
    check("content words: generic verbs and stop words left out; a Hebrew prefix still matches",
          known.content_words("לבטל את המנוי לאדובי") == {"המנוי", "לאדובי"}
          and known._shared({"לאדובי"}, {"אדובי"}) == {"לאדובי"}, known.content_words("לבטל את המנוי לאדובי"))
    items = [{"text": "Buy an electric soap dispenser for Dad"}, {"text": "Book the dentist"},
             {"text": "Reply to Gal about Friday"}]
    got = [c["text"] for c in known.candidates("Order two rechargeable soap pumps for Dad", items)]
    check("candidates: a shared stem finds the related task, not the unrelated ones",
          got and got[0].startswith("Buy an electric soap") and "Book the dentist" not in got, got)
    check("candidates: nothing in common → nothing to ask", known.candidates("Water the plants", items) == [])


def test_decide() -> None:
    t = {"type": "task", "id": "t1", "text": "Get insurance for the dog", "state": "open task", "due": ""}
    p = {"type": "suggestion", "id": "s1", "text": "x", "state": "pending suggestion", "due": ""}
    now = datetime.datetime.now(datetime.timezone.utc)
    recent = (now - datetime.timedelta(days=1)).strftime("%Y-%m-%d %H:%M:%S")
    old = (now - datetime.timedelta(days=5)).strftime("%Y-%m-%d %H:%M:%S")
    d = {"type": "suggestion", "id": "s2", "text": "x", "state": "dismissed suggestion", "due": "", "resolved_at": recent}
    same, sure, matter, low = ({"same": 0.75, "matter": 0.8}, {"same": 0.95, "matter": 0.95},
                               {"same": 0.3, "matter": 0.85}, {"same": 0.2, "matter": 0.4})
    check("decide: surely the same as an open task, nothing new → fold", known.decide({}, [(t, sure)])[0] == "fold")
    check("decide: …but bringing a due date → update", known.decide({"due_date": "2031-03-02"}, [(t, sure)])[0] == "update")
    check("decide: the same errand → update", known.decide({}, [(t, same)])[0] == "update")
    check("decide: the same matter → update", known.decide({}, [(t, matter)])[0] == "update")
    check("decide: a pending one of the same matter → supersede", known.decide({}, [(p, matter)])[0] == "supersede")
    check("decide: dismissed yesterday, the same errand → hold", known.decide({}, [(d, same)], now)[0] == "hold")
    check("decide: …but with a new date → new", known.decide({"due_date": "2031-03-02"}, [(d, same)], now)[0] == "new")
    check("decide: dismissed 5 days ago → new", known.decide({}, [({**d, "resolved_at": old}, same)], now)[0] == "new")
    check("decide: only the same matter as a dismissed one → new", known.decide({}, [(d, matter)], now)[0] == "new")
    check("decide: unrelated → new", known.decide({}, [(t, low), (p, low)])[0] == "new")
    check("decide: not answered (a failed judge) → new, never hidden", known.decide({}, [(t, None)])[0] == "new")


# --- Screening, with each judge ------------------------------------------------------------------

async def test_screen_typesafe() -> None:
    clear(ROBIN)
    soap = task(ROBIN, "🧼 Buy an electric soap dispenser for Dad")
    task(ROBIN, "Renew the passport")
    ans = Answers({("soap pumps", "soap dispenser"): {"same": 0.86, "matter": 0.9},
                   ("passport photos", "passport"): {"same": 0.97, "matter": 0.98},
                   ("concert", "concert"): {"same": 0.6, "matter": 0.7}})
    llm_calls: List[str] = []
    with patch.object(judges, "api_key", lambda: "ts-key"), patch.object(judges, "send", fake_typesafe(ans)), \
            patch.object(known.llm, "complete_json", fake_llm(Answers({("concert", "concert"): {"same": 0.9, "matter": 0.9}}), llm_calls)):
        s1 = suggestion(ROBIN, "Order two rechargeable soap pumps for Dad", "n1", due_date="2031-03-02",
                        evidence="can you order the soap pumps")
        left = await known.screen(ROBIN, "n1")
        r = row(s1)
        check("typesafe: a new item about an open task becomes an update of it",
              r["kind"] == "task_update" and r["status"] == "pending" and r["payload"]["task_id"] == soap, r)
        check("…with the task's title, the note, its due date (the task has none) and the original kept",
              r["payload"]["task_title"] == "Buy an electric soap dispenser for Dad" and "soap pumps" in r["payload"]["note"]
              and r["payload"]["due_date"] == "2031-03-02" and r["payload"]["original"]["kind"] == "task"
              and r["payload"]["action_label"], r["payload"])
        check("…and screen() counts it as still pending", left == 1, left)

        s2 = suggestion(ROBIN, "Renew the passport photos", "n2")
        await known.screen(ROBIN, "n2")
        r = row(s2)
        check("typesafe: surely the same as an open task, nothing new → folded (dismissed, restorable, its reason kept)",
              r["status"] == "dismissed" and r["result_ref"].startswith("known:task:") and r["payload"]["known"]["by"] == "typesafe", r)

        old = suggestion(ROBIN, "Buy concert tickets", "n3")
        s3 = suggestion(ROBIN, "Pay for the concert tickets", "n4")
        await known.screen(ROBIN, "n4")
        check("typesafe: an unsettled answer gets the deeper look (the background model)",
              llm_calls == ["suggestion_match"], llm_calls)
        check("…which settles it: the newer suggestion supersedes the pending one",
              row(old)["status"] == "dismissed" and row(old)["result_ref"] == f"superseded:{s3}"
              and row(s3)["status"] == "pending" and row(s3)["payload"]["replaces"]["id"] == old, (row(old), row(s3)))
    await usage.flush()
    with get_db_connection() as conn:
        tracked = [dict(r) for r in conn.execute("SELECT kind, provider, user_id, ok FROM usage_events WHERE purpose = ?",
                                                 ("suggestion_match",))]
    check("typesafe: each pair is tracked as a TypeSafe decision of the user",
          tracked and all(x["kind"] == "decision" and x["provider"] == "typesafe" and x["ok"] for x in tracked), tracked)


async def test_screen_llm_and_failures() -> None:
    clear(ROBIN)
    task(ROBIN, "Book the vet for Pickle")
    ans = Answers({("vet", "vet"): {"same": 0.8, "matter": 0.9}, ("haircut", "haircut"): {"same": 0.9, "matter": 0.9}})
    calls: List[str] = []
    with patch.object(judges, "api_key", lambda: ""), patch.object(known.llm, "complete_json", fake_llm(ans, calls)):
        s1 = suggestion(ROBIN, "Call the vet about Pickle's shots", "n5")
        await known.screen(ROBIN, "n5")
        check("llm (no TypeSafe key): one call answers the pairs; the item becomes an update",
              calls == ["suggestion_match"] and row(s1)["kind"] == "task_update", (calls, row(s1)))
        calls.clear()
        with get_db_connection() as conn:
            conn.execute("UPDATE tasks SET created_at = datetime('now', '-3 days') WHERE user_id = ?", (ROBIN.id,))
            conn.commit()
        s2 = suggestion(ROBIN, "Water the plants", "n6")
        await known.screen(ROBIN, "n6")
        check("nothing in common with a task of days ago: no model call, the suggestion stays as it is",
              calls == [] and row(s2)["kind"] == "task" and row(s2)["status"] == "pending", (calls, row(s2)))
        recent = task(ROBIN, "Pick up the parcel")
        ans.table[("package", "parcel")] = {"same": 0.95, "matter": 0.95}
        s2b = suggestion(ROBIN, "Collect the Oak Books package before it is returned", "n6b")
        await known.screen(ROBIN, "n6b")
        check("no word in common with a task made minutes ago: judged anyway, folded into it when the judge says same",
              calls == ["suggestion_match"] and row(s2b)["status"] == "dismissed"
              and row(s2b)["result_ref"] == f"known:task:{recent}", (calls, row(s2b)))
        suggestion(ROBIN, "Book a haircut", "n7", status="dismissed")
        s3 = suggestion(ROBIN, "Book a haircut for Thursday", "n8")
        await known.screen(ROBIN, "n8")
        check("a repeat of what the user dismissed yesterday is held back (dismissed, known:dismissed:…)",
              row(s3)["status"] == "dismissed" and row(s3)["result_ref"].startswith("known:dismissed:"), row(s3))

    async def down(*a, **kw):
        raise RuntimeError("model down")
    with patch.object(judges, "api_key", lambda: ""), patch.object(known.llm, "complete_json", down):
        s4 = suggestion(ROBIN, "Book the vet again", "n9")
        left = await known.screen(ROBIN, "n9")
        check("a failed judge hides nothing: the suggestion stays pending as it was",
              row(s4)["status"] == "pending" and row(s4)["kind"] == "task" and left == 1, row(s4))


async def test_isolation() -> None:
    clear(ROBIN)
    clear(GAL)
    task(GAL, "Buy a birthday cake for Maya")
    calls: List[str] = []
    with patch.object(judges, "api_key", lambda: ""), \
            patch.object(known.llm, "complete_json", fake_llm(Answers({("cake", "cake"): {"same": 0.95, "matter": 0.95}}), calls)):
        s = suggestion(ROBIN, "Order the birthday cake for Maya", "n10")
        await known.screen(ROBIN, "n10")
    check("isolation: another user's tasks are never compared (nothing asked, stays a task)",
          calls == [] and row(s)["kind"] == "task" and row(s)["status"] == "pending", (calls, row(s)))


# --- Accepting an update ------------------------------------------------------------------------

async def test_accept_update() -> None:
    clear(ROBIN)
    tid = task(ROBIN, "Get insurance for the dog", description="Compare two insurers")
    with patch.object(judges, "api_key", lambda: ""), \
            patch.object(known.llm, "complete_json", fake_llm(Answers({("insur", "insur"): {"same": 0.5, "matter": 0.9}}), [])):
        sid = suggestion(ROBIN, "Decide on the dog insurance before Thursday's call", "n11", due_date="2031-03-06",
                         evidence="let's talk Thursday")
        await known.screen(ROBIN, "n11")
    check("setup: the suggestion is an update of the task", row(sid)["kind"] == "task_update", row(sid))
    res = await actions.accept_suggestion(ROBIN, sid)
    t = tasks_service.get_task(ROBIN, tid)
    check("accept: the note goes under the task's description and the due date on it",
          res["status"] == "accepted" and "Decide on the dog insurance" in t["description"]
          and t["description"].startswith("Compare two insurers\n") and t["due_date"] == "2031-03-06", (res, t))
    check("…with a message and an Undo", res.get("message", "").startswith("Added to") and res.get("undo_id"), res)
    await undo.run(res["undo_id"])
    t = tasks_service.get_task(ROBIN, tid)
    check("undo: the task is as it was", t["description"] == "Compare two insurers" and not t["due_date"], t)

    with patch.object(judges, "api_key", lambda: ""), \
            patch.object(known.llm, "complete_json", fake_llm(Answers({("insur", "insur"): {"same": 0.5, "matter": 0.9}}), [])):
        sid2 = suggestion(ROBIN, "Ask the vet which insurance covers Pickle", "n12")
        await known.screen(ROBIN, "n12")
    res = await actions.accept_suggestion(ROBIN, sid2, {"as_new": True})
    new_id = (res.get("task_id") or "")
    t2 = tasks_service.get_task(ROBIN, new_id)
    check("a new task instead: the original suggestion becomes its own task",
          res["status"] == "accepted" and t2 and "insurance covers Pickle" in t2["title"], (res, t2))


async def test_answered_meanwhile() -> None:
    """Accepted twice at once: one task. Accepted while Dana compares it: the answer stays."""
    clear(ROBIN)

    async def slow_title(title: str) -> str:
        await asyncio.sleep(0.02)
        return title

    sid = suggestion(ROBIN, "Book the piano tuner", "n30")
    with patch.object(actions.task_titles, "sanitize_task_title", slow_title):
        both = await asyncio.gather(actions.accept_suggestion(ROBIN, sid), actions.accept_suggestion(ROBIN, sid))
    made = [t for t in tasks_service.list_tasks(ROBIN) if "piano tuner" in t["title"]]
    check("accepted twice at once: one task, and the second answers already",
          len(made) == 1 and sorted(bool(r.get("already")) for r in both) == [False, True], (both, made))

    judged = {"same": 0.9, "matter": 0.9}
    was = row(sid)
    stale = {"id": sid, "kind": "task", "payload": was["payload"]}
    old = suggestion(ROBIN, "Tune the piano", "n31")
    for action, item in (("fold", {"type": "task", "id": "t9", "text": "Piano"}), ("update", {"type": "task", "id": "t9", "text": "Piano"}),
                         ("supersede", {"type": "suggestion", "id": old, "text": "Tune the piano"})):
        pending = known.apply(ROBIN, stale, action, item, judged)
        check(f"compared after the user answered ({action}): the answer stays", not pending and row(sid) == was
              and row(old)["status"] == "pending", (row(sid), row(old)))


# --- Choices stay visible -----------------------------------------------------------------------

def test_restore_and_feedback() -> None:
    clear(ROBIN)
    folded = suggestion(ROBIN, "Send the photos to Maya", "n13", status="dismissed")
    with get_db_connection() as conn:
        conn.execute("UPDATE call_suggestions SET result_ref = 'known:task:t9' WHERE id = ?", (folded,))
        conn.commit()
    suggestion(ROBIN, "Pick up the drill from Gal", "n14", status="dismissed")
    fb = call_context.suggestion_feedback(ROBIN)
    check("feedback: what Dana set aside is not the user's decision", not any("photos" in x for x in fb)
          and any("drill" in x for x in fb), fb)
    check("restore: a folded suggestion comes back to pending", actions.restore_suggestion(ROBIN, folded) is True
          and row(folded)["status"] == "pending")


# --- Keeping suggestions current ----------------------------------------------------------------

def test_retire_passed() -> None:
    clear(ROBIN)
    now = clock.now()
    past = (now - datetime.timedelta(days=2))
    ev = suggestion(ROBIN, "Dinner at Noa's", "n15", kind="event", start=(now - datetime.timedelta(hours=3)).strftime("%Y-%m-%dT%H:%M:%S"))
    due = suggestion(ROBIN, "Pay the parking fine", "n16", due_date=past.strftime("%Y-%m-%d"))
    trig = suggestion(ROBIN, "Call the plumber", "n17", triggers={"time": past.strftime("%Y-%m-%d %H:%M")})
    ahead = suggestion(ROBIN, "Renew the gym card", "n18", due_date=(now + datetime.timedelta(days=3)).strftime("%Y-%m-%d"))
    plain = suggestion(ROBIN, "Look at sofas", "n19")
    n = known.retire_passed(ROBIN)
    check("retire: an event that started, a due date gone, a reminder time over a day ago",
          n == 3 and all(row(s)["status"] == "dismissed" and row(s)["result_ref"] == "passed" for s in (ev, due, trig)), n)
    actions.restore_suggestion(ROBIN, due)
    check("…nor one the user brought back", known.retire_passed(ROBIN) == 0 and row(due)["status"] == "pending", row(due))
    check("…not what is still ahead or has no moment", row(ahead)["status"] == "pending" and row(plain)["status"] == "pending")


async def test_task_written_by_the_user() -> None:
    clear(ROBIN)
    calls: List[str] = []
    ans = Answers({("soap", "soap"): {"same": 0.9, "matter": 0.9}})
    with patch.object(judges, "api_key", lambda: ""), patch.object(known.llm, "complete_json", fake_llm(ans, calls)):
        pending = suggestion(ROBIN, "Order two soap pumps for Dad", "n20")
        own = suggestion(ROBIN, "Order soap refills", "n21")
        tid = tasks_service.create_task(ROBIN, title="🧼 Buy a soap dispenser for Dad", task_links=[("call", "n21", "origin")])
        folded = await known.on_task_created(ROBIN, tid)
    check("a task the user writes folds the pending suggestion of the same errand into it",
          folded == 1 and row(pending)["status"] == "dismissed" and row(pending)["result_ref"] == f"known:task:{tid}", row(pending))
    check("…but not the suggestion of the source the task came from", row(own)["status"] == "pending", row(own))
    ans = Answers({("package", "parcel"): {"same": 0.9, "matter": 0.9}})
    with patch.object(judges, "api_key", lambda: ""), patch.object(known.llm, "complete_json", fake_llm(ans, calls)):
        other = suggestion(ROBIN, "Collect the Oak Books package before it is returned", "n22")
        old = suggestion(ROBIN, "Fetch the package from the locker", "n23")
        with get_db_connection() as conn:
            conn.execute("UPDATE call_suggestions SET created_at = datetime('now', '-3 days') WHERE id = ? AND user_id = ?",
                         (old, ROBIN.id))
            conn.commit()
        tid = tasks_service.create_task(ROBIN, title="Pick up the parcel")
        folded = await known.on_task_created(ROBIN, tid)
    check("a pending suggestion of minutes ago with no word in common is judged and folded into the new task",
          folded == 1 and row(other)["result_ref"] == f"known:task:{tid}", row(other))
    check("…one of days ago with no word in common is not asked about",
          row(old)["status"] == "pending" and not [x for x in ans.asked if "locker" in x[0]], ans.asked)


async def test_extraction_points() -> None:
    """The extraction sees what the user has, numbered, and may point at it; screen() takes it from there."""
    from addons.phone.calls import analysis
    clear(ROBIN)
    ins = task(ROBIN, "🐶 Get insurance for the dog")
    old = suggestion(ROBIN, "Buy a gift for Maya's housewarming", "n30")
    ctx = await call_context.gather_context(ROBIN)
    refs = ctx["refs"]
    check("context: open tasks and pending suggestions are numbered (t…, s…) with their ids",
          refs.get("t1", {}).get("id") == ins and refs.get("s1", {}).get("id") == old, refs)
    call_prompt = analysis.build_analysis_prompt(ROBIN, "…", {"contact": "Maya"}, ctx)
    check("the call analysis prompt lists them by number and asks which one an item is about",
          "- t1: 🐶 Get insurance for the dog" in call_prompt and "- s1: Buy a gift for Maya's housewarming" in call_prompt
          and "set about to its number" in call_prompt)
    props = analysis.analysis_schema()["properties"]["action_items"]["items"]["properties"]
    unions = [k for k, v in props.items() if "anyOf" in v or isinstance(v.get("type"), list)]
    check("schema: one pointer field and no more than 11 nullable ones in an action item (a 12th is 'too complex' "
          "for the provider's structured output)", "about" in props and len(unions) <= 11, unions)
    norm = analysis.normalize_analysis({"action_items": [
        {"text": "Compare the two pet insurers", "owner": "me", "kind": "task", "priority": "medium",
         "confidence": 0.9, "about": "T1"},
        {"text": "Something", "owner": "me", "kind": "task", "priority": "medium", "confidence": 0.9,
         "about": "t99"}]}, ctx)
    items = norm["action_items"]
    check("normalize: a number from the list becomes the item it names; an unknown number is dropped",
          items[0].get("about") == {"type": "task", "id": ins} and "about" not in items[1], items)
    rows = suggest.suggestions_from_analysis(ROBIN, {"contact": "Maya"}, norm)
    check("suggestions carry the pointer (points_at: type, id)",
          rows[0]["payload"].get("points_at") == {"type": "task", "id": ins}
          and "points_at" not in rows[1]["payload"], rows)

    t = {"type": "task", "id": ins, "text": "Get insurance for the dog", "state": "open task", "due": ""}
    check("decide: the pointed task, judged unrelated → new (the judge has the last word)",
          known.decide({}, [(t, {"same": 0.1, "matter": 0.2})], pointed=t)[0] == "new")
    check("decide: the pointed task, no judge answered → update (shown, never hidden on the pointer alone)",
          known.decide({}, [(t, None)], pointed=t)[0] == "update")

    # Nothing in common in words: the candidates would miss it; the pointer brings it to the judge.
    ans = Answers({("policy", "insurance"): {"same": 0.8, "matter": 0.9}})
    with patch.object(judges, "api_key", lambda: "ts-key"), patch.object(judges, "send", fake_typesafe(ans)):
        s1 = suggestion(ROBIN, "Sign the policy papers", "n32", points_at={"type": "task", "id": ins})
        await known.screen(ROBIN, "n32")
    check("screen: the pointed task is judged even with no word in common → an update of it",
          ("Sign the policy papers", "Get insurance for the dog") in ans.asked and row(s1)["kind"] == "task_update"
          and row(s1)["payload"]["task_id"] == ins, (ans.asked, row(s1)))

    async def down(*a, **kw):
        raise RuntimeError("judge down")
    with patch.object(judges, "api_key", lambda: "ts-key"), patch.object(judges, "send", down), \
            patch.object(known.llm, "complete_json", down):
        s2 = suggestion(ROBIN, "Pick a wrapping paper", "n33", points_at={"type": "suggestion", "id": old})
        await known.screen(ROBIN, "n33")
    check("screen: judges down, a pointer at a pending suggestion → the newer one supersedes it (both visible)",
          row(old)["status"] == "dismissed" and row(old)["result_ref"] == f"superseded:{s2}"
          and row(s2)["status"] == "pending" and row(s2)["payload"]["known"]["by"] == "extract",
          (row(old), row(s2)))
    with patch.object(judges, "api_key", lambda: "ts-key"), patch.object(judges, "send", down), \
            patch.object(known.llm, "complete_json", down):
        s3 = suggestion(ROBIN, "Water the ferns", "n34", points_at={"type": "task", "id": "not-mine"})
        await known.screen(ROBIN, "n34")
    check("screen: a pointer at something the user does not have is ignored",
          row(s3)["status"] == "pending" and row(s3)["kind"] == "task", row(s3))


async def main() -> None:
    test_candidates()
    test_decide()
    await test_screen_typesafe()
    await test_screen_llm_and_failures()
    await test_isolation()
    await test_accept_update()
    await test_answered_meanwhile()
    test_restore_and_feedback()
    test_retire_passed()
    await test_task_written_by_the_user()
    await test_extraction_points()
    await events.drain()


asyncio.run(main())
print(f"\n{sum(results)}/{len(results)} passed")
if not all(results):
    sys.exit(1)
