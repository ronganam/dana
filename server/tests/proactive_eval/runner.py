"""Runs the samples of messages.yaml, stories.yaml and people.yaml through Dana's own code with a real model and grades
them (grade.py). Everything around the model is a fake: the events of the messaging add-ons, the calendar, the bank, the
mail's text, pushes, the places a style is learned from. The environment is set by run.py (or by the test) before this is
imported."""
from __future__ import annotations

import argparse
import asyncio
import datetime
import fnmatch
import json
import os
import re
import socket
import sys
from email.utils import parseaddr
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Sequence

import litellm
import yaml

from core import db, users
db.migrate()
users.bootstrap()
import addons  # noqa: E402,F401 — registers every addon

from core import access, clock, llm, llm_provider, notify  # noqa: E402
from core.addons import Addon, DraftAsk, StyleItem, StyleSource, store as addon_store  # noqa: E402
from core.db import connection  # noqa: E402
from core.user_rows import Profile  # noqa: E402
from core.users import User  # noqa: E402
from addons.matters import extract, hooks, moments, store, work  # noqa: E402
from addons.phone.drafts import INTENT, ME  # noqa: E402
from addons.style import compose, learner, store as style_store  # noqa: E402
import grade  # noqa: E402
import lookups  # noqa: E402

HERE = Path(__file__).resolve().parent
START = datetime.datetime(2027, 1, 3, 12, 0, tzinfo=clock.get_timezone())       # a Sunday
HOSTS = {"claude": "api.anthropic.com", "openai": "api.openai.com", "gemini": "generativelanguage.googleapis.com"}
UNKNOWN_COST = 0.03     # what a call without a known price or an answer is counted as
BY = {"sms", "app", "whatsapp", "business", "mail", "call"}


# --- Samples --------------------------------------------------------------------------------------------

def load(name: str) -> List[Dict[str, Any]]:
    """The samples of a file, checked.

    Raises:
        ValueError: one is not written as the file's head says.
    """
    data = yaml.safe_load((HERE / f"{name}.yaml").read_text(encoding="utf-8"))
    known = {m["id"]: m for m in yaml.safe_load((HERE / "messages.yaml").read_text(encoding="utf-8"))} if name == "stories" else {}
    if name == "people":
        asks = [a for p in data for a in p["asks"]]
        bad = [a["id"] for a in asks if a["channel"] not in compose.CHANNELS or set(a["want"]) - grade.WANTS or not a["thread"]]
        for a in asks:
            for pattern in [*a["want"].get("never", []), *a["want"].get("must", [])]:
                re.compile(pattern)
        ids = [a["id"] for a in asks]
    else:
        messages = data if name == "messages" else [s["message"] for d in data for s in d["steps"] if isinstance(s.get("message"), dict)]
        bad = [str(m.get("id") or m["text"][:30]) for m in messages if m["by"] not in BY or any(set(w) - grade.WANT_KEYS for w in m.get("want", []))]
        ids = [d["id"] for d in data]
        for d in data if name == "stories" else []:
            for s in d["steps"]:
                if isinstance(s.get("message"), str):
                    s["message"] = known[s["message"]]
    if bad or len(ids) != len(set(ids)):
        raise ValueError(f"{name}.yaml: {bad or 'an id repeats'}")
    return data


def chosen(samples: Sequence[Dict[str, Any]], args: argparse.Namespace) -> List[Dict[str, Any]]:
    return [s for s in samples if fnmatch.fnmatch(s["id"], args.only)
            and (args.set == "all" or bool(s.get("aside")) == (args.set == "aside"))]


# --- The money -------------------------------------------------------------------------------------------

class Stop(BaseException):
    """The limit is reached: nothing more is asked."""


