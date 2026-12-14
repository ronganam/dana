"""The job's own prompt, rebuilt on every turn in its session (docs/jobs.md, "The job's own prompt"), and
the card a job's chat shows. Everything that may hold others' words (goal, state, ask, next, waits, the
timeline) is framed with ``core.text.untrusted``, so every job turn counts as one that read others' text:
any tool that acts outside Dana asks first, whatever started the turn."""

from typing import Any, Dict, Optional

from core import clock
from core.addons import ContextRequest
from core.text import untrusted
from core.users import User
from addons.jobs import payloads, store
from addons.jobs.addon import addon

TIMELINE_LINES = 30

RULES = """How you work on a job:
- Move the job forward with your tools: find what you need (mail, messages, calls, the calendar, money, people, the web), prepare what the user must decide, do what you are allowed to.
- Anything that sends, pays, books or deletes asks the user first; write the message in full so they can approve it as it is.
- Before you write to someone, read the whole conversation with them, the user's own messages too: if the user already answered or did it, update the job and reply NOTHING_NEW.
- Before you call a tool that asks the user (a send, a payment, a booking), call update_job first, in its own step: the state, next and waiting_on as they will be while the user decides. A tool that asks ends the turn.
- Before you ask the user whether something happened (a visit, a payment, a refund, a delivery), look for it yourself: money (search_transactions: a payment to the person or the shop is a sign it happened), mail, messages. As soon as a payment or refund is expected (an amount, a payee), wait_for it, so it wakes the job when it shows up.
- Before you finish, call update_job: state (the facts in one line), next, and when to look again: check_at and/or wait_for (with until when it should have happened by then). Set waiting_on; with "you", say exactly what you need in ask. Put what you learned in done; your tool actions are recorded by themselves. Add new constraints the user gives to goal.
- When the goal is reached, close the job with an outcome (money, dates, what was kept). When it can't be done, tell the user and close it stopped with why. Never close a job because the user hasn't answered yet: keep waiting_on "you"; Dana reminds them once by itself, so don't set a check_at just to ask again.
- Never wait_for the user's own answer: whatever they say about the job wakes it.
- Your reply is what the user is told: the news first, one or two plain sentences: what you did, decided or need, in the language the user wrote to you in (whatever language you write to others in). Never repeat what someone else wrote. No news: reply NOTHING_NEW and one line why. Asking again what you already asked, or saying you are still waiting, is not news: reply NOTHING_NEW.
- Never make up facts, people, prices or dates; ask the user instead.
- This chat is the job's: update_job changes this job (no job argument needed); never start another job from here."""


def _lines(user: User, job: Dict[str, Any]) -> str:
    now = clock.now()
    out = [f"Goal: {job['goal']}"]
    if job["state"]:
        out.append(f"Where it stands: {job['state']}")
    if job["waiting_on"]:
        out.append("Waiting on: " + ("the user" if job["waiting_on"] == "you" else "someone else"))
    if job["ask"]:
        out.append(f"Asked the user: {job['ask']}")
    if job["next_text"]:
        when = store.parse_local(job["next_when"])
        out.append(f"Next: {job['next_text']}" + (f" ({store.local(when)[:16]})" if when else ""))
    check = store.parse_local(job["check_at"])
    if check is not None:
        out.append(f"Looks again: {store.local(check)[:16]}: {job['check_why'] or 'see how it is going'}")
    open_waits = store.waits(user, job["id"], (store.WAITING,))
    for w in open_waits:
        until = store.parse_local(w["until"])
        out.append(f"Waiting for (wait {w['id']}): {w['condition']}" + (f" until {store.local(until)[:16]}" if until else ""))
    timeline = payloads.timeline(user, job, now, limit=TIMELINE_LINES)
    if timeline:
        out.append("What happened so far (newest first):")
        for step in timeline:
            at = payloads._utc_parse(step["at"])
            stamp = at.astimezone(now.tzinfo).strftime("%Y-%m-%d %H:%M") if at else ""
            extra = f" ({step['outcome']})" if step["outcome"] else ""
            detail = f": {step['detail']}" if step["detail"] else ""
            out.append(f"- {stamp} {step['kind']}{extra}: {step['text']}{detail}")
    return "\n".join(out)


def prompt(user: User, job: Dict[str, Any]) -> str:
    now = clock.now()
    head = [f"JOB (this chat is where you work on one of the user's jobs; now is {now.strftime('%A %Y-%m-%d %H:%M')})",
            f"Job {job['id']}: {job['title']} ({job['status']})"]
    if job["due"]:
        head.append(f"Due: {job['due']} ({payloads.due_label(job['due'], now)})")
    if job["status"] != store.ACTIVE:
        head.append(f"Closed: {job['outcome']}")
    return "\n".join(head) + "\n\n" + untrusted("job", _lines(user, job)) + "\n\n" + RULES


@addon.context("job")
def job_context(user: User, ref_id: str, req: ContextRequest) -> Optional[str]:
    job = store.get(user, ref_id)
    return prompt(user, job) if job else None


@addon.context_card("job")
def job_card(user: User, ref_id: str) -> Dict[str, Any]:
    job = store.get(user, ref_id)
    if job is None:
        raise LookupError("Job not found")
    c = payloads.card(user, job)
    return {"kind": "job", "ref_id": str(job["id"]), "call_id": None, "emoji": "💼", "title": job["title"][:80],
            "subtitle": " · ".join(x for x in (c["chip"]["label"], job["state"]) if x)[:160],
            "quick_prompts": ["Where does this stand?", "What do you need from me?", "Check now"]}

