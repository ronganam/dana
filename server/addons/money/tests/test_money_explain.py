"""Money that explains itself and joins the rest of Dana: charges explained by other add-ons, choices, money events and their default watches, tracked money over time, search, briefing and review (docs/money.md).
Run: bin/test test_money_explain

Made-up rows with today fixed at Sat 21 Nov 2026 12:00 (Asia/Jerusalem). Robin has money, phone, gmail, knowledge
and watches; Bob has money and phone; Carl has no money. Covers: ``core.text.mentions_amount``; the
``money_evidence`` providers of phone (a call's money key fact, a notification; the payment notification money
read itself is not evidence), Gmail (an announced email) and knowledge (an entry's field), each only the
user's own; an explained charge is not flagged as unusual, an unexplained one is; the m0005 upgrade of the old
``alerts`` setting into default-watch rows; the default watches made through the watches add-on (paused when
the setting had the kind off, never made twice, not again after deletion), their spec matching the money
events' history (dry runs) and the notify text filled from the event; tracked money (an investment account's
values, card bills not paid yet, a projection range) and own accounts per user; global search by merchant,
note and amount; the briefing section; the review's savings items and their actions.
"""

import asyncio
import datetime
import json
import os
import sqlite3
import sys
import uuid
from types import SimpleNamespace
from typing import Any, Dict, List, Optional, Tuple
from unittest.mock import patch

import testenv  # first: clean env, temp DB removed at exit, no .env (see testenv.py)
testenv.isolate("money_explain_test")
from cryptography.fernet import Fernet
os.environ["CREDENTIALS_KEY"] = Fernet.generate_key().decode()
os.environ["TIMEZONE"] = "Asia/Jerusalem"
os.environ["OWNER_NAME"] = "Robin"

from core import db, users  # noqa: E402

db.migrate()
users.bootstrap()
from addons import bootstrap as addons_bootstrap  # noqa: E402
addons_bootstrap.bootstrap()
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import moneyfakes  # noqa: F401,E402  (the made-up provider: moneyfakes.py)

from core import clock, events, notify, search as global_search, speak, speak_store, wake  # noqa: E402
from core.addons import BriefingContext, registry, store as connections  # noqa: E402
from core.db import get_db_connection  # noqa: E402
from core.text import mentions_amount  # noqa: E402
from addons.money import (alerts, dashboard, event_types, explain, hooks as money_hooks, ingest, insights, marks,  # noqa: E402
                          over_time, savings, store)
from addons.money.migrations import m0005_events_marks as m0005  # noqa: E402
from addons.watches import actions as watch_actions, engine as watch_engine, spec as watch_spec, store as watch_store  # noqa: E402

results: List[Tuple[str, bool]] = []


def check(name: str, condition: Any, detail: Any = "") -> None:
    results.append((name, bool(condition)))
    print(f"[{'PASS' if condition else 'FAIL'}] {name}" + (f" — {detail}" if detail and not condition else ""))


TZ = clock.get_timezone()
NOW = datetime.datetime(2026, 11, 21, 12, 0, tzinfo=TZ)
_clock = patch.object(clock, "now", lambda: NOW)
_clock.start()

ROBIN = users.first_admin()
assert ROBIN is not None
BOB = users.create("Bob")
CARL = users.create("Carl")
for user, names in ((ROBIN, ("money", "phone", "knowledge", "watches")), (BOB, ("money", "phone"))):
    for name in names:
        if not connections.is_connected(user, name):
            connections.connect(user, name)
connections.connect(ROBIN, "gmail", credentials={"refresh_token": "robin-mail"}, account="robin@example.com")
STAMP = "2026-08-01T00:00:00+00:00"


def account(user, company: str, kind: str, number: str, **kw: Any) -> str:
    aid = uuid.uuid4().hex
    with store.db() as conn:
        conn.execute("INSERT INTO money_accounts (id, user_id, source_id, company, kind, number, label, balance, "
                     "balance_at, created_at, updated_at) VALUES (?, ?, NULL, ?, ?, ?, ?, ?, ?, ?, ?)",
                     (aid, user.id, company, kind, number, kw.get("label"), kw.get("balance"), kw.get("balance_at"),
                      STAMP, STAMP))
    return aid