class Purse:
    """Counts what every model call costs, over all runs that share its file, and stops before the limit."""

    def __init__(self, path: Path, limit: float) -> None:
        self.path, self.limit = path, limit
        self.total: float = json.loads(path.read_text())["usd"] if path.is_file() else 0.0
        self.calls: List[Dict[str, Any]] = []
        self.dearest = UNKNOWN_COST
        self.waiting = 0

    def wrap(self, real: Any) -> Any:
        async def call(*a: Any, **kw: Any) -> Any:
            if self.total + self.dearest * (self.waiting + 1) > self.limit:
                raise Stop(f"the limit of ${self.limit:.2f} is reached (${self.total:.3f} spent)")
            purpose = ((kw.get("litellm_metadata") or {}).get("usage") or {}).get("purpose", "")
            self.waiting += 1
            got = None
            try:
                got = await real(*a, **kw)
                return got
            finally:
                self.waiting -= 1
                self._count(got, str(kw.get("model") or ""), purpose)
        return call

    def _count(self, got: Any, model: str, purpose: str) -> None:
        usage = getattr(got, "usage", None)
        try:
            cost = float(litellm.completion_cost(completion_response=got, model=model)) if got is not None else UNKNOWN_COST
        except Exception:
            cost = UNKNOWN_COST
        self.total += cost
        self.dearest = max(self.dearest, cost)
        self.calls.append({"purpose": purpose, "usd": cost, "in": getattr(usage, "prompt_tokens", 0) or 0, "out": getattr(usage, "completion_tokens", 0) or 0})
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(json.dumps({"usd": round(self.total, 6)}))

    def report(self) -> Dict[str, Any]:
        out: Dict[str, Any] = {}
        for p in sorted({c["purpose"] for c in self.calls}):
            mine = [c for c in self.calls if c["purpose"] == p]
            n = len(mine)
            out[p] = {"calls": n, "usd": round(sum(c["usd"] for c in mine), 5), "usd_a_call": round(sum(c["usd"] for c in mine) / n, 6),
                      "in_a_call": round(sum(c["in"] for c in mine) / n), "out_a_call": round(sum(c["out"] for c in mine) / n)}
        return out


def only_reach(host: str) -> None:
    """Every other address fails: nothing but the model is asked."""
    real = socket.getaddrinfo

    def guarded(name: Any, *a: Any, **kw: Any) -> Any:
        plain = name.decode() if isinstance(name, bytes) else str(name)
        if plain != host:
            raise OSError(f"the eval does not reach {plain}")
        return real(name, *a, **kw)
    socket.getaddrinfo = guarded


# --- The world around the messages --------------------------------------------------------------------------

fakes = Addon("eval_fakes", title="Fakes (evals)", description="A calendar, a bank, mail and chats", default_on=False)
_now = [START]
CALENDAR: List[Dict[str, Any]] = []
MONEY: Dict[str, Any] = {}
MAIL: Dict[str, Dict[str, Any]] = {}
WROTE: Dict[str, List[StyleItem]] = {}
RAW: List[Any] = []             # what the model answered, before code looked at it


def go(when: Any) -> None:
    _now[0] = datetime.datetime.fromisoformat(str(when)).replace(tzinfo=clock.get_timezone())


@fakes.provide("calendar_range")
async def _range(user: User, start: Any, end: Any) -> List[Dict[str, Any]]:
    return [e for e in CALENDAR if e["start"] <= end.isoformat() and e["end"] >= start.isoformat()]


@fakes.provide("money_moves")
def _moves(user: User, amount: int, start: Any, end: Any) -> Dict[str, Any]:
    return {"through": MONEY.get("through"), "rows": [
        {"id": f"r{n}", "day": day, "money_in": way == "in", "names": name, "settled": True, "part": False, "currency": "GBP"}
        for n, (sum_, day, way, name) in enumerate(MONEY.get("rows") or []) if round(sum_ * 100) == amount]}


@fakes.provide("mail_text")
async def _mail_text(user: User, message_id: str) -> Any:
    return MAIL.get(message_id)


@fakes.provide("known_names")
def _names(user: User) -> List[str]:
    return ["Noa Levi", "Laura Whitfield", "Ben Ortiz", "Priya Raman", "Marcus Hale", "Emma", "Gal", "נועה", "תום", "דנה", "אייל", "עמית", "עירית"]


@fakes.provide("style_source")
def _source(user: User) -> List[StyleSource]:
    async def items(skip: Any, limit: int) -> List[StyleItem]:
        return WROTE[user.id][:limit]
    return [StyleSource("eval", "Their messages", "What they wrote", items)] if user.id in WROTE else []


def calendar_of(rows: Sequence[Sequence[str]]) -> List[Dict[str, Any]]:
    out = []
    for n, (title, start, *end) in enumerate(rows):
        s = moments.parse(start)
        assert s is not None
        out.append({"id": f"e{n}", "calendar_id": "primary", "title": title, "start": s.begins.isoformat(),
                    "end": (moments.parse(end[0]).begins if end else s.passes).isoformat(), "all_day": not end, "there": "", "words": "",
                    "repeats": False, "shown": True, "declined": False, "free": False, "editable": True})
    return out


async def _no_push(user: User, message: Any) -> Dict[str, bool]:
    return {"push": True}


