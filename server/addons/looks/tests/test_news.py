"""What each add-on says when Dana goes over everything (``@addon.news``, docs/looks.md), on the demo household and made-up
accounts (Robin's friends are Gal, Maya and Noa): all of them run; a reminder with a date near is always there and is news
three days before; what collides in the calendar is said first; whose turn it is in a chat; nothing twice; no ads; and
every id in brackets is of a name an add-on's tool takes.
Run: bin/test test_news
"""

import asyncio
import datetime
import inspect
import os
import re
import types
from typing import Any, Dict, List, Tuple
from unittest.mock import patch

from cryptography.fernet import Fernet

import testenv  # first: clean env, temp DB removed at exit, no .env (see testenv.py)
testenv.isolate("news_test")
os.environ["DANA_ADDON_DIRS"] = ""
os.environ["CREDENTIALS_KEY"] = Fernet.generate_key().decode()

import addons  # noqa: E402,F401 — registers every addon
from core import clock, db, demo, users  # noqa: E402
from core.addons import News, NewsContext, registry, store  # noqa: E402
from core.addons.addon import all_addons  # noqa: E402
from core.db import connection  # noqa: E402
from addons.calendar import client as calendar_client, events  # noqa: E402
from addons.gmail import tools as gmail  # noqa: E402
from addons.homeassistant import client as ha, home_map  # noqa: E402
from addons.jobs import store as jobs  # noqa: E402
from addons.knowledge import entries, projects  # noqa: E402
from addons.ops import tools as ops  # noqa: E402
from addons.telegram_account import client as tg  # noqa: E402
from addons.travel import news as travel_news, places, plan  # noqa: E402
from addons.travel.plan import Trip  # noqa: E402
from addons.watches import store as watches  # noqa: E402
from addons.whatsapp import client as waha, messages, news as whatsapp_news  # noqa: E402

db.migrate()
users.bootstrap()
store.connect_first_admin_defaults()
failures = 0
NOW = clock.now().replace(hour=12, minute=0, second=0, microsecond=0)
SINCE = NOW - datetime.timedelta(hours=5)


def check(name: str, cond: object, detail: object = "") -> None:
    global failures
    print(f"[{'PASS' if cond else 'FAIL'}] {name}" + (f" — {detail}" if detail and not cond else ""))
    failures += 0 if cond else 1


def at(days: float = 0, hour: int = 12, minute: int = 0) -> datetime.datetime:
    return (NOW + datetime.timedelta(days=days)).replace(hour=hour, minute=minute)


async def said(user: users.User, since: datetime.datetime = SINCE, now: datetime.datetime = NOW) -> Dict[str, News]:
    out = {}
    for h in registry.hooks("news", user):
        with users.acting_as(user):
            got = h.func(user, NewsContext(now, since))
            out[h.addon] = (await got if inspect.isawaitable(got) else got) or News()
    return out


# --- Made-up accounts ---------------------------------------------------------------------------------

def event(id_: str, title: str, start: datetime.datetime, minutes: int, location: str = "", **more: Any) -> Dict[str, Any]:
    return {"id": id_, "title": title, "start": start.isoformat(), "end": (start + datetime.timedelta(minutes=minutes)).isoformat(), "all_day": False,
            "location": location, "attendees": [], "calendar_id": "robin@example.com", "free": False, "online": False, "description": "",
            "created": "", "updated": "", **more}


EVENTS = [
    event("ev-parents", "Parents' evening", at(1, 18), 60, "Maple School"),
    event("ev-dentist", "Dentist", at(1, 18, 30), 30, "Noga Clinic", created=(NOW - datetime.timedelta(hours=1)).isoformat()),
    event("ev-parents-2", "Parents' evening", at(1, 18), 60, "Maple School", calendar_id="family@example.com"),
    event("ev-class", "Pottery", at(2, 17), 60, "Studio Nine"),
    event("ev-dinner", "Dinner with Maya", at(2, 18, 5), 90, "Garden Restaurant", attendees=["Maya"]),
    event("ev-call", "Team call", at(3, 10), 60, online=True),
    event("ev-focus", "Focus time", at(3, 10), 120, free=True),
    event("ev-flight", "Flight", at(4, 5, 30), 120),
    {**event("ev-trip", "Trip", at(5), 0), "start": at(5).date().isoformat(), "end": at(7).date().isoformat(), "all_day": True},
]
GAL, GROUP = "15555550120@c.us", "15555550120-1@g.us"


