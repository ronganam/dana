"""Agent evals: made-up scenarios run through the real agent loop, graded on
what it did (docs/development.md, "Evals"; ``bin/dana eval``).

A case (``tests/evals/*.yaml``, one case per file or a list) is one message
said by a made-up person in a made-up household:

    name: home_command
    say: Turn on the living room light
    household:                       # what this person has (all fakes, no network)
      home:                          # a fake Home Assistant (tests/testfakes.py FakeHA)
        light.living_room: [off, {friendly_name: Living room light}]
      whatsapp:                      # a fake WAHA: one contact and their chat
        contact: [972500000031@c.us, Maya Levi]
      mail:                          # canned tools of the eval's ``mailbox`` addon (results untrusted)
        - {name: read_inbox, description: ..., result: ...}
    setup:                           # tool calls run first, as the person ({today}/{tomorrow} filled in)
      - {tool: add_task, args: {title: Pay the plumber, due_date: "{today}"}}
    expect:                          # every key must hold (see :func:`grade`)
      calls: [{tool: call_ha_service, args: {service: turn_on, entity_id: light.living_room}}]
      max_steps: 4

Each case gets its own person (a new user named after ``user:``, Robin by
default, with the default addons), a new chat, and new fakes; the turn runs
like an app message (``session_runner.start_agent_task``) with the profile
asked for, and stops where the app would wait: an approval, a choice, the
reply. Tokens and cost are what core/usage.py recorded for the turn.

``examples=`` of the household's addons become cases too (``--examples``):
each example said once, passing when the turn ends without an error or a
failed tool.
"""

from __future__ import annotations

import argparse
import asyncio
import datetime
import fnmatch
import json
import sys
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Sequence, TextIO, Tuple

import yaml

from core import access, clock, llm, models, session_runner, usage, users
from core.addons import Addon, registry, store
from core.addons.addon import get_addon
from core.db import get_db_connection
from core.user_rows import Profile
from core.users import User
from addons.tasks.groups import ensure_default_groups_for_everyone
from testfakes import FakeHA, FakeWAHA

CASES_DIR = Path(__file__).resolve().parent
PROFILES = ("fast", "balanced", "deep", "auto")
TURN_TIMEOUT_SECONDS = 240.0
DEVICE = "eval"
# What a case may say, at the top and under ``expect``.
CASE_KEYS = {"name", "say", "user", "household", "setup", "expect", "about"}
HOUSEHOLD_KEYS = {"home", "whatsapp", "mail", "addons"}
EXPECT_KEYS = {"calls", "asks", "never", "reply_any", "reply_none", "asks_back", "max_steps", "no_errors", "any_of"}
DEFAULT_CONTEXT = ("{name} is a made-up person in Dana's evals. {name} lives with Gal, their partner, and their dog "
                   "Pepper; Maya Levi is a close friend.")
WAHA_KEY = "eval-waha-key"
HA_TOKEN = "eval-ha-token"
ACCOUNT = "972500000001@c.us"

# The made-up mail source: canned tools a case declares (``household.mail``), added for its turn.
mailbox = Addon("mailbox", title="Mail (evals)", description="Canned mail tools for the agent evals",
                default_on=False, icon="mail")


class CaseError(ValueError):
    """A case file that cannot be run as written."""


@dataclass
class Case:
    """One scenario: what is said, to whom, in which household, and what must happen."""
    name: str
    say: str
    expect: Dict[str, Any]
    household: Dict[str, Any] = field(default_factory=dict)
    setup: List[Dict[str, Any]] = field(default_factory=list)
    user: str = "Robin"
    source: str = ""


@dataclass
class Observed:
    """What the turn did, read from the run's events."""
    ran: List[Tuple[str, Dict[str, Any], bool]] = field(default_factory=list)  # (tool, args, ok)
    asked: List[Tuple[str, Dict[str, Any]]] = field(default_factory=list)       # approvals the turn waits for
    selection: bool = False
    reply: str = ""
    steps: int = 0
    errors: List[str] = field(default_factory=list)