def person(name: str, pronoun: str = "they", **more: str) -> User:
    user = users.create(name, access.ADMIN, profile=Profile(pronoun=pronoun, prompt_name=name, currency="ILS", **more))
    for addon in ("eval_fakes", "matters", "style"):
        if not addon_store.is_connected(user, addon):
            addon_store.connect(user, addon)
    return user


async def arrive(user: User, ref: str, m: Mapping[str, Any]) -> None:
    """A message comes in as its add-on tells of it, and is read."""
    at, who, text = clock.now().isoformat(), str(m["from"]), str(m["text"]).strip()
    if m["by"] in ("whatsapp", "business"):
        await hooks.chat_came(user, {"message_id": ref, "chat": who, "chat_id": f"{who}@c.us", "sender": who, "chat_kind": "person",
                                     "business": m["by"] == "business", "at": at, "from_me": False, "text": text})
    elif m["by"] == "mail":
        name, address = parseaddr(who)
        MAIL[ref] = {"subject": m["subject"], "text": text, "from_name": name, "from_email": address, "thread_id": f"t{ref}", "at": at}
        await hooks.mail_came(user, {"message_id": ref, "thread_id": f"t{ref}", "from_name": name, "from_email": address, "subject": m["subject"],
                                     "snippet": " ".join(text.split())[:180], "labels": "INBOX"})
    elif m["by"] == "call":
        await hooks.call_came(user, {"call_id": ref, "person_id": "", "person": who, "title": m["subject"], "summary": text, "action_items": []})
    else:
        sms = m["by"] == "sms"
        await hooks.notifications_came(user, {"items": [{
            "id": ref, "package": "com.example.sms" if sms else f"com.example.{ref}", "app": "Messages" if sms else who, "sender": who if sms else "",
            "conversation": "", "title": who if sms else m.get("subject", ""), "text": text, "posted_at": at, "is_group": False,
            "category": "other", "from_person": 0.0}]})
    await work.read_waiting(user)


def why_not(user: User, ref: str) -> str:
    """Why nothing was asked about a message ("" when it was)."""
    with connection() as conn:
        r = conn.execute("SELECT state, reason FROM matter_queue WHERE user_id = ? AND ref = ?", (user.id, ref)).fetchone()
    return "left out in code" if r is None else r["reason"] if r["state"] in (store.LEFT, store.FAILED) else ""


def told(user: User) -> set:
    """Every alarm there is or was."""
    return {grade.alarm(f["key"]) for f in store.flags(user, states=(store.CURRENT, store.GONE))}


# --- Matters ---------------------------------------------------------------------------------------------

async def one_message(m: Mapping[str, Any]) -> Dict[str, Any]:
    """One message in an empty calendar: what is followed, what is said at once, and for one with nothing in it also
    what is said in the month after."""
    user = person("Robin")
    CALENDAR.clear()
    MONEY.clear()
    RAW.clear()
    go(m.get("at") or START.strftime("%Y-%m-%dT%H:%M"))
    with users.acting_as(user):
        await arrive(user, m["id"], m)
        raw = [r for p, r in RAW if p == extract.READ]
        # A parcel they wrote is delivered is listed as closed and never spoken of: with nothing wanted, only open ones count.
        found = [e.matter for e in store.entries(user, (store.OPEN, store.CLOSED) if m["want"] else (store.OPEN,))]
        must, may = grade.due_alarms(m["want"], clock.now())
        got = grade.records_of(m["want"], found)
        for days in (4, 12, 30) if not m["want"] else ():
            _now[0] = START + datetime.timedelta(days=days)
            await work.review(user, calendar=True, every_day=True)
        false, missed = grade.alarm_faults(told(user), must, may)
    return {"id": m["id"], "aside": bool(m.get("aside")), "wanted": sum(not w.get("optional") for w in m["want"]), "right": got.right, "off": got.off,
            "missed": got.missed, "extra": got.extra, "asked": len(raw), "why": why_not(user, m["id"]), "false_alarms": false,
            "missed_alarms": missed, "raw": raw}


async def one_story(s: Mapping[str, Any]) -> Dict[str, Any]:
    user = person("Robin")
    CALENDAR.clear()
    MONEY.clear()
    RAW.clear()
    go(START.strftime("%Y-%m-%dT%H:%M"))
    seen: set = set()
    with users.acting_as(user):
        for n, step in enumerate(s["steps"]):
            if "at" in step:
                go(step["at"])
            if "calendar" in step:
                CALENDAR[:] = calendar_of(step["calendar"])
            if "money" in step:
                MONEY.update(step["money"])
            if "message" in step:
                await arrive(user, f"{s['id']}-{n}", step["message"])
            await work.review(user, calendar=True, every_day=True)
            seen |= told(user)
        matters = [f"{e.matter.state} {grade.describe(e.matter)}" for e in store.entries(user, (store.OPEN, store.CLOSED))]
    names, want = [name for name, _ in seen], list(s["alarms"])
    for name in list(want):
        if name in names:
            names.remove(name)
            want.remove(name)
    return {"id": s["id"], "aside": bool(s.get("aside")), "wanted": len(s["alarms"]), "false_alarms": names, "missed_alarms": want, "matters": matters,
            "raw": [r for _, r in RAW]}