def txn(user, aid: str, date: str, amount: int, desc: str, category: Optional[str] = None, flow: str = "purchase",
        charge: Optional[str] = None, note: Optional[str] = None) -> str:
    tid = uuid.uuid4().hex
    with store.db() as conn:
        conn.execute(
            "INSERT INTO money_transactions (id, user_id, account_id, ext_key, source, status, purchase_date, "
            "charge_date, amount, description, merchant, merchant_key, category, category_source, flow, note, raw, "
            "created_at, updated_at) VALUES (?, ?, ?, ?, 'scrape', 'completed', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, '{}', ?, ?)",
            (tid, user.id, aid, f"x:{tid}", date, charge, amount, desc, desc, ingest.merchant_key(desc), category,
             "bank" if category else None, flow, note, STAMP, STAMP))
        if note:
            conn.execute("INSERT INTO money_transactions_fts (id, merchant, description, memo, note) VALUES (?, ?, ?, '', ?)",
                         (tid, desc, desc, note))
        else:
            conn.execute("INSERT INTO money_transactions_fts (id, merchant, description, memo, note) VALUES (?, ?, ?, '', '')",
                         (tid, desc, desc))
    return tid


BANK = account(ROBIN, "samplebank", "bank", "12-345-678901", balance=1_200_000, balance_at="2026-11-21T08:00:00+00:00")
CARD = account(ROBIN, "samplecard", "card", "8763")
INVEST = account(ROBIN, "sampleinvest", "investment", "555-1", balance=5_000_000, balance_at="2026-11-21T08:00:00+00:00")
BOB_CARD = account(BOB, "samplecard", "card", "1111")
T: Dict[str, str] = {}
# Months of ordinary history: the first-time rule needs 60 days of it.
for month in ("2026-07", "2026-08", "2026-09", "2026-10"):
    txn(ROBIN, CARD, f"{month}-05", -30_000, "רמי לוי", "groceries", charge=f"{month}-10")
    txn(ROBIN, BANK, f"{month}-10", 1_500_000, "משכורת", "salary", flow="income")
    txn(ROBIN, BANK, f"{month}-10", -30_000, "כאל", flow="card_bill")
# New merchants over 500: flagged as first charges unless something explains them.
T["plumber"] = txn(ROBIN, CARD, "2026-11-19", -120_000, "Pipe Fixers", "home", charge="2026-12-10")
T["shop"] = txn(ROBIN, CARD, "2026-11-20", -89_990, "Gadget Store", "electronics", charge="2026-12-10")
T["sofa"] = txn(ROBIN, CARD, "2026-11-20", -450_000, "Sofa World", "home", charge="2026-12-10", note="for the den")
T["mystery"] = txn(ROBIN, CARD, "2026-11-20", -77_700, "Unknown Ltd", "other", charge="2026-12-10")
T["bob_plumber"] = txn(BOB, BOB_CARD, "2026-11-19", -120_000, "Pipe Fixers", "home")
txn(BOB, BOB_CARD, "2026-08-01", -1_000, "Kiosk", "groceries")
with store.db() as conn:
    for day, value in (("2026-09-30", 4_600_000), ("2026-10-31", 4_800_000), ("2026-11-21", 5_000_000)):
        conn.execute("INSERT INTO money_account_values (user_id, account_id, date, value) VALUES (?, ?, ?, ?)",
                     (ROBIN.id, INVEST, day, value))

with get_db_connection() as conn:
    # Robin's call with the plumber quoted 1,200; a notification named the gadget's price; money's own payment push
    # for the sofa is not evidence.
    conn.execute("INSERT INTO phone_calls (id, user_id, filename, caller, receiver, call_timestamp, title, summary, "
                 "status, analysis) VALUES ('call-r', ?, 'r.m4a', 'Gal', 'Me', '2026-11-10T09:30:00', 'Plumber', '', "
                 "'ready', ?)", (ROBIN.id, json.dumps({"key_facts": [
                     {"kind": "date", "text": "Comes on the 19th"},
                     {"kind": "money", "text": "₪1,200 for fixing the pipe"}]})))
    conn.execute("INSERT INTO phone_calls (id, user_id, filename, caller, receiver, call_timestamp, title, summary, "
                 "status, analysis) VALUES ('call-b', ?, 'b.m4a', 'Me', 'Maya', '2026-11-10T09:30:00', 'x', '', "
                 "'ready', ?)", (BOB.id, json.dumps({"key_facts": [{"kind": "money", "text": "777 for the job"}]})))
    for nid, title, text in (("n-gadget", "Order confirmed", "Your Gadget Store order: 899.90 total"),
                             ("n-sofa", "Card charge", "Sofa World 4,500.00 approved")):
        conn.execute("INSERT INTO notifications (id, user_id, package, app_name, sender, title, text, posted_at, "
                     "content_hash) VALUES (?, ?, 'com.example.app', 'Shop app', '', ?, ?, ?, ?)",
                     (nid, ROBIN.id, title, text, "2026-11-20T09:00:00+00:00", nid))
    conn.execute("INSERT INTO money_signals (id, user_id, source, notification_id, created_at) VALUES "
                 "('sig-1', ?, 'notification', 'n-sofa', ?)", (ROBIN.id, STAMP))
    conn.execute("INSERT INTO gmail_received (user_id, message_id, emitted_at, data) VALUES (?, 'm-1', ?, ?)",
                 (ROBIN.id, "2026-11-19T10:00:00+00:00",
                  json.dumps({"message_id": "m-1", "from_name": "Sofa World", "subject": "Your receipt",
                              "snippet": "Total paid 4,500.00 — delivery next week"})))
    conn.commit()