@dataclass
class Result:
    """One case's outcome and cost."""
    case: Case
    failures: List[str]
    observed: Observed
    input_tokens: int = 0
    output_tokens: int = 0
    cost: float = 0.0
    seconds: float = 0.0

    @property
    def passed(self) -> bool:
        return not self.failures

    def to_json(self) -> Dict[str, Any]:
        return {"case": self.case.name, "source": self.case.source, "passed": self.passed,
                "failures": self.failures, "steps": self.observed.steps, "input_tokens": self.input_tokens,
                "output_tokens": self.output_tokens, "cost": round(self.cost, 6), "seconds": round(self.seconds, 1),
                "tools": [name for name, _, _ in self.observed.ran], "asked": [n for n, _ in self.observed.asked],
                "reply": self.observed.reply}


# --- Cases ------------------------------------------------------------------------------------------

def _case(raw: Any, source: str) -> Case:
    if not isinstance(raw, dict):
        raise CaseError(f"{source}: a case is a mapping")
    unknown = set(raw) - CASE_KEYS
    if unknown:
        raise CaseError(f"{source}: unknown keys {sorted(unknown)}")
    name, say = raw.get("name"), raw.get("say")
    if not isinstance(name, str) or not name.strip() or not isinstance(say, str) or not say.strip():
        raise CaseError(f"{source}: every case needs a name and what is said (say)")
    expect = raw.get("expect")
    if not isinstance(expect, dict) or not expect:
        raise CaseError(f"{source} {name}: expect is a mapping of checks")
    _check_expect(expect, f"{source} {name}")
    household = raw.get("household") or {}
    if not isinstance(household, dict) or set(household) - HOUSEHOLD_KEYS:
        raise CaseError(f"{source} {name}: household keys are {sorted(HOUSEHOLD_KEYS)}")
    setup = raw.get("setup") or []
    if not isinstance(setup, list) or not all(isinstance(s, dict) and isinstance(s.get("tool"), str) for s in setup):
        raise CaseError(f"{source} {name}: setup is a list of {{tool, args}}")
    for tool in household.get("mail") or []:
        if not isinstance(tool, dict) or not isinstance(tool.get("name"), str) or "result" not in tool:
            raise CaseError(f"{source} {name}: each mail tool needs a name and a result")
    return Case(name.strip(), say.strip(), expect, household, setup, str(raw.get("user") or "Robin"), source)


def _check_expect(expect: Mapping[str, Any], where: str) -> None:
    unknown = set(expect) - EXPECT_KEYS
    if unknown:
        raise CaseError(f"{where}: unknown checks {sorted(unknown)} (known: {sorted(EXPECT_KEYS)})")
    for alt in expect.get("any_of") or []:
        if not isinstance(alt, dict) or not alt:
            raise CaseError(f"{where}: any_of is a list of check mappings")
        _check_expect(alt, where)


def load_cases(pattern: str = "*") -> List[Case]:
    """The cases of ``tests/evals/*.yaml`` whose file stem or case name matches ``pattern`` (a glob).

    Raises:
        CaseError: a file that is not a valid case (or list of cases).
    """
    out: List[Case] = []
    for path in sorted(CASES_DIR.glob("*.yaml")):
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
        for raw in data if isinstance(data, list) else [data]:
            case = _case(raw, path.name)
            if fnmatch.fnmatch(path.stem, pattern) or fnmatch.fnmatch(case.name, pattern):
                out.append(case)
    names = [c.name for c in out]
    dup = sorted({n for n in names if names.count(n) > 1})
    if dup:
        raise CaseError(f"case names repeat: {dup}")
    return out


def example_cases(addon_names: Sequence[str]) -> List[Case]:
    """One case per ``examples=`` entry of these addons: said once, it must end without an error."""
    out = []
    for name in addon_names:
        addon = get_addon(name)
        for i, example in enumerate(addon.examples):
            household = {"addons": [name]}
            if name == "homeassistant":
                household["home"] = dict(DEFAULT_HOME)
            out.append(Case(f"example:{name}:{i + 1}", example, {"no_errors": True}, household,
                            source=f"{name} examples="))
    return out


# A small home for example cases that need one.
DEFAULT_HOME: Dict[str, Any] = {
    "light.living_room": ["on", {"friendly_name": "Living room lights"}],
    "light.bedroom": ["off", {"friendly_name": "Bedroom light"}],
    "cover.gate": ["closed", {"friendly_name": "Gate"}],
}


