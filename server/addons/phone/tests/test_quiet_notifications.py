"""Quieter notifications: up-and-looking (core.wake.presence) and the wake's night gap, alerts the phone already rings, the alert track record (stopped kinds, Alert again), no alerts while asleep unless urgent, pushes held until the user is up, conversation offers and conversation rules, Your choices, voice-note transcripts on Inbox rows; per user.

Ann and Bob have the phone addon, Carl has none. Every name and message is made up.

Run: bin/test test_quiet_notifications
"""

import asyncio
import datetime
import json
import sys
from typing import Any, Dict, List
from unittest.mock import AsyncMock, patch

import testenv  # first: clean env, temp DB removed at exit, no .env (see testenv.py)
testenv.isolate("quiet_notifications_test")

from aiohttp import web  # noqa: E402
from aiohttp.test_utils import TestClient, TestServer  # noqa: E402

from core import actions_api, clock, db, users, wake, wake_window  # noqa: E402
from core.addons import store  # noqa: E402
from core.auth import setup_auth  # noqa: E402
from core.db import get_db_connection  # noqa: E402
from addons.phone import push, signals as phone_signals  # noqa: E402
from addons.phone.notifications import api as notifications_api  # noqa: E402
from addons.phone.notifications import escalation, ingest, rules, voice  # noqa: E402

db.migrate()
users.bootstrap()

results: List[bool] = []


def check(name: str, cond: Any, detail: Any = "") -> None:
    results.append(bool(cond))
    print(f"[{'PASS' if cond else 'FAIL'}] {name}" + (f" — {detail}" if detail and not cond else ""))


ANN = users.create("Ann")
BOB = users.create("Bob")
CARL = users.create("Carl")
store.connect(ANN, "phone")
store.connect(BOB, "phone")
TOKENS = {u.id: users.issue_token(u.id, "test")[0] for u in (ANN, BOB, CARL)}


def auth(user) -> Dict[str, str]:
    return {"Authorization": f"Bearer {TOKENS[user.id]}"}


def utcnow() -> datetime.datetime:
    return datetime.datetime.now(datetime.timezone.utc)


def ms(dt: datetime.datetime) -> int:
    return int(dt.timestamp() * 1000)


def local(hhmm: str, days: int = 0) -> datetime.datetime:
    """Today's (or ``days`` later) ``hhmm`` in the server's zone, as UTC."""
    h, m = map(int, hhmm.split(":"))
    d = clock.now().date() + datetime.timedelta(days=days)
    return datetime.datetime(d.year, d.month, d.day, h, m, tzinfo=clock.get_timezone()).astimezone(datetime.timezone.utc)


def asleep_presence(asleep: bool = True, looking: bool = False):
    return AsyncMock(return_value=wake.Presence(known=True, looking=looking, asleep=asleep, last_seen=None))


_n = [0]


def add_row(user, package: str, *, sender: str = "", conversation: str = "", is_group: int = 0, category: str = "other",
            bucket: str = "normal", escalated_ago_min: float = 0, seen: bool = False, removed_reason: str = "",
            android_category: str = "", triage: Dict[str, Any] = None, status: str = "active",
            posted_ago_min: float = 1) -> str:
    _n[0] += 1
    nid = f"q{_n[0]}"
    posted = (clock.now() - datetime.timedelta(minutes=posted_ago_min)).isoformat(timespec="seconds")
    esc = (clock.now() - datetime.timedelta(minutes=escalated_ago_min)).isoformat(timespec="seconds") \
        if escalated_ago_min else None
    with get_db_connection() as conn:
        conn.execute(
            "INSERT INTO notifications (id, user_id, device_key, package, app_name, title, text, sender, conversation, "
            "is_group, android_category, posted_at, content_hash, status, removed_reason, triage_status, category, "
            "priority, bucket, triage, escalated_at, seen_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, "
            "'done', ?, 'urgent', ?, ?, ?, ?)",
            (nid, user.id, f"k-{nid}", package, package.split(".")[-1].title(), sender or "Title", f"text {nid}",
             sender, conversation, is_group, android_category, posted, nid, status, removed_reason or None, category,
             bucket, json.dumps(triage or {}), esc, posted if seen else None))
        conn.commit()
    return nid