def test_mentions_amount() -> None:
    cases = [("Paid 1,200 to Gal", 1200, True), ("₪1200.00 total", 1200, True), ("1 200 NIS", 1200, True),
             ("on 1.200,00", 1200, True), ("11200", 1200, False), ("2026-12-05", 12, False),
             ("call 050-1200-123", 1200, False), ("cost 89.90", 89.9, True), ("cost 89.95", 89.9, False),
             ("price 450.5", 450, False), ("₪-450", 450, True)]
    wrong = [(t, a) for t, a, ok in cases if mentions_amount(t, a) != ok]
    check("text: an amount is found the ways people write it, never inside a longer number", not wrong, wrong)


def test_explain() -> None:
    plumber = explain.explain(ROBIN, T["plumber"])
    shop = explain.explain(ROBIN, T["shop"])
    sofa = explain.explain(ROBIN, T["sofa"])
    check("explain: the plumber's charge matches the quote said on Robin's call with Gal",
          plumber is not None and plumber["text"] == "Possibly matches the quote from the call with Gal on 10 Nov"
          and plumber["matches"][0]["ref"] == {"type": "call", "id": "call-r"}
          and plumber["matches"][0]["detail"] == "₪1,200 for fixing the pipe", plumber)
    check("explain: the gadget's price in a notification (899.90 written as the shop wrote it)",
          shop is not None and shop["matches"][0]["ref"] == {"type": "notification", "id": "n-gadget"}, shop)
    check("explain: the sofa — the email receipt counts; money's own payment push for it does not",
          sofa is not None and [m["ref"]["id"] for m in sofa["matches"]] == ["m-1"]
          and sofa["text"].startswith("Possibly matches the email from Sofa World"), sofa)
    check("explain: nothing names the mystery charge; Bob's same plumber charge is not explained by Robin's call",
          explain.explain(ROBIN, T["mystery"]) is None and explain.explain(BOB, T["bob_plumber"]) is None
          and explain.explain(BOB, T["plumber"]) is None)
    flagged = [u["transaction"]["id"] for u in insights.unusual(ROBIN, "2026-11-15")]
    check("explain: only the unexplained first charge is flagged as unusual", flagged == [T["mystery"]], flagged)
    raw = insights.flag_of(ROBIN, store.txn_rows(ROBIN, "t.id = ?", (T["plumber"],))[0])
    check("explain: the explained charge still says why it would stand out (its detail)",
          raw is not None and raw["reason"] == "first_time", raw)


def test_moves() -> None:
    """What another add-on may ask: was this sum charged or given back, and up to which day do we know."""
    f = registry.provider("money_moves", ROBIN).func
    day = datetime.date.fromisoformat
    with users.acting_as(ROBIN):
        got = f(ROBIN, 120_000, day("2026-11-01"), day("2026-11-21"))
        check("money_moves: the user's own charge of that sum, with the names the statement gives",
              [(r["id"], r["day"], r["money_in"], r["settled"], r["part"]) for r in got["rows"]] == [(T["plumber"], "2026-11-19", False, True, False)]
              and "Pipe Fixers" in got["rows"][0]["names"], got)
        check("money_moves: money that came in says so", [r["money_in"] for r in f(ROBIN, 1_500_000, day("2026-10-01"), day("2026-10-31"))["rows"]] == [True])
        check("money_moves: no source was read, so nobody knows up to when", got["through"] is None)
        check("money_moves: not outside the days", not f(ROBIN, 120_000, day("2026-11-20"), day("2026-11-21"))["rows"])