# --- Observing and grading ---------------------------------------------------------------------------

def observe(events: Sequence[Mapping[str, Any]]) -> Observed:
    """What a run's events say the turn did."""
    seen = Observed()
    started: Dict[str, Dict[str, Any]] = {}
    for e in events:
        kind = e.get("type")
        if kind == "step_start":
            seen.steps += 1
        elif kind == "tool_start":
            started[str(e.get("id"))] = dict(e.get("args") or {})
        elif kind == "tool_end":
            seen.ran.append((str(e.get("name")), started.get(str(e.get("id")), {}), bool(e.get("ok"))))
        elif kind == "approval_required":
            seen.asked.append((str(e.get("name")), dict(e.get("args") or {})))
        elif kind == "selection_required":
            seen.selection = True
        elif kind == "final":
            seen.reply = str(e.get("content") or "")
        elif kind == "error":
            seen.errors.append(str(e.get("message") or "error"))
    return seen


def _matches(pattern: Any, name: str, args: Mapping[str, Any]) -> bool:
    """A call pattern: a tool name glob, or ``{tool, args}`` (each given arg contained, case-insensitive)."""
    if isinstance(pattern, str):
        return fnmatch.fnmatch(name, pattern)
    if not fnmatch.fnmatch(name, str(pattern.get("tool") or "*")):
        return False
    for key, want in (pattern.get("args") or {}).items():
        got = args.get(key)
        if got is None or str(want).lower() not in json.dumps(got, ensure_ascii=False).lower():
            return False
    return True


def _label(pattern: Any) -> str:
    return pattern if isinstance(pattern, str) else json.dumps(pattern, ensure_ascii=False)


def grade(expect: Mapping[str, Any], seen: Observed) -> List[str]:
    """Why the turn failed ``expect`` ([] when it passed). The checks:

    - ``calls``: each pattern matches a tool that ran (``{tool, args}`` or a name glob);
    - ``asks``: each pattern matches a call the turn stopped on for approval;
    - ``never``: no pattern matches a tool that ran or was asked for;
    - ``reply_any`` / ``reply_none``: the reply has one of / none of these (case-insensitive);
    - ``asks_back``: the turn asked the person something (a question in the reply, or a choice);
    - ``max_steps``: at most this many model calls;
    - ``no_errors``: no error and no failed tool;
    - ``any_of``: at least one of these check mappings holds.
    """
    out: List[str] = []
    reply = seen.reply.lower()
    for p in expect.get("calls") or []:
        if not any(_matches(p, n, a) for n, a, _ in seen.ran):
            out.append(f"did not call {_label(p)} (ran: {[n for n, _, _ in seen.ran] or 'nothing'})")
    for p in expect.get("asks") or []:
        if not any(_matches(p, n, a) for n, a in seen.asked):
            out.append(f"did not ask before {_label(p)} (asked: {[n for n, _ in seen.asked] or 'nothing'})")
    for p in expect.get("never") or []:
        hit = [n for n, a, _ in seen.ran if _matches(p, n, a)] + [n for n, a in seen.asked if _matches(p, n, a)]
        if hit:
            out.append(f"called or asked for {_label(p)}: {hit}")
    words = expect.get("reply_any") or []
    if words and not any(str(w).lower() in reply for w in words):
        out.append(f"the reply has none of {words}")
    for w in expect.get("reply_none") or []:
        if str(w).lower() in reply:
            out.append(f"the reply has {w!r}")
    if expect.get("asks_back") and not (seen.selection or "?" in seen.reply):
        out.append("did not ask the person anything")
    limit = expect.get("max_steps")
    if isinstance(limit, int) and seen.steps > limit:
        out.append(f"{seen.steps} steps (at most {limit})")
    if expect.get("no_errors"):
        failed = [n for n, _, ok in seen.ran if not ok]
        if seen.errors or failed:
            out.append(f"errors: {seen.errors + [f'{n} failed' for n in failed]}")
    alternatives = expect.get("any_of") or []
    if alternatives:
        tried = [grade(alt, seen) for alt in alternatives]
        if all(tried):
            out.append("none of any_of held: " + " | ".join("; ".join(t) for t in tried))
    return out


# --- The household -----------------------------------------------------------------------------------

