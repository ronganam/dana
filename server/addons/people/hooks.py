"""The people addon's background work and composer hooks (docs/people.md):

- every ``PEOPLE_BRIEF_INTERVAL_SECONDS`` (600): refresh people briefs;
- daily at 05:10: proposals to fill people in from their calls (``proposals.refresh``);
- the Now card asking about one proposal a day, and pending proposals in the weekly review;
- context chat for ``person``;
- global search over the user's people;
- morning briefing (birthdays, the pinned people not talked to in a while) and weekly review (drifting people + ``reach_out``);
- providers: ``person_cards_for_text`` (meeting context cards), ``known_names`` (names to mask: docs/style.md),
  ``spoken_words`` (names the user says: core/spoken_words.py).
"""

import datetime
import logging
import re
from typing import Any, Dict, List, Optional, Sequence

from core import authorship, briefing as briefings, cards
from core.addons import BriefingContext, Card, ContextRequest, Hit, NowContext, Section, Soon, helpers, may_see, store
from core.db import connection
from core.users import User
from addons.people import briefs, cadence, detail, proposals, store as people_store
from addons.people.addon import addon
from addons.people.values import BRIEF_INTERVAL, norm_name, norm_phone

logger = logging.getLogger(__name__)


@addon.job(every=datetime.timedelta(seconds=BRIEF_INTERVAL), delay=30)
async def refresh_briefs(user: User) -> int:
    return await briefs.refresh_briefs(user)


@addon.job(daily="05:10")
async def refresh_proposals(user: User) -> int:
    return proposals.refresh(user)


@addon.now_cards(order=70)
def proposal_card(user: User, ctx: NowContext) -> List[Card]:
    key, today = proposals.today_key()
    if key in ctx.hidden or not may_see(cadence.CALLS_AND_MESSAGES):  # made from calls: not for an app without them
        return []
    p = proposals.card_proposal(user, today)
    if not p:
        return []
    return [Card(id=key, kind="person_proposal", source="People · from your calls", title=proposals.card_title(p),
                 why=p["reason"], primary=cards.action("accept", "Save", {"proposal_id": p["id"]}),
                 secondary=[cards.action("dismiss", "Not right", {"proposal_id": p["id"]}),
                            cards.action("later", "Not today")],
                 schedulable=False, can_wait=True, ref={"type": "person", "id": p["person_id"]},
                 blocks=[{"type": "facts", "label": p["field"].capitalize(), "items": [p["value"]]}],
                 extra={"proposal": p})]


@addon.now_action(proposals.CARD_PREFIX)
async def act_proposal_card(user: User, ref: str, action: str, args: Dict[str, Any],
                            now: datetime.datetime) -> Dict[str, Any]:
    item_id = f"{proposals.CARD_PREFIX}:{ref}"
    if action == "later":
        until = (now + datetime.timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0)
        return cards.result("Not today", cards.hide_with_undo(user, item_id, until, "Not today"))
    pid = str(args.get("proposal_id") or "")
    try:
        if action == "accept":
            out = proposals.accept(user, pid, args.get("value"))
            return cards.result(f"Saved to {out['person']['name']}", out["undo_id"], proposal=out["proposal"])
        if action == "dismiss":
            out = proposals.dismiss(user, pid)
            return cards.result("Dismissed · it stays on their page", out["undo_id"], proposal=out["proposal"])
    except LookupError as e:
        raise cards.ActError(str(e), 404)
    except ValueError as e:
        raise cards.ActError(str(e))
    raise cards.ActError(f"'{action}' isn't an action for a proposal")


@addon.context_card("person")
def person_card(user: User, ref_id: str) -> Dict[str, Any]:
    return detail.chat_context(user, ref_id)


@addon.context("person")
def person_context(user: User, ref_id: str, req: ContextRequest) -> Optional[str]:
    return detail.context_prompt(user, ref_id)


