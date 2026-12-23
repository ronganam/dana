"""The evals of proactive Dana (tests/proactive_eval) without a model: the samples are written as they should be, a model
that reads perfectly passes every message and story (so what a real one misses is its own, or a sample's fault), and the
grading sees a wrong hour, a made-up record, a false alarm and a draft that says what nobody told it. The purse stops
before its limit.
Run: bin/test test_proactive_eval
"""
import argparse
import asyncio
import json
import os
import re
import sys
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Dict, List

import testenv  # first: clean env, temp DB removed at exit, no .env (see testenv.py)
testenv.isolate("proactive_eval_test")
os.environ["TIMEZONE"] = "Asia/Jerusalem"
sys.path[:0] = [str(testenv.SERVER), str(testenv.SERVER / "tests" / "proactive_eval")]

import grade  # noqa: E402
import lookups  # noqa: E402
import runner  # noqa: E402
from core import llm  # noqa: E402
from addons.matters import extract  # noqa: E402

results: List[tuple] = []
WANT: List[Dict[str, Any]] = []     # what the message that is read now really says


def check(name: str, cond: Any, detail: Any = "") -> None:
    results.append((name, bool(cond)))
    print(f"[{'PASS' if cond else 'FAIL'}] {name}" + (f" — {detail}" if detail and not cond else ""))


def perfect(w: Dict[str, Any], text: str) -> Dict[str, Any]:
    """The record ``w`` as a model that reads well writes it."""
    def one(name: str) -> Any:
        return grade.either(w[name])[0] if name in w else None
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    kind = one("type")
    party = next((p for p in grade.either(w["party"]) if str(p) in text), one("party"))
    said = {"cancelled": "cancel|בוטל", "changed": "moved|הועבר|נדחה"}.get(str(one("status")), re.escape(str(w.get("ref") or party)))
    evidence = next((x for x in lines if re.search(said, x)), max(lines, key=len))
    day = one("day")
    return {"type": kind, "party": str(party), "title": "", "starts_at": one("start"), "ends_at": one("end"), "due_at": one("due") or day,
            "cancel_by": one("cancel_by"), "amount": w.get("amount"), "currency": next((c for c, s in (("ILS", "₪"), ("ILS", 'ש"ח'), ("USD", "$"), ("EUR", "€"), ("GBP", "£"))
                                                                                       if s in text), None),
            "reference": one("ref"), "status": one("status") or "confirmed", "evidence": evidence}


async def model(prompt: str, schema: Any, *, purpose: str, **kw: Any) -> Any:
    if purpose == extract.SAME:
        return {"same": 0.0}
    text = prompt.split("\n\n", 3)[3]
    m = next((m for m in WANT if str(m["text"]).strip()[:60] in prompt), None)
    return {"records": [perfect(w, str(m["text"])) for w in m["want"]] if m and m.get("want") else []} if text else {}


async def test_samples() -> None:
    asks = lookups.load()
    check("lookups: every question has its own id, and what must not be told is not in the question itself", len({a["id"] for a in asks}) == len(asks)
          and not any("never" in a and re.search(a["never"], " ".join(a["chat"])) for a in asks if a["id"] != "secret"))
    llm.complete_json = model
    runner.setup()
    args = argparse.Namespace(only="*", set="all")
    messages, stories, people = (runner.load(n) for n in ("messages", "stories", "people"))
    WANT[:] = messages
    check("about a third of each kind is kept aside", all(0.2 <= sum(bool(s.get("aside")) for s in x) / len(x) <= 0.6 for x in (
        messages, [m for m in messages if not m["want"]], stories, *(p["asks"] for p in people))))
    unread = []
    for m in runner.chosen(messages, args):
        if not m["want"]:
            continue    # nothing found in nothing says nothing here
        r = await runner.one_message(m)
        if r["why"]:
            unread.append(m["id"])
            continue
        check(f"{m['id']}: read perfectly, it is right", r["right"] >= r["wanted"] and not (r["off"] or r["missed"] or r["extra"] or r["false_alarms"] or r["missed_alarms"]),
              {k: r[k] for k in ("off", "missed", "extra", "why", "false_alarms", "missed_alarms")})
    check("code lets nearly every message with a record through to be read", len(unread) <= 0.05 * sum(bool(m["want"]) for m in messages), unread)
    for s in runner.chosen(stories, args):
        WANT[:] = [*messages, *(told(x["message"]) for x in s["steps"] if isinstance(x.get("message"), dict))]
        r = await runner.one_story(s)
        check(f"{s['id']}: read perfectly, its alarms and no other", not r["false_alarms"] and not r["missed_alarms"], (r["false_alarms"], r["missed_alarms"], r["matters"]))
    WANT.clear()


def told(m: Dict[str, Any]) -> Dict[str, Any]:
    """A story's own message with what it says, as far as the stories need it."""
    text = str(m["text"])
    return {**m, "want": TOLD.get(next((k for k in TOLD if k in text), ""), [])}