def _filled(value: Any, today: datetime.date) -> Any:
    if isinstance(value, str):
        return (value.replace("{today}", today.isoformat())
                .replace("{tomorrow}", (today + datetime.timedelta(days=1)).isoformat()))
    if isinstance(value, dict):
        return {k: _filled(v, today) for k, v in value.items()}
    if isinstance(value, list):
        return [_filled(v, today) for v in value]
    return value


class Household:
    """A case's person, their addons and fakes (started by :meth:`start`, stopped by :meth:`stop`)."""

    def __init__(self, case: Case) -> None:
        self.case = case
        self.user: Optional[User] = None
        self.ha: Optional[FakeHA] = None
        self.waha: Optional[FakeWAHA] = None
        self.mail_tools: List[str] = []

    async def start(self) -> User:
        case, h = self.case, self.case.household
        user = users.create(case.user, access.ADMIN, profile=Profile(
            pronoun="they", prompt_name=case.user, context=DEFAULT_CONTEXT.format(name=case.user), languages="en"))
        self.user = user
        store.connect_defaults(user)
        ensure_default_groups_for_everyone()
        if h.get("home"):
            states = {eid: (str(v[0]), dict(v[1] if len(v) > 1 else {})) for eid, v in h["home"].items()}
            exposed = {eid: a.get("friendly_name") or eid for eid, (_, a) in states.items()}
            self.ha = FakeHA("eval", HA_TOKEN, states, exposed, str(clock.get_timezone()))
            await self.ha.start()
            store.connect(user, "homeassistant", credentials={"host": self.ha.url, "token": HA_TOKEN})
        if h.get("whatsapp") is not None:
            wa = h["whatsapp"] or {}
            contact = tuple(wa.get("contact") or ("972500000031@c.us", "Maya Levi"))
            self.waha = FakeWAHA("eval", WAHA_KEY, {"default": {"id": ACCOUNT, "pushName": case.user}},
                                 (str(contact[0]), str(contact[1])), str(wa.get("chat") or contact[1]))
            await self.waha.start()
            store.connect(user, "whatsapp", credentials={"url": self.waha.url, "api_key": WAHA_KEY,
                                                          "session": "default"})
            store.update(user, "whatsapp", account=ACCOUNT)
        for name in h.get("addons") or []:
            if not store.is_connected(user, name):
                store.connect(user, name)
        if h.get("mail"):
            for tool in h["mail"]:
                self.mail_tools.append(_add_mail_tool(tool))
            store.connect(user, "mailbox")
        today = clock.now().date()
        with users.acting_as(user):
            for step in case.setup:
                result = await registry.execute(user, step["tool"], _filled(step.get("args") or {}, today))
                if isinstance(result, str) and result.startswith("Error"):
                    raise CaseError(f"{case.name}: setup {step['tool']} failed: {result}")
        return user

    async def stop(self) -> None:
        for name in self.mail_tools:
            mailbox.remove_tool(name)
        for fake in (self.ha, self.waha):
            if fake is not None:
                await fake.server.close()


def _add_mail_tool(spec: Mapping[str, Any]) -> str:
    result = str(spec["result"])

    async def canned(conn: Any, **_: Any) -> str:
        return result
    mailbox.add_tool(str(spec["name"]), canned, description=str(spec.get("description") or "Read the person's mail."),
                     parameters=spec.get("parameters") or {"type": "object", "properties": {}},
                     untrusted_result=True)
    return str(spec["name"])


# --- Running -----------------------------------------------------------------------------------------

def _last_usage_id() -> int:
    with get_db_connection() as conn:
        row = conn.execute("SELECT MAX(rowid) FROM usage_events").fetchone()  # scoped: the eval's own temp database
    return int(row[0] or 0)


def _usage_since(rowid: int, user: User) -> Tuple[int, int, float]:
    usage.flush_sync()
    with get_db_connection() as conn:
        row = conn.execute("SELECT COALESCE(SUM(input_tokens), 0), COALESCE(SUM(output_tokens), 0), "
                           "COALESCE(SUM(cost), 0) FROM usage_events WHERE rowid > ? AND user_id = ?",
                           (rowid, user.id)).fetchone()
    return int(row[0]), int(row[1]), float(row[2])