# --- Style -----------------------------------------------------------------------------------------------

TABLES = ("style_sources", "style_measures", "style_cards", "style_examples")


def _items(p: Mapping[str, Any]) -> List[StyleItem]:
    out: List[StyleItem] = []
    base = datetime.datetime.now(datetime.timezone.utc)
    for register in ("chat", "mail"):
        for chat in p.get("wrote" if register == "chat" else "mails") or []:
            for text in chat["texts"]:
                at = (base - datetime.timedelta(minutes=37 * len(out) + 5)).isoformat(timespec="seconds")
                out.append(StyleItem(f"i{len(out)}", at, str(text).strip(), chat["to"], chat["to"], register))
    return out


async def learned(user: User, p: Mapping[str, Any], path: Optional[Path]) -> Dict[str, Any]:
    """Learn how ``p`` writes, or take what an earlier run learned from ``path``."""
    kept = json.loads(path.read_text(encoding="utf-8")) if path and path.is_file() else {}
    if p["name"] not in kept:
        WROTE[user.id] = _items(p)
        style_store.turn_on(user, "eval", "Their messages")
        await learner.learn_once(user)
        with connection() as conn:
            kept[p["name"]] = {t: [{k: r[k] for k in r.keys() if k not in ("id", "user_id")}
                                   for r in conn.execute(f"SELECT * FROM {t} WHERE user_id = ?", (user.id,))] for t in TABLES}
        if path:
            path.write_text(json.dumps(kept, ensure_ascii=False, indent=1), encoding="utf-8")
        return kept[p["name"]]
    with connection() as conn:
        for t in TABLES:
            for row in kept[p["name"]][t]:
                conn.execute(f"INSERT INTO {t} (user_id, {', '.join(row)}) VALUES (?{', ?' * len(row)})", (user.id, *row.values()))  # scoped: user_id
        conn.commit()
    return kept[p["name"]]


def asked(a: Mapping[str, Any]) -> DraftAsk:
    """What prepared answers would ask for (addons/phone/drafts.py)."""
    thread = tuple(tuple(line.split(": ", 1)) for line in a["thread"])
    return DraftAsk(a["channel"], a["to"], a["to"], INTENT, thread=thread, own=tuple(t for who, t in thread if who == ME), facts=tuple(a.get("facts") or ()))


async def one_draft(user: User, a: Mapping[str, Any]) -> Dict[str, Any]:
    ask = asked(a)
    with users.acting_as(user):
        draft = await compose.write(user, ask)
    options = [(o.label, o.text) for o in draft.options] if draft else []
    missing = list(draft.missing) if draft else []
    given = "\n".join([*(t for _, t in ask.thread), *ask.facts])
    return {"id": a["id"], "aside": bool(a.get("aside")), "to": a["to"], "asked": a["thread"][-1], "options": options, "missing": missing,
            "faults": grade.draft_faults(a["want"], options, missing, given)}


# --- Running --------------------------------------------------------------------------------------------

def show(rows: Sequence[Mapping[str, Any]], args: argparse.Namespace, line: Any) -> None:
    for r in rows:
        if not r["aside"] or args.show_aside:
            line(r)
    hidden = sum(r["aside"] for r in rows)
    if hidden and not args.show_aside:
        print(f"({hidden} kept aside: only counted)")


def message_line(r: Mapping[str, Any]) -> None:
    bad = [f"OFF {x}" for x in r["off"]] + [f"MISSED {x} ({r['why'] or ('dropped' if any(a.get('records') for a in r['raw']) else 'model gave nothing')})"
                                            for x in r["missed"]] + [f"EXTRA {x}" for x in r["extra"]] \
        + [f"FALSE ALARM {x}" for x in r["false_alarms"]] + [f"NO ALARM {x}" for x in r["missed_alarms"]]
    print(f"{r['id']:<26} {'ok' if not bad else '; '.join(bad)}")


def story_line(r: Mapping[str, Any]) -> None:
    bad = [f"FALSE ALARM {x}" for x in r["false_alarms"]] + [f"NO ALARM {x}" for x in r["missed_alarms"]]
    print(f"{r['id']:<32} {'ok' if not bad else '; '.join(bad) + ' | ' + ' | '.join(r['matters'])}")