def row(nid: str) -> Dict[str, Any]:
    with get_db_connection() as conn:
        return dict(conn.execute("SELECT * FROM notifications WHERE id = ?", (nid,)).fetchone())


# --- 1. Up and looking, and the night before a wake -------------------------------------------------

async def test_presence() -> None:
    wake_window.set_window(ANN, {"start": "05:00", "end": "11:00"})
    night = local("02:00") if local("02:00") < utcnow() else local("02:00", -1)
    phone_signals.store_screen(ANN, ms(night - datetime.timedelta(minutes=95)), ms(night - datetime.timedelta(minutes=90)))
    p = await wake.presence(ANN, night)
    check("presence: screen off 90 minutes at 02:00, before the wake → asleep, not looking",
          p.known and p.asleep and not p.looking, p)
    p = await wake.presence(ANN, night - datetime.timedelta(minutes=89))
    check("presence: a minute after the screen went off → looking, not asleep", p.looking and not p.asleep, p)
    phone_signals.store_screen(ANN, ms(utcnow() - datetime.timedelta(minutes=3)), ms(utcnow() - datetime.timedelta(minutes=1)))
    check("presence: the screen on a minute ago → awake and looking", await wake.awake_and_looking(ANN))
    p = await wake.presence(BOB)
    check("presence: no screen source and no device use → unknown, never asleep; awake_and_looking says yes",
          not p.known and not p.asleep and await wake.awake_and_looking(BOB), p)
    wake.note_active(BOB)
    check("presence: a device action (a notification opened) → looking", (await wake.presence(BOB)).looking)
    check("presence: Bob's device use is not Ann's", (await wake.presence(CARL)).known is False)


def test_sleep_gap() -> None:
    wake_window.set_window(ANN, {"start": "03:00", "end": "11:00"})
    t = local
    # Up until 02:57 after a short evening break; the wake window opens at 03:00.
    late = [(t("22:00", -1), t("22:20", -1)), (t("00:26"), t("01:30")), (t("01:40"), t("02:57"))]
    check("sleep gap: phone use that began at 00:26 (after < 90 min off) is no wake at 03:05",
          not wake.slept_before(ANN, late, t("02:50")), wake.streak_start(late, t("02:50")))
    morning = late + [(t("06:44"), t("06:50")), (t("06:52"), t("07:00"))]
    check("sleep gap: use after 3¾ h off, inside the window → the night's sleep came before",
          wake.slept_before(ANN, morning, t("06:44")) and wake.streak_start(morning, t("06:55")) == t("06:44"))
    wake_window.set_window(ANN, {"start": "05:00", "end": "11:00"})
    early = [(t("23:00", -1), t("23:30", -1)), (t("04:50"), t("05:05"))]
    check("sleep gap: up at 04:50, ten minutes before the window → still the wake",
          wake.slept_before(ANN, early, t("04:52")))
    check("sleep gap: nothing to judge by → trusted", wake.slept_before(ANN, [], t("06:00")))
    check("seconds: from a moment on", wake.seconds([(t("06:00"), t("06:10"))], t("06:05")) == 300)


# --- 2. Alerts ----------------------------------------------------------------------------------