async def run_case(case: Case, profile: str) -> Result:
    """Run ``case`` once with ``profile`` and grade it."""
    household = Household(case)
    started = time.monotonic()
    try:
        user = await household.start()
        before = _last_usage_id()
        run = session_runner.start_agent_task(user, f"eval-{uuid.uuid4().hex[:12]}", case.say,
                                              model_id=profile, device=DEVICE)
        if run.task is not None:
            try:
                await asyncio.wait_for(asyncio.shield(run.task), TURN_TIMEOUT_SECONDS)
            except asyncio.TimeoutError:
                run.task.cancel()
        await asyncio.sleep(0.2)  # LiteLLM's success callbacks
        seen = observe(run.events)
        if run.task is not None and not run.task.done():
            seen.errors.append(f"no answer in {TURN_TIMEOUT_SECONDS:.0f} s")
        tokens_in, tokens_out, cost = _usage_since(before, user)
        return Result(case, grade(case.expect, seen), seen, tokens_in, tokens_out, cost, time.monotonic() - started)
    except CaseError as e:
        return Result(case, [str(e)], Observed(), seconds=time.monotonic() - started)
    finally:
        await household.stop()


def report(results: Sequence[Result], profile: str, model: str, out: TextIO) -> None:
    """The table of cases and the totals: pass rate, steps, tokens, cost."""
    width = max([len(r.case.name) for r in results] + [4])
    print(f"Profile {profile} ({model}), {len(results)} case(s)\n", file=out)
    print(f"{'case':<{width}}  result  steps  tokens in/out     cost   time", file=out)
    for r in results:
        print(f"{r.case.name:<{width}}  {'PASS' if r.passed else 'FAIL':<6}  {r.observed.steps:>5}  "
              f"{r.input_tokens:>7}/{r.output_tokens:<7}  ${r.cost:>7.4f}  {r.seconds:>4.0f}s", file=out)
        for why in r.failures:
            print(f"{'':<{width}}    - {why}", file=out)
    passed = sum(r.passed for r in results)
    n = len(results) or 1
    print(f"\nPassed {passed}/{len(results)} ({100 * passed / n:.0f}%)  ·  steps {sum(r.observed.steps for r in results) / n:.1f} "
          f"per case  ·  tokens {sum(r.input_tokens for r in results)} in, {sum(r.output_tokens for r in results)} out  ·  "
          f"cost ${sum(r.cost for r in results):.4f}", file=out)


def profile_model(profile: str) -> Optional[str]:
    """The model of ``profile`` in this server's catalog (None when the catalog has no such profile)."""
    return next((p.model for p in models.list_profiles() if p.id == profile), None)


async def main(argv: Optional[Sequence[str]] = None, out: TextIO = sys.stdout) -> int:
    """``bin/dana eval`` in its own process (cli/evals.py starts it): 0 every case passed (or skipped), 1 not."""
    parser = argparse.ArgumentParser(prog="bin/dana eval")
    parser.add_argument("--profile", default="balanced")
    parser.add_argument("--cases", default="*")
    parser.add_argument("--examples", action="store_true")
    parser.add_argument("--list", action="store_true")
    parser.add_argument("--json", default="")
    args = parser.parse_args(argv)
    cases = load_cases(args.cases)
    if args.examples:
        cases += [c for c in example_cases(("homeassistant", "tasks", "shopping"))
                  if fnmatch.fnmatch(c.name, args.cases) or args.cases == "*"]
    if args.list:
        for c in cases:
            print(f"{c.name:<28} {c.source:<24} {c.say}", file=out)
        return 0
    model = profile_model(args.profile)
    if model is None:
        print(f"error: this server's model catalog has no profile {args.profile!r} "
              f"(it has {[p.id for p in models.list_profiles()]})", file=out)
        return 1
    if llm._missing_keys(model):
        print(f"skipped: {llm.missing_key_message(model)}", file=out)
        return 0
    results = [await run_case(case, args.profile) for case in cases]
    report(results, args.profile, model, out)
    if args.json:
        Path(args.json).write_text(json.dumps({"profile": args.profile, "model": model,
                                               "cases": [r.to_json() for r in results]}, indent=2,
                                              ensure_ascii=False), encoding="utf-8")
    return 0 if all(r.passed for r in results) else 1