def chat(jid: str, name: str, hours: float, **more: Any) -> Dict[str, Any]:
    return {"id": jid, "name": name, "lastMessage": {"timestamp": (NOW - datetime.timedelta(hours=hours)).timestamp(), "fromMe": False, "body": "later"}, **more}


async def wa_chats(conn: Any) -> List[Dict[str, Any]]:
    return [chat(GAL, "Gal", 1), chat(GROUP, "Friday football", 2), chat("15555550121@c.us", "Maya", 30),
            chat("15555550122@c.us", "Noa", 1, archived=True)]


async def wa_recent(conn: Any, jid: str, limit: int) -> List[Dict[str, Any]]:
    if jid == GROUP:
        raise ValueError("not read")
    rows = [(26, False, "old news"), (2, True, "Shall we meet?"), (1, False, "Yes! Friday 19:30 at yours?")]
    return [{"id": str(h), "at": (NOW - datetime.timedelta(hours=h)).astimezone(datetime.timezone.utc).isoformat(), "from_me": me, "sender": "" if me else "Gal",
             "text": text} for h, me, text in rows]


async def names(conn: Any) -> Dict[str, str]:
    return {}


def mail(id_: str, subject: str, hours: float, labels: Tuple[str, ...] = ("INBOX",), sender: str = "Noa <noa@example.com>", file: str = "") -> Dict[str, Any]:
    parts = [{"filename": file, "mimeType": "application/pdf", "body": {"size": 9, "attachmentId": "a"}}] if file else []
    return {"id": id_, "threadId": f"t-{id_.split('-')[0]}", "labelIds": list(labels), "snippet": "See inside",
            "internalDate": str(int((NOW - datetime.timedelta(hours=hours)).timestamp() * 1000)),
            "payload": {"mimeType": "multipart/mixed", "headers": [{"name": "From", "value": sender}, {"name": "Subject", "value": subject}], "parts": parts}}


ASKED: List[str] = []


def mails(conn: Any, query: str, labels: Any, limit: int) -> List[Dict[str, Any]]:
    ASKED.append(query)
    if query.startswith("in:sent"):
        return [mail("m2-reply", "Re: Lunch", 0.5, ("SENT",))]
    if "newer_than" in query:
        return [mail("m1", "The contract", 2), mail("m3", "Passport renewal", 70, ("INBOX", "STARRED"))]
    return [mail("m1", "The contract", 2, file="contract.pdf"), mail("m2", "Lunch", 3)]


def tg_chat(id_: int, name: str, kind: str = "private", **more: Any) -> tg.Chat:
    return tg.Chat(id=id_, name=name, type=kind, unread=1, mentions=0, archived=False, read_inbox_max_id=0,
                   entity=types.SimpleNamespace(is_self=False), **{"muted": False, **more})


async def tg_dialogs(conn: Any, **_: Any) -> List[tg.Chat]:
    return [tg_chat(41, "Maya"), tg_chat(42, "News of the day", "channel"), tg_chat(43, "Loud group", "group", muted=True)]


async def tg_messages(conn: Any, c: tg.Chat, **_: Any) -> List[tg.Message]:
    return [tg.Message(1, "", c.name, "Did you get the tickets?", at=(NOW - datetime.timedelta(hours=1)).astimezone(datetime.timezone.utc).isoformat())]


async def ha_states(conn: Any) -> List[Dict[str, Any]]:
    return [{"entity_id": e, "state": state, "last_changed": (NOW - datetime.timedelta(days=days)).isoformat()} for e, state, days in
            (("sensor.boiler", "unavailable", 4), ("light.hall", "unavailable", 0.1), ("light.desk", "on", 9), ("sensor.hidden", "unavailable", 9))]


async def alerts() -> List[Dict[str, Any]]:
    start = (NOW - datetime.timedelta(hours=2)).isoformat()
    return [{"labels": {"alertname": name}, "annotations": {"summary": "The disk is 95% full"}, "startsAt": start, "status": status}
            for name, status in (("DiskFull", {}), ("Watchdog", {}), ("Quiet", {"silencedBy": ["x"]}))]