def test_choices() -> None:
    done = marks.choose(ROBIN, T["mystery"], "not_mine")
    listed = marks.choices(ROBIN)
    check("choices: not mine — no longer flagged, listed for Robin only",
          done["choice"]["choice_label"] == "Not mine" and [c["ref"] for c in listed] == [T["mystery"]]
          and insights.unusual(ROBIN, "2026-11-15") == [] and marks.choices(BOB) == [], listed)
    try:
        marks.choose(BOB, T["mystery"], "expected")
        leaked = True
    except LookupError:
        leaked = False
    try:
        marks.remove(BOB, listed[0]["id"])
        removed_other = True
    except LookupError:
        removed_other = False
    check("choices: Bob can neither answer nor take back Robin's", not leaked and not removed_other)
    marks.remove(ROBIN, listed[0]["id"])
    check("choices: taken back, it is flagged again", [u["transaction"]["id"] for u in insights.unusual(ROBIN, "2026-11-15")]
          == [T["mystery"]])


def test_upgrade_of_the_setting() -> None:
    conn = sqlite3.connect(":memory:")
    conn.execute("CREATE TABLE connections (user_id TEXT, addon TEXT, settings TEXT)")
    conn.execute("CREATE TABLE money_alerts (user_id TEXT, key TEXT, kind TEXT, sent_at TEXT, delivered INTEGER, data TEXT)")
    conn.executemany("INSERT INTO connections VALUES (?, 'money', ?)",
                     [("u1", json.dumps({"alerts": "move, renewal", "other": 1})), ("u2", "{}"),
                      ("u3", json.dumps({"alerts": "off"}))])
    conn.execute("INSERT INTO money_alerts VALUES ('u1', 'unusual:t9', 'unusual', '2026-11-01T00:00:00+00:00', 1, '{}')")
    m0005.up(conn)
    rows = {(u, k): s for u, k, s in conn.execute("SELECT user_id, kind, status FROM money_default_watches")}
    settings = {u: json.loads(s) for u, s in conn.execute("SELECT user_id, settings FROM connections")}
    events = conn.execute("SELECT user_id, key, event FROM money_events").fetchall()
    check("upgrade: the alerts setting becomes default-watch rows (kept kinds active, the rest paused) and goes; "
          "sent alerts become emitted events",
          rows[("u1", "move")] == "active" and rows[("u1", "renewal")] == "active" and rows[("u1", "unusual")] == "paused"
          and all(rows[("u2", k)] == "active" for k in m0005.KINDS)
          and all(rows[("u3", k)] == "paused" for k in m0005.KINDS)
          and settings == {"u1": {"other": 1}, "u2": {}, "u3": {}}
          and events == [("u1", "unusual:t9", "money.charge.unusual")], (rows, settings, events))