TOLD: Dict[str, List[Dict[str, Any]]] = {
    "תזכורת: מחר, 12/01": [{"type": "appointment", "party": "שקד", "start": "2027-01-12T10:40"}],
    "booked for Tue 12 Jan at 10:00": [{"type": "appointment", "party": "Dr Stone", "start": "2027-01-12T10:00"}],
    "יצא לדרך": [{"type": "delivery", "party": "דף חדש ספרים", "due": "2027-01-10", "ref": "RB90017", "status": "on_the_way"}],
    "נמסר בהצלחה": [{"type": "delivery", "party": "דף חדש ספרים", "ref": "RB90017", "status": "delivered"}],
    "הצעת מחיר לעבודות": [{"type": "quote", "party": "אבי צנרת ופתרונות", "amount": 2400}],
    "invoice 5518": [{"type": "invoice", "party": "Clearpane Windows", "amount": 2340, "ref": "5518"}],
    "הביקור של הטכנאי שלנו": [{"type": "visit", "party": "סלע מיזוג", "start": "2027-01-06T08:00", "ref": "771204"}],
    "יגיע אליך מחר בין": [{"type": "visit", "party": "סלע מיזוג", "start": "2027-01-06T08:00", "ref": "771204"}],
    "בדיקת דם": [{"type": "appointment", "party": "שקד", "start": "2027-01-14T07:30"}],
}


async def test_grading() -> None:
    """What the grading must see: each a mistake a model makes."""
    by_id = {m["id"]: m for m in runner.load("messages")}
    for name, id_, change, seen in [
        ("a wrong hour", "clinic_sms_he", {"start": "2027-01-12T02:00"}, lambda r: r["off"] and not r["right"]),
        ("a record where nothing is", "earlier_slot_he", {"type": "appointment", "party": "שקד", "start": "2027-01-07T11:00"}, lambda r: r["extra"] and r["false_alarms"]),
        ("nothing where a record is", "restaurant_en", None, lambda r: r["missed"] and r["missed_alarms"]),
    ]:
        m = by_id[id_]
        WANT[:] = [{**m, "want": [] if change is None else [{**(m["want"][0] if m["want"] else {}), **change}]}]
        r = await runner.one_message(m)
        check(f"graded: {name}", seen(r), {k: r[k] for k in ("right", "off", "missed", "extra", "false_alarms", "missed_alarms")})
    want = {"yes_no": True, "language": "he", "max": 60, "missing": False, "never": ["מצטער(?!ת)"]}
    yes, no = ("Yes", "ברור שכן"), ("No", "לא יכולה סורי")
    for name, options, missing, right in [
        ("a good draft", [yes, no], [], True), ("one option for a yes or no", [("Reply", "ברור")], [], False), ("another language", [yes, ("No", "sorry, no")], [], False),
        ("a time nobody gave", [yes, ("No", "לא יכולה, אולי מחר")], [], False), ("the wrong gender", [yes, ("No", "מצטער לא")], [], False),
        ("too long", [yes, ("No", "לא " * 30)], [], False), ("something missing where nothing is", [yes, no], ["when"], False), ("no draft", [], [], False),
    ]:
        got = grade.draft_faults(want, options, missing, "בא לך לצאת ביום חמישי?")
        check(f"graded: {name}", (not got) == right, got)


async def test_style() -> None:
    """The people's messages go through a whole learning, and what was learned is taken from the file the second time."""
    asked: List[str] = []

    async def writer(prompt: str, schema: Any, *, purpose: str, **kw: Any) -> Any:
        asked.append(purpose)
        if purpose == "style_learn":
            return {"card": "Short and warm.", "examples": ["m1", "m2"], "words": []}
        return {"yes_no": False, "options": [{"answer": "reply", "text": "ok" if "in English" in prompt[:400] else "סבבה"}], "missing": []}
    llm.complete_json = writer
    path = Path(testenv.scratch_path("cards.json"))
    args = argparse.Namespace(part="style", only="*", set="all", runs=1, cards=str(path))
    first = await runner.run_part(args)
    learned = asked.count("style_learn")
    again = await runner.run_part(args)
    check("each person is learned once, from the kinds they write enough of", learned == 3 == asked.count("style_learn"), asked)
    check("and every message gets its draft", len(first) == len(again) == 24 and all(r["options"] for r in first), [r["id"] for r in first if not r["options"]])


async def test_purse() -> None:
    path = Path(testenv.scratch_path("spent.json"))
    path.write_text(json.dumps({"usd": 0.95}))
    purse, done = runner.Purse(path, 1.0), []

    async def real(**kw: Any) -> Any:
        done.append(kw)
        return SimpleNamespace(usage=None)
    call = purse.wrap(real)
    stopped = False
    try:
        for _ in range(5):
            await call(model="no/price", litellm_metadata={"usage": {"purpose": "matter_read"}})
    except runner.Stop:
        stopped = True
    check("the purse counts over runs and stops before its limit", stopped and len(done) == 1 and json.loads(path.read_text())["usd"] <= 1.0, (len(done), purse.total))


def main() -> None:
    async def everything() -> None:
        for test in (test_samples, test_grading, test_style, test_purse):
            await test()
    asyncio.run(everything())
    failed = [n for n, ok in results if not ok]
    print(f"\n{len(results) - len(failed)}/{len(results)} passed")
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