@addon.search
def search_people(user: User, q: str, limit: int) -> List[Hit]:
    qn = norm_name(q)
    qp = norm_phone(q) if re.search(r"\d{3}", q or "") else ""
    out: List[Hit] = []
    with connection() as conn:
        phones: Dict[str, List[str]] = people_store.phones_by_person(conn, user) if qp else {}
        for r in people_store.rows(conn, user, include_hidden=False):
            names = people_store.names_of(r)
            hit_name = qn and any(qn in n for n in names)
            hit_phone = qp and any(qp in p for p in phones.get(r["id"], []))
            hit_rel = qn and qn in norm_name(r["relation"])
            if not (hit_name or hit_phone or hit_rel):
                continue
            score = max((helpers.match_score(n, qn) for n in names), default=0.5) if hit_name else 1.0
            out.append(Hit("person", r["id"], r["name"], r["relation"] or "Person", score=score + 0.1))
    return sorted(out, key=lambda h: -h.score)[:limit]


@addon.briefing("people", default={"birthdays": [], "reach_out": []}, rank=50)
def briefing_people(user: User, ctx: BriefingContext) -> Section:
    """Birthdays today and soon; ``reach_out``: the pinned people the user has not talked to for longer than usual."""
    try:
        everyone = cadence.list_people(user, sort="recent")
    except Exception as e:
        logger.debug(f"Briefing people failed: {e}")
        return Section({"birthdays": [], "reach_out": []})
    # A name a connected app wrote says so: the briefing's prompt frames it (core/authorship.py).
    bdays = [authorship.item_of(p, {"id": p["id"], "name": p["name"], "in_days": p["birthday_in_days"]},
                                people_store.TEXT_COLUMNS)
             for p in everyone if p.get("birthday_in_days") is not None and p["birthday_in_days"] <= max(briefings.REACH)]
    bdays.sort(key=lambda b: b["in_days"])
    drifting = sorted((p for p in everyone if p["pinned"] and p["stats"]["drifting"]),
                      key=lambda p: -(p["stats"]["contact_days"] or 0))
    reach = [authorship.item_of(p, {"id": p["id"], "name": p["name"]}, people_store.TEXT_COLUMNS) for p in drifting[:2]]
    return Section({"birthdays": bdays, "reach_out": reach},
                   points=[*(f"{b['name']}'s birthday today" for b in bdays if b["in_days"] == 0),
                           *(f"You have not talked to {r['name']} in a while" for r in reach[:1])],
                   soon=[Soon(str(b["id"]), f"{b['name']}'s birthday",
                              (ctx.now.date() + datetime.timedelta(days=b["in_days"])).isoformat()) for b in bdays if b["in_days"]])


@addon.review("people", title="People to reach out to")
def review_people(user: User, ctx: BriefingContext) -> Section:
    items: List[Dict[str, Any]] = []
    try:
        for p in cadence.list_people(user, sort="drifting")[:3]:
            st = p["stats"]
            # a name or relation a connected app wrote says so: the prompts frame it (core/authorship.py)
            items.append(authorship.item_of(p, {
                "ref": p["id"], "type": "person", "title": p["name"], "why": "drifting",
                "facts": [f"last contact {st['days_since']} days ago",
                          f"usually every ~{st['typical_gap_days']} days", p.get("relation") or ""]},
                people_store.TEXT_COLUMNS, title="name", facts="relation"))
    except Exception as e:
        logger.debug(f"Review people failed: {e}")
    try:
        for p in proposals.list_proposals(user)[:5]:
            items.append({"ref": p["id"], "type": "person_proposal", "title": proposals.card_title(p),
                          "why": "proposal", "facts": [p["reason"], f"{p['field']}: {p['value']}"]})
    except Exception as e:
        logger.debug(f"Review people proposals failed: {e}")
    return Section(items=items)


@addon.review_action("person_proposal", ("accept", "dismiss"), primary=False)
async def apply_review_proposal(user: User, item: Dict[str, Any], action: str, decision: Dict[str, Any],
                                today: datetime.date) -> str:
    if action == "accept":
        out = proposals.accept(user, item["ref"])
        return f"saved to {out['person']['name']}"
    proposals.dismiss(user, item["ref"])
    return "dismissed"