async def test_default_watches() -> None:
    with store.db() as conn:
        conn.execute("INSERT INTO money_default_watches (user_id, kind, status) VALUES (?, 'move', 'paused')", (ROBIN.id,))
    made = await alerts.ensure_defaults(ROBIN, NOW)
    again = await alerts.ensure_defaults(ROBIN, NOW)
    rows = {d["kind"]: d for d in alerts.defaults(ROBIN)}
    watches = {w["id"]: w for w in watch_store.list_for(ROBIN, [watch_store.ACTIVE, watch_store.PAUSED])}
    check("default watches: one per alert kind, made once; a kind the setting had off starts paused",
          sorted(made) == sorted(alerts.DEFAULTS) and again == []
          and all(rows[k]["watch_id"] in watches for k in alerts.DEFAULTS)
          and watches[rows["move"]["watch_id"]]["status"] == "paused"
          and watches[rows["unusual"]["watch_id"]]["status"] == "active"
          and watches[rows["unusual"]["watch_id"]]["title"] == "Money: an unusual charge", (made, rows))
    bob_made = await alerts.ensure_defaults(BOB, NOW)
    check("default watches: none for Bob, who has no watches add-on", bob_made == []
          and all(d["watch_id"] is None for d in alerts.defaults(BOB)), bob_made)
    gone = rows["salary"]["watch_id"]
    watch_store.delete(ROBIN, gone)
    check("default watches: a deleted one is not made again", await alerts.ensure_defaults(ROBIN, NOW) == []
          and watch_store.get(ROBIN, gone) is None)
    # Each kind's event, emitted once, is the history its watch's dry run reads.
    found = alerts.candidates(dashboard.load(ROBIN, NOW.date()), NOW.date(), forecast=None, unusual=insights.unusual(ROBIN, "2026-11-20"),
                              saving_items=[])
    unusual = next(n for n in found if n.kind == "unusual")
    sent: List[Tuple[str, Dict[str, Any]]] = []
    with patch.object(event_types.events, "emit", lambda name, user, **data: sent.append((name, data))):
        first = event_types.emit_once(ROBIN, unusual.key, unusual.event, unusual.event_data())
        twice = event_types.emit_once(ROBIN, unusual.key, unusual.event, unusual.event_data())
    catalog = watch_engine.catalog(ROBIN)
    history = {name: [watch_spec.Event(name, data, when) for when, data in catalog[name].history(
        ROBIN, NOW - datetime.timedelta(days=14))] for name in catalog if name.startswith("money.")}
    spec = watches[rows["unusual"]["watch_id"]]["spec"]
    dry = watch_spec.dry_run(spec, history)
    check("events: money.charge.unusual emitted once with its data; the default watch's dry run matches it",
          first and not twice and sent == [("money.charge.unusual", unusual.event_data())]
          and all(n in catalog for n in event_types.NOTICED)
          and dry["t1"]["matches"] == 1, (sent, dry))
    text = watch_actions.fill(spec["on_match"][0]["text"], history["money.charge.unusual"][0])
    check("events: the watch's notify says the event's own words", text == unusual.text, text)
    # Told through the one place that decides (core/speak.py), as each kind's own.
    kinds = speak.kinds(ROBIN)
    check("default watches: each tells the user as its own kind, one for every alert",
          {k: w["say_kind"] for k in alerts.DEFAULTS for w in [watches[rows[k]["watch_id"]]]}
          == {k: f"money.{k}" for k in alerts.KINDS} and all(f"money.{k}" in kinds for k in alerts.KINDS), watches)
    watch_store.delete(ROBIN, rows["price"]["watch_id"])
    with store.db() as conn:
        conn.execute("DELETE FROM money_default_watches WHERE user_id = ? AND kind = 'price'", (ROBIN.id,))
        conn.execute("DELETE FROM money_events WHERE user_id = ? AND key = ?", (ROBIN.id, unusual.key))
    check("default watches: a user from before the price one gets it", await alerts.ensure_defaults(ROBIN, NOW) == ["price"])
    pushed: List[Tuple[str, Dict[str, Any]]] = []

    async def fake_send(user: Any, message: Any) -> Dict[str, bool]:
        pushed.append((user.id, message.data))
        return {"push": True}

    async def awake(user: Any, now: Any = None) -> Any:
        return SimpleNamespace(known=True, asleep=False)

    with patch.object(notify, "send", fake_send), patch.object(wake, "presence", awake):
        event_types.emit_once(ROBIN, unusual.key, unusual.event, unusual.event_data())
        await events.drain()
        await watch_actions.drain()
    said = speak_store.listed(ROBIN, states=speak_store.STATES)
    check("default watches: an unusual charge is said at once, under its own key, and opens the money page",
          [(s["kind"], s["key"], s["title"], s["text"], s["state"]) for s in said]
          == [("money.unusual", unusual.key, unusual.title, unusual.text, "said")]
          and [(u, d["open"]) for u, d in pushed] == [(ROBIN.id, "/money")]
          and not speak_store.listed(BOB, states=speak_store.STATES), (said, pushed))
    data = said[0]["data"]
    check("default watches: it holds while the charge is unusual, for its own user only",
          await money_hooks.still_holds(ROBIN, unusual.key, data) and not await money_hooks.still_holds(BOB, unusual.key, data))
    marks.choose(ROBIN, data["transaction_id"], "expected")
    check("default watches: not once the user said they expected it", not await money_hooks.still_holds(ROBIN, unusual.key, data))
    marks.remove(ROBIN, marks.choices(ROBIN)[0]["id"])


