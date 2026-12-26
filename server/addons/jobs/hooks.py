"""What the jobs addon gives the rest of Dana (docs/jobs.md):

- the tick (every 30 s, per user): due checks, the day-before-due wake, queued wakes, the invariant, waits
  reconciled, the one nudge (``runner.tick``);
- Now's "Needs you": a card per job that needs the user (``job:<id>``): an open approval (approve / deny /
  open), an open choice (open), or Dana's question (answer: opens the job); answered by ``now_action("job")``;
- once a day, Dana's offer to take one of the user's tasks (``offers.py``): a card that waits
  (``joboffer:<id>``: accept / dismiss "Not this one");
- the morning briefing: one line per job that needs the user;
- providers: ``jobs_summary`` (``whats_up``: the active jobs in a few words) and ``job_title`` (Watching's
  "Part of the job <title>").
"""

import datetime
import logging
from typing import Any, Dict, List, Optional

from core import cards
from core.addons import BriefingContext, Card, NowContext, Section
from core.users import User
from addons.jobs import offers, payloads, runner, service, store
from addons.jobs.addon import addon

logger = logging.getLogger(__name__)

TICK = datetime.timedelta(seconds=30)
MAX_NOW = 12


@addon.job(every=TICK)
async def jobs_tick(user: User) -> int:
    return await runner.tick(user)


# --- Now ----------------------------------------------------------------------------------------------

def now_card(user: User, job: Dict[str, Any]) -> Optional[Card]:
    """The job's "Needs you" card, None when it does not need the user."""
    if not payloads.needs_user(user, job):
        return None
    source = f"Job · {job['title']}"
    ref = {"type": "job", "id": str(job["id"])}
    open_job = cards.action("open", "Open job", client=True)
    p = payloads.pending(user, job)
    if p is not None and p["kind"] == "approval":
        card = p["card"] or {}
        blocks = [{"type": "text", "text": cards.clip(card["body"], 600)}] if card.get("body") else []
        return Card(id=f"job:{job['id']}", kind="job", source=source, title=cards.clip(p["question"], 160), why="",
                    primary=cards.action("approve", card.get("yes") or "Approve", {"call_id": p["call_id"]}),
                    secondary=[cards.action("deny", card.get("no") or "Deny", {"call_id": p["call_id"]}), open_job],
                    schedulable=False, ref=ref, blocks=blocks)
    if p is not None:
        blocks = [{"type": "facts", "label": "Options", "items": [cards.clip(o, 80) for o in p["options"][:6]]}]
        return Card(id=f"job:{job['id']}", kind="job", source=source, title=cards.clip(p["question"], 160), why="",
                    primary=cards.action("open", "Open job", client=True), secondary=[], schedulable=False,
                    ref=ref, blocks=blocks if p["options"] else [])
    return Card(id=f"job:{job['id']}", kind="job", source=source,
                title=cards.clip(job["ask"] or "Dana needs you for this job", 160), why=job["state"] or "",
                primary=cards.action("answer", "Answer", client=True), secondary=[open_job], schedulable=False,
                ref=ref, about="jobs.waiting")


@addon.now_cards(order=15)
def job_cards(user: User, ctx: NowContext) -> List[Card]:
    out = []
    for job in store.list_for(user, (store.ACTIVE,)):
        card = now_card(user, job)
        if card is not None:
            out.append(card)
    return out[:MAX_NOW]


@addon.now_action("job")
async def act_on_job(user: User, job_id: str, action: str, args: Dict[str, Any],
                     now: datetime.datetime) -> Dict[str, Any]:
    """``approve`` / ``deny`` the job's open approval (``args.call_id``); the rest open the job (client)."""
    from core import followup
    from core.runs import SessionBusyError
    job = store.get(user, job_id)
    if job is None:
        raise cards.ActError("Job not found", 404)
    if action not in ("approve", "deny"):
        raise cards.ActError(f"'{action}' isn't an action for a job")
    try:
        run = followup.answer(user, job["session_id"], action, call_id=str(args.get("call_id") or ""), device="now")
    except followup.Gone as e:
        raise cards.ActError(str(e), 409)
    except SessionBusyError:
        raise cards.ActError("Dana is working on it.", 409)
    except ValueError as e:
        raise cards.ActError(str(e))
    return cards.result("Approved" if action == "approve" else "Declined", run_id=run.run_id,
                        session_id=job["session_id"], open=f"/jobs/{job['id']}")


# --- "I can take this one" (offers.py) ---------------------------------------------------------------------

@addon.job(daily="10:30")
async def offer_a_task(user: User) -> int:
    return 1 if await offers.look(user) else 0


@addon.now_cards(order=62)
def offer_cards(user: User, ctx: NowContext) -> List[Card]:
    """The task Dana offers to take: what she would do first and what she needs. It waits, it never asks."""
    o = offers.waiting(user)
    if o is None:
        return []
    why = f"Dana would first: {o['first_step']}" + (f" · She needs from you: {o['needs']}" if o["needs"] else "")
    return [Card(id=f"joboffer:{o['id']}", kind="job_offer", source="Jobs",
                 title=f"I can take this one: {cards.clip(o['title'], 130)}", why=why,
                 primary=cards.action("accept", "Yes"), secondary=[cards.action("dismiss", "Not this one")],
                 schedulable=False, can_wait=True, ref={"type": "task", "id": o["task_id"]})]


@addon.now_action("joboffer")
async def act_on_offer(user: User, offer_id: str, action: str, args: Dict[str, Any],
                       now: datetime.datetime) -> Dict[str, Any]:
    """``accept`` makes the job and starts it; ``dismiss``: never this task again."""
    offer = offers.get(user, offer_id) if offers.is_on(user) else None
    if offer is None or offer["state"] != offers.OPEN:
        raise cards.ActError("No such offer.", 404)
    if action == "dismiss":
        paused = offers.decline(user, offer)
        return cards.result("Dana won't offer tasks for a month; you can change that in Jobs" if paused
                            else "Not this one; you can change that in Jobs")
    if action != "accept":
        raise cards.ActError(f"'{action}' isn't an action for an offer")
    try:
        job = offers.accept(user, offer)
    except service.JobError as e:
        raise cards.ActError(str(e), e.status)
    return cards.result("Dana is on it", open=f"/jobs/{job['id']}")


# --- The briefing ---------------------------------------------------------------------------------------

@addon.briefing("jobs", counts=("jobs_need_you",), rank=30)
def briefing_section(user: User, ctx: BriefingContext) -> Optional[Section]:
    """One line per job that needs the user."""
    jobs = [j for j in service.summary(user) if j["needs_you"]]
    if not jobs:
        return None
    points = [f"Job {j['title']}: {j['ask'] or 'needs you'}" for j in jobs[:5]]
    return Section(data={"need_you": [{"id": j["id"], "title": j["title"], "ask": j["ask"]} for j in jobs]},
                   points=points, counts={"jobs_need_you": len(jobs)})


# --- Providers --------------------------------------------------------------------------------------------

@addon.provide("jobs_summary")
def jobs_summary(user: User) -> List[Dict[str, Any]]:
    """The active jobs (those that need the user first): id, title, chip, state, ask, due, needs_you."""
    return service.summary(user)


@addon.provide("job_title")
def job_title(user: User, job_id: Any) -> Optional[str]:
    """The title of ``user``'s job (None: not theirs)."""
    job = store.get(user, job_id)
    return job["title"] if job else None