async def test_alerts(client: TestClient) -> None:
    sent: List[Any] = []

    async def fake_send(user, type_, data, replace=False, wait_while_asleep=False):
        sent.append((user.id, type_, data))
        return True

    awake = asleep_presence(asleep=False, looking=True)
    with patch.object(push, "send", fake_send), patch.object(wake, "presence", awake):
        nid = add_row(ANN, "com.example.clock", android_category="alarm")
        check("rings: the phone's own alarm is never escalated", not await escalation.escalate(ANN, row(nid))
              and not sent and not row(nid)["escalated_at"])

        for _ in range(escalation.STOP_AFTER):
            add_row(ANN, "com.example.home", category="smart_home", escalated_ago_min=120)
        nid = add_row(ANN, "com.example.home", category="smart_home")
        check("track record: five ignored alerts of a kind, none seen → not escalated",
              not await escalation.escalate(ANN, row(nid)) and not sent)
        kinds = escalation.kinds(ANN)
        check("track record: the kind is stopped, visibly (Your choices)",
              len(kinds) == 1 and kinds[0]["state"] == "stopped" and kinds[0]["ignored"] == escalation.STOP_AFTER
              and kinds[0]["category"] == "smart_home" and "stopped alerting" in kinds[0]["message"], kinds)
        check("track record: Bob's choices are his own", escalation.kinds(BOB) == [])

        for _ in range(escalation.STOP_AFTER):
            add_row(ANN, "com.example.work", category="work", escalated_ago_min=120)
        add_row(ANN, "com.example.work", category="work", escalated_ago_min=120, seen=True)
        nid = add_row(ANN, "com.example.work", category="work", triage={"from_person": 0.2})
        before = len(sent)
        check("takes over: a bot in a work channel never opens the alert screen, however urgent",
              not await escalation.escalate(ANN, row(nid)) and len(sent) == before and not row(nid)["escalated_at"])
        for name, extra in (("the app is marked important", {"rule": "important"}), ("a person wrote it", {"from_person": 0.9})):
            nid = add_row(ANN, "com.example.work", category="work", triage={"from_person": 0.2, **extra})
            check(f"takes over: {name} → it does", escalation.takes_over(ANN, row(nid)))
        check("track record: one seen among the ignored → keeps alerting", await escalation.escalate(ANN, row(nid))
              and sent[-1][1] == "alert" and row(nid)["escalated_at"])

        r = await client.get("/api/notifications/choices", headers=auth(ANN))
        ch = await r.json()
        check("choices: the stopped kind listed with its app",
              r.status == 200 and [a["package"] for a in ch["alerts"]] == ["com.example.home"], ch)
        r = await client.post("/api/notifications/alert-kinds", headers=auth(ANN),
                              json={"package": "com.example.home", "category": "smart_home", "state": "alerting"})
        body = await r.json()
        nid = add_row(ANN, "com.example.home", category="smart_home")
        before = len(sent)
        check("Alert again: the kind alerts again (the user's choice: Dana won't stop it again)",
              r.status == 200 and body["state"] == "alerting" and body["undo_id"]
              and await escalation.escalate(ANN, row(nid)) and len(sent) == before + 1, body)
        r = await client.post(f"/api/undo/{body['undo_id']}", headers=auth(ANN))
        check("Alert again: undo → stopped again", r.status == 200 and escalation.kinds(ANN)[0]["state"] == "stopped",
              escalation.kinds(ANN))
        r = await client.post("/api/notifications/alert-kinds", headers=auth(ANN),
                              json={"package": "com.example.home", "category": "smart_home", "state": "maybe"})
        check("alert-kinds: an unknown state → 400", r.status == 400)
        nid = add_row(ANN, "com.example.home", category="smart_home", triage={"rule": "alert"})
        check("track record: the user's alert rule always alerts", await escalation.escalate(ANN, row(nid)))

    with patch.object(push, "send", fake_send), patch.object(wake, "presence", asleep_presence()):
        before = len(sent)
        nid = add_row(ANN, "com.example.bank", category="security")
        check("asleep: an urgent login code at night waits (not escalated)",
              not await escalation.escalate(ANN, row(nid)) and len(sent) == before and not row(nid)["escalated_at"])
        nid = add_row(ANN, escalation.URGENT_APPS[0], category="work")
        check("asleep: an on-call page (NOTIFICATION_URGENT_APPS) still wakes", await escalation.escalate(ANN, row(nid)))
        nid = add_row(ANN, "com.example.chat", category="personal_message",
                      triage={"urgent_request": 0.95, "from_person": 0.95})
        check("asleep: a person saying it's urgent still wakes", await escalation.escalate(ANN, row(nid)))
        old = add_row(ANN, "com.example.mail", category="work", escalated_ago_min=4)
        before = len(sent)
        await escalation.renudge_due(ANN)
        check("asleep: a re-nudge waits too", len(sent) == before and not row(old)["nudges"])

    r = await client.get("/api/notifications/choices", headers=auth(CARL))
    check("choices: without the phone addon → 403", r.status == 403)