def test_over_time() -> None:
    data = over_time.over_time(ROBIN, 3)
    now = data["now"]
    owed = 120_000 + 89_990 + 450_000 + 77_700
    check("over time: today = bank + investments − card bills not paid yet",
          (now["bank"], now["investments"], now["card_bills"]) == (1_200_000, 5_000_000, owed)
          and now["total"] == 1_200_000 + 5_000_000 - owed, now)
    oct_end = next(p for p in data["series"] if p["date"] == "2026-10-31")
    check("over time: the end of October from the rebuilt balance and that day's investment value",
          oct_end["investments"] == 4_800_000 and oct_end["bank"] == 1_200_000 and oct_end["card_bills"] == 0
          and [p["date"] for p in data["series"]] == ["2026-09-30", "2026-10-31", "2026-11-21"], data["series"])
    ahead = over_time.over_time(ROBIN, 1, datetime.date(2027, 1, 15))["at"]
    check("over time: a future day as a range around the expected total",
          ahead["kind"] == "future" and ahead["low"] <= ahead["total"] <= ahead["high"]
          and ahead["investments"] == 5_000_000, ahead)
    own = over_time.add_account(ROBIN, "Pension", 10_000_000)
    with_own = over_time.over_time(ROBIN, 1)
    try:
        over_time.update_account(BOB, own["id"], value=1)
        bob_touched = True
    except LookupError:
        bob_touched = False
    check("over time: an own account counts in Robin's investments, not Bob's; Bob can't change it",
          with_own["now"]["investments"] == 15_000_000 and [a["label"] for a in with_own["accounts"]["own"]] == ["Pension"]
          and over_time.over_time(BOB, 1)["accounts"]["own"] == [] and not bob_touched, with_own["now"])
    over_time.remove_account(ROBIN, own["id"])


def test_search_briefing_review() -> None:
    by_name = [h for h in global_search.search(ROBIN, "Sofa", 10) if h["kind"] == "transaction"]
    by_note = [h for h in global_search.search(ROBIN, "den", 10) if h["kind"] == "transaction"]
    by_amount = [h for h in global_search.search(ROBIN, "777", 10) if h["kind"] == "transaction"]
    bob = [h for h in global_search.search(BOB, "Sofa", 10) if h["kind"] == "transaction"]
    carl = [h for h in global_search.search(CARL, "Pipe", 10) if h["kind"] == "transaction"]
    check("search: transactions by merchant, note and amount — the user's own only, none without money",
          [h["id"] for h in by_name] == [T["sofa"]] and [h["id"] for h in by_note] == [T["sofa"]]
          and [h["id"] for h in by_amount] == [T["mystery"]] and by_name[0]["title"] == "$4,500.00 · Sofa World"
          and bob == [] and carl == [], (by_name, by_note, by_amount, bob))
    section = money_hooks.briefing_money(ROBIN, BriefingContext(NOW))
    check("briefing: the unusual charge since yesterday", section is not None
          and [u["transaction_id"] for u in section.data["unusual"]] == [T["mystery"]]
          and any(p.startswith("Unusual: $777.00 at Unknown Ltd") for p in section.points), section)
    with patch.object(savings, "overview", lambda user, today=None, book=None: {"items": [
            {"key": "bill:phone", "group": "save", "status": "open", "active": True, "title": "Cut the phone bill",
             "saving": {"low": 10_000, "high": 30_000}, "steps": [{"text": "Call them"}]},
            {"key": "habit:food", "group": "watch", "status": "open", "active": True, "title": "Eating out",
             "saving": None, "at_stake": 500_000, "suggested_target": 40_000, "steps": []},
            {"key": "x", "group": "save", "status": "dismissed", "active": True, "title": "No",
             "saving": {"low": 1, "high": 1}, "steps": []}]}):
        items = money_hooks.review_items(ROBIN, NOW.date())
    check("review: the open savings ideas as items (a way to save; spending to watch with a suggested target)",
          [(i["ref"], i["type"]) for i in items] == [("bill:phone", "saving"), ("habit:food", "saving")]
          and items[0]["facts"] == ["saves $100.00–$300.00 a year", "first step: Call them"]
          and items[1]["facts"][1] == "a target of $400.00 a month", items)
    actions = registry.hook_for("review_action", "saving", ROBIN)
    check("review: the saving item type takes accept, dismiss and target",
          actions is not None and actions.option("actions") == ("accept", "dismiss", "target"))


async def main() -> None:
    test_mentions_amount()
    test_explain()
    test_moves()
    test_choices()
    test_upgrade_of_the_setting()
    await test_default_watches()
    test_over_time()
    test_search_briefing_review()
    failed = [n for n, ok in results if not ok]
    print(f"\n{len(results) - len(failed)}/{len(results)} passed")
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    asyncio.run(main())