@addon.review_action("person", ("reach_out", "keep"), primary=False)
async def apply_review_person(user: User, item: Dict[str, Any], action: str, decision: Dict[str, Any],
                              today: datetime.date) -> str:
    from addons.tasks import groups as task_groups, service as tasks_service, titles as task_titles
    store.require(user, tasks_service.ADDON)
    due = helpers.valid_future_date(decision.get("due_date"), today) or helpers.next_weekday(today, 6).isoformat()
    title = await task_titles.sanitize_task_title(f"📞 Reach out to {item['title']}")
    g = task_groups.find_group(user, "Personal")
    group_id = g["id"] if g else await task_titles.resolve_task_group(user, "Personal", title)
    # A name a connected app wrote stays that app's words in the task made from it (core/authorship.py).
    carries = {authorship.MARKS: {"title": item["app_id"]}} if item.get("app_id") and "title" in (
        item.get("app_columns") or ()) else None
    return tasks_service.create_task(user, title=title, priority="low", due_date=due, triggers="{}",
                                     group_id=group_id, task_links=[("person", item["ref"], "origin")], carries=carries)


@addon.provide("person_cards_for_text")
def person_cards_for_text(user: User, texts: Sequence[str], limit: int = 2) -> List[Dict[str, Any]]:
    pids: List[str] = []
    for text in texts:
        for pid in people_store.mentioned_in(user, text):
            if pid not in pids:
                pids.append(pid)
    out = []
    for pid in pids[:limit]:
        c = detail.card(user, pid)
        if c and (c["last_call"] or c["points"] or c["open"]):
            out.append(c)
    return out


@addon.provide("people_fill_from_contacts")
def fill_from_contacts(user: User) -> int:
    """Fill ``user``'s people from their Google Contacts copy (0 without ``contacts``)."""
    from addons.contacts import store as contacts_store
    from addons.people import activity as people_activity
    if not people_store.has_people(user) or not contacts_store.has_contacts(user):
        return 0
    linked = 0
    recheck = False
    with connection() as conn:
        contacts = {c["id"]: c for c in contacts_store.all_contacts(user, conn)}
        by_number = contacts_store.by_number(user, conn)
        numbers = people_store.phones_by_person(conn, user)
        for person in people_store.rows(conn, user):
            matches: List[str] = []
            for number in numbers.get(person["id"], []):
                matches += [rid for rid in by_number.get(number, []) if rid not in matches]
            current = person["contact_resource"]
            chosen = current if current in matches else matches[0] if len(matches) == 1 else ""
            if not chosen:
                if current and current not in contacts:
                    people_store.unlink_contact(conn, user, person["id"])
                linked += 1 if current in contacts else 0
                continue
            contact = contacts[chosen]
            recheck = people_store.fill_from_contact(
                conn, user, person, resource=chosen, name=contact["name"],
                phones=contacts_store.numbers_of(contact),
                birthday=contact["birthday"], emails=[e["value"] for e in contact["emails"]]) or recheck
            linked += 1
        if recheck:
            people_activity.recheck_unmatched(conn, user)
        conn.commit()
    return linked


@addon.provide("people_forget_contacts")
def forget_contacts(user: User) -> None:
    people_store.unlink_contacts(user)


@addon.provide("known_names")
def known_names(user: User) -> List[str]:
    """Every name the user's people go by (How you write takes them out of what it keeps)."""
    with connection() as conn:
        return [n for r in people_store.rows(conn, user) for n in people_store.names_of(r)]


@addon.provide("spoken_words")
def spoken_words(user: User) -> List[str]:
    """The user's people as they name them, the ones they were last in touch with first."""
    return [n for p in cadence.list_people(user, sort="pinned", limit=60) for n in (p["name"], *p["aliases"])]