# --- 3. Pushes that wait for the user ---------------------------------------------------------------

async def test_held() -> None:
    def events() -> List[str]:
        with get_db_connection() as conn:
            return [r[0] for r in conn.execute("SELECT type FROM phone_events WHERE user_id = ?", (ANN.id,))]
    start = len(events())
    with patch.object(wake, "presence", asleep_presence()):
        held_ok = await push.notify(ANN, "Digest", "3 things", tag="t", wait_while_asleep=True)
        check("held: a non-urgent push while asleep is kept, not sent",
              held_ok and len(push.held(ANN)) == 1 and len(events()) == start, push.held(ANN))
        await push.notify(ANN, "Now", "urgent thing", tag="u")
        check("held: a push without wait_while_asleep goes at once", len(events()) == start + 1)
        check("held: still asleep → nothing released", await push.release_held(ANN) == 0 and len(push.held(ANN)) == 1)
        check("held: Bob has nothing held", push.held(BOB) == [])
    with patch.object(wake, "presence", asleep_presence(asleep=False, looking=True)):
        n = await push.release_held(ANN)
        check("held: up and looking → released and sent once", n == 1 and push.held(ANN) == []
              and events()[-1] == "notify" and len(events()) == start + 2, events())
        check("held: released again → nothing twice", await push.release_held(ANN) == 0)


# --- 4. Quiet conversations -------------------------------------------------------------------------

async def test_conversations(client: TestClient) -> None:
    for i in range(45):
        add_row(ANN, "org.example.messenger", sender="Daily Headlines", bucket="normal",
                removed_reason="updated" if i % 3 else "swiped", status="archived", posted_ago_min=60 + i)
    for i in range(45):
        add_row(ANN, "org.example.messenger", sender="Maya", bucket="needs_you" if i % 4 == 0 else "normal",
                removed_reason="app", status="archived", posted_ago_min=60 + i)
    for i in range(45):
        add_row(ANN, "org.example.messenger", sender=f"Member {i % 5}", conversation="Book club", is_group=1,
                removed_reason="updated", status="archived", posted_ago_min=60 + i)
    r = await client.get("/api/notifications/overview", headers=auth(ANN))
    ov = await r.json()
    offers = {o["sender"]: o for o in ov["conversation_suggestions"]}
    check("offers: a busy conversation never opened → offered (the channel and the group), not Maya's (needs Ann)",
          set(offers) == {"Daily Headlines", "Book club"} and offers["Book club"]["is_group"]
          and "45 notifications" in offers["Daily Headlines"]["reason"], ov["conversation_suggestions"])
    check("offers: app-level offers stay app-level", all("sender" not in o for o in ov["rule_suggestions"]),
          ov["rule_suggestions"])
    live = add_row(ANN, "org.example.messenger", sender="Member 2", conversation="Book club", is_group=1)
    r = await client.post("/api/notifications/rule-suggestions", headers=auth(ANN),
                          json={"package": "org.example.messenger", "sender": "Book club", "accept": True})
    body = await r.json()
    with get_db_connection() as conn:
        rule = rules.rule_for(conn, ANN, "org.example.messenger", "Member 4", "Book club")
        other = rules.rule_for(conn, ANN, "org.example.messenger", "Member 4", "")
    check("accept: the group is kept quiet: every member's message in it, not the same people elsewhere",
          r.status == 200 and rule == "mute" and other is None and row(live)["bucket"] == "dismiss", (body, rule))
    r = await client.post("/api/notifications/rule-suggestions", headers=auth(ANN),
                          json={"package": "org.example.messenger", "sender": "Daily Headlines", "accept": False})
    ov = await (await client.get("/api/notifications/overview", headers=auth(ANN))).json()
    check("decline: remembered per conversation (neither offered again)", r.status == 200
          and ov["conversation_suggestions"] == [], ov["conversation_suggestions"])
    check("quiet conversations: listed to change later",
          [(q["package"], q["sender"]) for q in ov["quiet_conversations"]] == [("org.example.messenger", "Book club")],
          ov["quiet_conversations"])
    ch = await (await client.get("/api/notifications/choices", headers=auth(ANN))).json()
    check("choices: the quiet group under quiet", any(q["sender"] == "Book club" for q in ch["quiet"]), ch["quiet"])
    r = await client.post(f"/api/undo/{body['undo_id']}", headers=auth(ANN))
    with get_db_connection() as conn:
        rule = rules.rule_for(conn, ANN, "org.example.messenger", "Member 4", "Book club")
    check("accept undo: the group back to Dana deciding", r.status == 200 and rule is None)
    ov = await (await client.get("/api/notifications/overview", headers=auth(BOB))).json()
    check("offers: Bob sees none of Ann's conversations", ov["conversation_suggestions"] == [], ov)