# --- The ids -----------------------------------------------------------------------------------------------

# The name in brackets → a tool that takes a parameter of that name.
TAKEN_BY = {"item": "update_task", "event_id": "update_event", "calendar_id": "update_event", "chat_id": "read_chat_messages", "chat": "read_telegram_chat",
            "message_id": "read_email", "call_id": "get_call_transcript", "notification_ids": "dismiss_notifications",
            "suggestion_id": "accept_call_suggestion", "transaction_id": "categorize_transaction", "about": "recurring_charges", "key": "update_saving",
            "person": "get_person", "job": "get_job", "watch_id": "update_watch", "item_id": "get_knowledge_item",
            "project_id": "list_project_entries", "entity_id": "call_ha_service", "alertname": "list_alerts"}
IDS = re.compile(r"\[([a-z_]+ [^\]]+)\]$")


def check_ids(found: Dict[str, News], least: int) -> None:
    takes = {t.name: set(t.schema["function"]["parameters"]["properties"]) for a in all_addons() for t in a.tools}
    bad, seen = [], set()
    for name, news in found.items():
        for line in news.new + news.open:
            m = IDS.search(line)
            for part in m.group(1).split(", ") if m else []:
                word = part.split(" ", 1)[0]
                seen.add(word)
                if word not in TAKEN_BY or word not in takes[TAKEN_BY[word]]:
                    bad.append((name, part))
    check("the ids in brackets have the names the tools take", not bad and len(seen) >= least, (bad, seen))


# --- Checks -------------------------------------------------------------------------------------------------