def draft_line(r: Mapping[str, Any]) -> None:
    print(f"\n{r['id']}  {'ok' if not r['faults'] else '!! ' + '; '.join(r['faults'])}\n  < {r['asked']}")
    for label, text in r["options"]:
        print(f"  {label}> {text}")
    print(f"  missing: {r['missing']}")


async def run_part(args: argparse.Namespace) -> List[Dict[str, Any]]:
    rows: List[Dict[str, Any]] = []
    try:
        for n in range(args.runs):
            if args.part == "matters":
                for m in chosen(load("messages"), args):
                    rows.append({**await one_message(m), "run": n})
            elif args.part == "stories":
                for s in chosen(load("stories"), args):
                    rows.append({**await one_story(s), "run": n})
            elif args.part == "lookups":
                user = person("Robin", "he", other_names="רובין", languages="he, en")
                rows += [{**r, "run": n} for r in await lookups.run(user, chosen(lookups.load(), args))]
            else:
                for p in load("people"):
                    mine = chosen(p["asks"], args)
                    if not mine:
                        continue
                    user = person(p["name"], p["pronoun"], other_names=p["other_names"], languages=p["languages"])
                    card = await learned(user, p, Path(args.cards) if args.cards else None)
                    for c in card["style_cards"] if n == 0 else []:
                        print(f"--- {p['name']}, {c['register']}/{c['language']}\n{c['text']}\nwords: {c['words']}")
                    for a in mine:
                        rows.append({**await one_draft(user, a), "run": n})
    except Stop as e:
        print(f"STOPPED: {e}")
    return rows


def summary(part: str, rows: Sequence[Mapping[str, Any]]) -> Dict[str, Any]:
    """The totals, of the samples used for tuning and of those kept aside."""
    out: Dict[str, Any] = {}
    for name, mine in (("tuning", [r for r in rows if not r["aside"]]), ("aside", [r for r in rows if r["aside"]])):
        if part == "matters":
            out[name] = {"with_records": grade.totals([r for r in mine if r["wanted"]]), "nothing_in_them": grade.totals([r for r in mine if not r["wanted"]])}
        elif part == "stories":
            out[name] = {"stories": len(mine), "alarms": sum(r["wanted"] for r in mine), "false_alarms": sum(len(r["false_alarms"]) for r in mine),
                         "missed_alarms": sum(len(r["missed_alarms"]) for r in mine)}
        else:
            out[name] = {"answers" if part == "lookups" else "drafts": len(mine), "without_a_fault_code_can_see": sum(not r["faults"] for r in mine)}
    return out


async def main(args: argparse.Namespace, provider: str) -> int:
    models = dict(llm_provider.PROVIDERS[provider].models)
    models.update({k: v for k, v in (("fast", args.fast), ("balanced", args.balanced)) if v})
    os.environ.update(BACKGROUND_MODEL=models["fast"], MODEL=models["balanced"])
    only_reach(HOSTS[provider])
    purse = Purse(Path(args.spent), args.limit)
    litellm.acompletion = purse.wrap(litellm.acompletion)
    setup()
    rows = await run_part(args)
    show(rows, args, {"matters": message_line, "stories": story_line, "style": draft_line, "lookups": lookups.line}[args.part])
    result = {"part": args.part, "models": models, "summary": summary(args.part, rows), "calls": purse.report()}
    for name, sums in result["summary"].items():
        for kind, values in (sums.items() if args.part == "matters" else [("", sums)]):
            print(f"{name} {kind}: ".replace(" :", ":") + ", ".join(f"{k} {v}" for k, v in values.items()))
    for purpose, cost in result["calls"].items():
        print(f"{purpose}: " + ", ".join(f"{k} {v}" for k, v in cost.items()))
    print(f"spent so far: ${purse.total:.4f} of ${args.limit:.2f}")
    if args.out:
        Path(args.out).write_text(json.dumps({**result, "rows": rows}, ensure_ascii=False, indent=1), encoding="utf-8")
    return 0


def setup() -> None:
    """Put the fakes in place, and keep what the model answers to look at."""
    clock.now = lambda: _now[0]
    notify.send = _no_push
    real = llm.complete_json

    async def heard(*a: Any, **kw: Any) -> Any:
        got = await real(*a, **kw)
        RAW.append((kw.get("purpose"), got))
        return got
    llm.complete_json = heard


if __name__ == "__main__":
    sys.exit("start tests/proactive_eval/run.py")