# --- 5. Voice notes ------------------------------------------------------------------------------

async def test_voice(client: TestClient) -> None:
    def phone_note(key: str, sender: str, text: str = "🎤 Voice message (0:07)") -> str:
        out = ingest.ingest(ANN, [{"key": key, "package": "com.whatsapp", "app_name": "WhatsApp", "title": sender,
                                   "text": text, "sender": sender, "posted_at": ms(utcnow())}])
        return out["ids"][0]

    sent: List[Any] = []

    async def fake_notify(user, title, text, tag="", channel="messages", wait_while_asleep=False, more=None):
        sent.append((user.id, title, text, tag, wait_while_asleep))
        lanes.append((more.get("lane", ""), more.get("need", "")))
        return True

    lanes: List[Any] = []
    nid = phone_note("v1", "Gal")
    with patch.object(push, "notify", fake_notify):
        got = await voice.on_message(ANN, {"message_id": "m1", "chat": "Gal", "transcript": "Running late, start without me",
                                           "from_me": False, "is_group": False})
    r = await client.get(f"/api/notifications/{nid}", headers=auth(ANN))
    item = await r.json()
    check("voice: the transcript lands on the voice note's Inbox row (the API lists it)",
          got == nid and row(nid)["transcript"] == "Running late, start without me"
          and item.get("transcript") == "Running late, start without me", item)
    check("voice: good to know, no sound", lanes == [("know", "")], lanes)
    check("voice: one phone notification, tagged by the message, waiting while Ann sleeps",
          sent == [(ANN.id, "Gal: voice message", "Running late, start without me", "wa_voice_m1", True)], sent)
    with patch.object(push, "notify", fake_notify):
        got = await voice.on_message(ANN, {"message_id": "m2", "chat": "Noa", "transcript": "Call me back"})
    check("voice: the row not there yet → the transcript waits", got is None)
    nid2 = phone_note("v2", "Noa")
    check("voice: the row's arrival picks it up", row(nid2)["transcript"] == "Call me back", row(nid2))
    other = phone_note("v3", "Dor")
    with patch.object(push, "notify", fake_notify):
        got = await voice.on_message(ANN, {"message_id": "m4", "chat": "Tamar T", "transcript": "The keys are with me"})
    check("voice: the only new voice note is another person's → never put on it", got is None and row(other)["transcript"] is None, row(other))
    text = phone_note("v4", "Tamar T", "See you there")
    check("voice: nor on their own written message", row(text)["transcript"] is None, row(text))
    with patch.object(push, "notify", fake_notify):
        before = len(sent)
        await voice.on_message(ANN, {"message_id": "m3", "chat": "Gal", "transcript": "mine", "from_me": True})
    check("voice: the user's own voice note → nothing", len(sent) == before)


def build_app() -> web.Application:
    app = web.Application()
    setup_auth(app)
    notifications_api.setup(app)
    actions_api.setup(app)
    return app


async def main() -> int:
    await test_presence()
    test_sleep_gap()
    async with TestClient(TestServer(build_app())) as client:
        await test_alerts(client)
        await test_held()
        await test_conversations(client)
        await test_voice(client)
    failed = results.count(False)
    print(f"\n{len(results) - failed}/{len(results)} passed")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