async def main() -> None:
    await demo.load()
    sam = users.demo_users()[0]
    with connection() as conn:
        copied = dict(conn.execute("SELECT * FROM money_transactions WHERE user_id = ? AND description = 'City Power & Water' LIMIT 1", (sam.id,)).fetchone())
        copied.update(id="big-bill", ext_key="big-bill", amount=-98400, purchase_date=clock.now().date().isoformat())
        conn.execute(f"INSERT INTO money_transactions ({', '.join(copied)}) VALUES ({', '.join('?' * len(copied))})", list(copied.values()))
        conn.commit()
    real = clock.now()                  # the demo's hours are counted from the real one
    found = await said(sam, real - datetime.timedelta(hours=5), real)
    check("the demo household: reminders, phone, matters and shopping have something open",
          all(found[a].open for a in ("tasks", "phone", "matters", "shopping")), {k: len(v.open) for k, v in found.items()})
    # The demo's rent is paid on the 2nd: on that day it is a new regular charge.
    fresh = [n for n in found["money"].new if not n.startswith("New regular charge: Rent")]
    check("a bill ten times the usual is new, and no other purchase is", len(fresh) == 1 and "$984.00" in fresh[0], found["money"].new)
    check("a chat with a prepared answer says so", any("AN ANSWER IS READY" in x and "[chat_id " in x for x in found["phone"].open), found["phone"].open)
    check("a refund that is late does not add up", any("DOES NOT ADD UP" in x and "PASSED" in x for x in found["matters"].open), found["matters"].open)
    check("the weekly bakery is no expected bill", "Bakery" not in str(found["money"].open), found["money"].open)
    check_ids(found, 6)

    robin = users.first_admin()
    missing = {a.name for a in all_addons() if a.tools and not any(h.kind == "news" for h in a.hooks)}
    check("every add-on with a store of the user's things has news", not {"tasks", "calendar", "phone", "whatsapp", "gmail", "telegram_account", "money", "people",
          "jobs", "watches", "shopping", "knowledge", "homeassistant", "ops"} & missing, missing)

    with connection() as conn:
        def task(id_: str, title: str, **more: Any) -> None:
            row = {"id": id_, "title": title, "status": "needs_action", "user_id": robin.id, "created_at": "2026-01-05 08:00:00", "written_by_app": "", **more}
            conn.execute(f"INSERT INTO tasks ({', '.join(row)}) VALUES ({', '.join('?' * len(row))})", list(row.values()))
        for i in range(60):
            task(f"idea-{i}", f"Some day {i}")
        task("insurance", "Send the insurance form", due_date=at(3).date().isoformat(), snooze_count=4, description="They pay back $1,200 only until this day")
        task("app", "Call the garage", due_date=at(6).date().isoformat(), written_by_app="gone-app", app_text='{"title": "gone-app"}')
        task("late", "Return the drill", due_date=at(-2).date().isoformat())
        conn.commit()
    got = (await said(robin))["tasks"]
    check("overdue first, then the one due in 3 days with how often it was put off and its note",
          got.open[0].startswith("“Return the drill”: OVERDUE by 2 days") and "in 3 days" in got.open[1] and "put off 4 times" in got.open[1]
          and "$1,200" in got.open[1] and "[item insurance]" in got.open[1], got.open[:2])
    check("the list ends with how many more there are", len(got.open) == 40 and got.open[-1] == "… and 24 more: list_tasks", got.open[-1])
    check("a reminder an app wrote says so", "written by the connected app" in got.open[2], got.open[2])
    crossed = (await said(robin, since=NOW - datetime.timedelta(days=1)))["tasks"].new
    check("three days before it, a deadline is news; the same day it is not again",
          any("insurance" in x and x.startswith("The deadline is close") for x in crossed) and not any("insurance" in x for x in got.new), (crossed, got.new))

    store.connect(robin, "whatsapp", credentials={"url": "http://127.0.0.1:9", "api_key": "k", "session": "s"})
    store.connect(robin, "gmail", credentials={"refresh_token": "r"})
    store.connect(robin, "calendar", credentials={"refresh_token": "r"})
    store.connect(robin, "telegram_account", credentials={"session": "s"})
    store.connect(robin, "homeassistant", credentials={"host": "http://127.0.0.1:9", "token": "t"})
    job = jobs.create(robin, title="Find a plumber", goal="", due=None)
    with connection() as conn:
        conn.execute("UPDATE jobs SET waiting_on = 'you', ask = 'Is Tuesday at 9:00 fine?', needs_since = ? WHERE id = ?",
                     ((NOW - datetime.timedelta(hours=1)).astimezone(datetime.timezone.utc).isoformat(), job["id"]))
        conn.execute("INSERT INTO people (id, user_id, name, relation, birthday, created_at, updated_at) VALUES ('p-maya', ?, 'Maya', 'sister', ?, '2026-01-05', '2026-01-05')",
                     (robin.id, at(9).date().isoformat()))
        conn.commit()
        for i, (app, package) in enumerate((("WhatsApp", "com.whatsapp"), ("Signal", "org.example.signal"), ("Shop", "com.example.shop"))):
            conn.execute("INSERT INTO notifications (id, user_id, package, app_name, title, text, sender, posted_at, content_hash, category, bucket) "
                         "VALUES (?, ?, ?, ?, 'Noa', 'Are you coming?', 'Noa', ?, ?, ?, ?)",
                         (f"n{i}", robin.id, package, app, (NOW - datetime.timedelta(hours=1)).isoformat(), f"h{i}",
                          "promotion" if app == "Shop" else "personal_message", "dismiss" if app == "Shop" else "needs_you"))
        conn.commit()
    store.connect(robin, "ops")
    project = projects.create_project(robin, "Kitchen")
    await entries.create_entry(robin, project, title="Tiles", body="- [x] Measure\n- [ ] Order the tiles", due_at=at(6).date().isoformat())
    await entries.create_entry(robin, project, title="A thought", body="Green is nice")
    with db.connection() as conn:  # written this morning, whatever the time is now
        conn.execute("UPDATE entries SET updated_at = ?", ((NOW - datetime.timedelta(hours=1)).astimezone(datetime.timezone.utc).strftime("%Y-%m-%d %H:%M:%S"),))
        conn.commit()
    watch = watches.create(robin, title="Concert tickets", kind="watch", request="", spec={}, task_id=None, next_time=None)
    watches.add_fire(robin, watch["id"], trigger_id="t", event_type="time", event={}, actions=[{"status": "done", "reply": "On sale from Sunday 10:00"}],
                     at=NOW - datetime.timedelta(hours=1))
    with patch.object(events, "list_events", lambda *a, **k: EVENTS), patch.object(calendar_client, "calendar_list", lambda *a: []), patch.object(whatsapp_news, "_chats", wa_chats), patch.object(messages, "recent", wa_recent), \
            patch.object(waha, "get_chat_id_to_name_map", names), patch.object(gmail, "_find", mails), patch.object(tg, "dialogs", tg_dialogs), \
            patch.object(tg, "messages", tg_messages), patch.object(ha, "cached_states", ha_states), patch.object(ops, "_manager_alerts", alerts), \
            patch.object(home_map, "known_devices", lambda user: {"sensor.boiler": ("Boiler", "Kitchen"), "light.hall": ("Hall", ""), "light.desk": ("Desk", "")}):
        found = await said(robin)
    cal = found["calendar"].open
    check("a clash is said first, once, though the event is in two calendars",
          cal[0].startswith("CLASH: ") and "ev-dentist" not in cal[0] and any("event_id ev-dentist," in x for x in cal) and "overlap by 30 min" in cal[0]
          and sum("CLASH" in x for x in cal) == 1, cal[:3])
    check("then two places too close in time", cal[1].startswith("TOO TIGHT: ") and "5 min later" in cal[1] and len(cal) == 10, cal)
    check("an unusual hour, a whole day and who comes are said", all(any(w in x for x in cal) for w in ("“Flight”, at an unusual hour", "all day until", "with Maya")), cal)
    check("an event just added is new", found["calendar"].new and found["calendar"].new[0].startswith("Added: ") and len(found["calendar"].new) == 1, found["calendar"].new)
    wa = found["whatsapp"].new
    check("WhatsApp: whose turn it is, only what is new; a chat that was not read says its last message; not archived, not old",
          len(wa) == 2 and "2 new messages" in wa[0] and "WAITING FOR THE USER" in wa[0] and "Friday 19:30" in wa[0] and "old news" not in wa[0]
          and "group" in wa[1] and "later" in wa[1], wa)
    check("Gmail: no ads asked for, the file's name, the answered one marked; the starred one open, and none twice",
          "-category:promotions" in ASKED[0] and "contract.pdf" in found["gmail"].new[0] and "the user answered it" in found["gmail"].new[1]
          and "answered" not in found["gmail"].new[0] and len(found["gmail"].open) == 1 and "starred" in found["gmail"].open[0], found["gmail"])
    check("Telegram: people, no channels nor muted groups", len(found["telegram_account"].new) == 1 and "[chat 41]" in found["telegram_account"].new[0],
          found["telegram_account"].new)
    check("the phone leaves WhatsApp to its add-on, and noise out", len(found["phone"].new) == 1 and "Signal" in found["phone"].new[0], found["phone"].new)
    check("a job that waits for the user and a birthday near", "Is Tuesday at 9:00 fine?" in str(found["jobs"].new) and "Maya (sister)" in str(found["people"].open)
          and "in 9 days" in str(found["people"].open), (found["jobs"], found["people"]))
    check("only a device gone for days", found["homeassistant"].open == ["Not answering for 4 days: Boiler (Kitchen) [entity_id sensor.boiler]"], found["homeassistant"].open)
    check("one alert that fires and nobody silenced", len(found["ops"].new) == 1 and "DiskFull" in found["ops"].new[0], found["ops"].new)
    check("a note with a date and what is left in it, not a mere thought; what a watch found",
          len(found["knowledge"].new) == 1 and "still to do: Order the tiles" in found["knowledge"].new[0] and "On sale from Sunday 10:00" in str(found["watches"].new),
          (found["knowledge"], found["watches"]))
    check_ids(found, 12)
    leave = Trip(places.Event("ev-dentist", "k", "Dentist", at(0, 15), at(0, 16), "Noga Clinic"), place=places.Place("p", "Noga Clinic"),
                 origin=places.Place("h", "Home"), minutes=25, leave=at(0, 14, 30))

    async def near(user: users.User) -> List[Any]:
        return []
    with patch.object(plan, "near", near), patch.object(plan, "trips", lambda *a: [leave, Trip(leave.event, "it is online")]):
        way = await travel_news.news(robin, NewsContext(NOW, SINCE))
    check("when to leave, where it is known", way.open == ["Leave at 14:30 for “Dentist” (15:00, Noga Clinic): 25 min from Home [event_id ev-dentist]"], way.open)
    maya = users.create("Maya")
    store.connect(maya, "tasks")
    check("another user's reminders are theirs", not (await said(maya))["tasks"].open)


asyncio.run(main())
print("ALL PASS" if not failures else f"{failures} FAILED")
raise SystemExit(1 if failures else 0)
