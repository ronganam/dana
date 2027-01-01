"""Money that explains itself and joins the rest of Dana: charges explained by other add-ons, choices, money events and their default watches, tracked money over time, search and briefing (docs/money.md).
Run: bin/test test_money_explain

Made-up rows with today fixed at Sat 21 Nov 2026 12:00 (Asia/Jerusalem). Robin has money, phone, gmail, knowledge
and watches; Bob has money and phone; Carl has no money. Covers: ``core.text.mentions_amount``; the
``money_evidence`` providers of phone (a call's money key fact, a notification; the payment notification money
read itself is not evidence), Gmail (an announced email) and knowledge (an entry's field), each only the
user's own; an explained charge is not flagged as unusual, an unexplained one is; the m0005 upgrade of the old
``alerts`` setting into default-watch rows; the default watches made through the watches add-on (paused when
the setting had the kind off, never made twice, not again after deletion), their spec matching the money
events' history (dry runs) and the notify text filled from the event; tracked money (an investment account's
values, card bills not paid yet, a projection range) and own accounts per user; banks read on different days, a bank
not read today, an imported card's bills, the low-balance alert from today on, an own account in the
investments' history, what is due today, periods older than the usual history; global search by merchant,
note and amount; the briefing section.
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
from addons.money import (alerts, dashboard, event_types, explain, explore, hooks as money_hooks, ingest,  # noqa: E402
                          insights, marks, over_time, periods, plan, portfolio, queries, store)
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
CARD = account(ROBIN, "samplecard", "card", "8417")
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


def person(name: str):
    user = users.create(name)
    connections.connect(user, "money")
    return user


def values(user, aid: str, points: Dict[str, int]) -> None:
    with store.db() as conn:
        for day, value in points.items():
            conn.execute("INSERT OR REPLACE INTO money_account_values (user_id, account_id, date, value) "
                         "VALUES (?, ?, ?, ?)", (user.id, aid, day, value))


def test_banks_read_on_other_days() -> None:
    """One bank read today, one twenty days ago (its login fails): one balance, of today."""
    gal = person("Gal")
    fresh = account(gal, "samplebank", "bank", "1", balance=500_000, balance_at="2026-11-21T08:00:00+00:00")
    stale = account(gal, "samplebank", "bank", "2", balance=100_000, balance_at="2026-11-01T08:00:00+00:00")
    txn(gal, fresh, "2026-11-10", -150_000, "Rent Example", flow="transfer_out")
    txn(gal, stale, "2026-11-01", -20_000, "Water Example")
    txn(gal, stale, "2026-11-15", -5_000, "Imported since")
    book, accounts = dashboard.load(gal), dashboard.labelled_accounts(gal)
    check("balance: two banks together on the day the newest was read, the older one with its rows since",
          dashboard.balance_at(book, accounts) == (595_000, datetime.date(2026, 11, 21)),
          dashboard.balance_at(book, accounts))
    by = {p["date"]: p["balance"] for p in dashboard.balance_history(book, accounts)}
    check("balance history: each bank walked back from its own day",
          (by["2026-11-21"], by["2026-11-14"], by["2026-11-09"], by["2026-10-31"]) == (595_000, 600_000, 750_000, 770_000), by)


def test_bank_not_read_today() -> None:
    dan = person("Dan")
    account(dan, "samplebank", "bank", "1", balance=5_000_000, balance_at="2026-11-20T08:00:00+00:00")
    values(dan, account(dan, "sampleinvest", "investment", "9"), {"2026-11-20": 1_000_000})
    now = over_time.over_time(dan, 1)["now"]
    check("over time: before the day's first sync the bank counts as last read, marked partial",
          (now["bank"], now["total"], now["partial"]) == (5_000_000, 6_000_000, True), now)


def test_bill_since_the_bank_was_read() -> None:
    eli = person("Eli")
    account(eli, "samplebank", "bank", "1", balance=1_000_000, balance_at="2026-11-20T08:00:00+00:00")
    card = account(eli, "samplecard", "card", "7002")
    txn(eli, card, "2026-10-25", -300_000, "Shop", charge="2026-11-21")
    now = over_time.over_time(eli, 1, datetime.date(2026, 11, 20))
    check("over time: a bill charged since the bank was read is still owed: its balance does not have it yet",
          (now["at"]["total"], now["now"]["total"], now["now"]["card_bills"]) == (700_000, 700_000, 300_000), now["now"])


def test_imported_card_bills() -> None:
    """Card rows without a charge date (a statement file's) are owed until their bill, not for good."""
    maya = person("Maya")
    account(maya, "samplebank", "bank", "1", balance=5_000_000, balance_at="2026-11-21T08:00:00+00:00")
    card = account(maya, "manual", "card", "manual:c")
    for month in range(1, 12):
        txn(maya, card, f"2026-{month:02d}-15", -100_000, f"Shop {month}")
    got = over_time.over_time(maya, 2)
    check("over time: of an imported card only the purchases of the bill ahead are owed",
          got["now"]["card_bills"] == 100_000 and got["series"][0]["card_bills"] == 100_000, got["series"])


def test_low_from_today() -> None:
    days = [datetime.date(2026, 11, 7) + datetime.timedelta(days=i) for i in range(40)]
    fc = {"events": [], "series": [{"date": d.isoformat(), "balance": 50_000} for d in days]}
    empty = dashboard.build([], NOW.date())
    low = alerts.candidates(empty, NOW.date(), forecast=fc, unusual=[], saving_items=[])
    check("low balance: with a bank read two weeks ago, the days from today on; today's helps until the day ends",
          [n.key for n in low] == ["low_balance:2026-11-21"] and low[0].data["days"] == 0
          and low[0].by.date() == datetime.date(2026, 11, 22), low)
    fc["series"] = [{**p, "balance": 50_000 if p["date"] >= "2026-12-06" else 900_000} for p in fc["series"]]
    check("low balance: nothing beyond two weeks from today",
          alerts.candidates(empty, NOW.date(), forecast=fc, unusual=[], saving_items=[]) == [])


def test_own_account_in_portfolio() -> None:
    noa = person("Noa")
    broker = account(noa, "sampleinvest", "investment", "9", balance=1_290_000)
    first = NOW.date() - datetime.timedelta(days=29)
    values(noa, broker, {(first + datetime.timedelta(days=i)).isoformat(): 1_000_000 + 10_000 * i for i in range(30)})
    over_time.add_account(noa, "Pension", 7_000_000)
    history = portfolio.portfolio(noa)["history"]
    check("investments: an own account added today keeps the line's length, and adding it is no gain",
          len(history) == 30 and history[0]["value"] == 8_000_000 and history[-1]["value"] == 8_290_000, history)


def test_due_today() -> None:
    ido = person("Ido")
    bank = account(ido, "samplebank", "bank", "1", balance=5_000_000, balance_at="2026-11-21T05:00:00+00:00")
    card = account(ido, "samplecard", "card", "7001")
    for month in ("08", "09", "10"):
        txn(ido, bank, f"2026-{month}-22", -90_000, "Rent Example", flow="transfer_out")
    txn(ido, card, "2026-11-02", -40_000, "Shop", charge="2026-11-22")
    sunday = NOW + datetime.timedelta(days=1)
    with store.db() as conn:
        conn.execute("UPDATE money_accounts SET balance_at = '2026-11-22T05:00:00+00:00' WHERE id = ?", (bank,))

    def points() -> Any:
        section = money_hooks.briefing_money(ido, BriefingContext(sunday))
        return [(d["kind"], d["amount"]) for d in section.data["due"]] if section else None

    with patch.object(clock, "now", lambda: sunday), patch.object(clock, "week_start_day", lambda: 6):
        before = points()
        txn(ido, bank, "2026-11-22", -90_000, "Rent Example", flow="transfer_out")
        txn(ido, bank, "2026-11-22", -40_000, "Sample Card", flow="card_bill")
        after = points()
    check("briefing: what is due today is said after this morning's sync too, until it has arrived",
          before == [("fixed", 90_000), ("card_bill", 40_000)] and after is None, (before, after))


def test_old_periods() -> None:
    lia = person("Lia")
    bank = account(lia, "samplebank", "bank", "1")
    txn(lia, bank, "2024-02-10", -60_000, "Old Shop", "groceries")
    txn(lia, bank, "2024-11-10", -40_000, "New Shop", "groceries")
    period = periods.resolve(None, start="2024-01-01", end="2024-12-31")
    book = dashboard.load(lia)
    flow = plan.flow_chart(dashboard.reaching(lia, book, period.start), period)
    check("flow: a period older than the usual history has all its rows, like the summary",
          len(book.rows) == 1 and flow["spent"] == queries.summary(lia, period)["total"] == 100_000, flow)
    check("cash flow and explore: old months too",
          dashboard.cashflow(dashboard.load_months(lia, "2024-02", 12), 12, "2024-02")["totals"]["spent"] == 60_000
          and explore.explore(dashboard.load_months(lia, "2024-02", 12), "2024-02")["total"] == 60_000)


def test_old_year_is_whole() -> None:
    tal = person("Tal")
    bank = account(tal, "samplebank", "bank", "1")
    for year in (2022, 2023):
        for month in range(1, 13):
            txn(tal, bank, f"{year}-{month:02d}-02", -10_000, f"Shop {year}-{month}", "groceries")
    months = dashboard.cashflow(dashboard.load_months(tal, "2023-12", 12), 12, "2023-12")["months"]
    pace = dashboard.everyday_pace(dashboard.load_months(tal, "2023-12", 1 + dashboard.TYPICAL_MONTHS), "2023-12")
    check("old periods: the first month counts as whole when there are rows before it",
          all(m["complete"] for m in months) and pace["months"] == dashboard.TYPICAL_MONTHS, (months[0], pace["months"]))


def test_search_briefing() -> None:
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


async def main() -> None:
    test_mentions_amount()
    test_explain()
    test_moves()
    test_choices()
    test_upgrade_of_the_setting()
    await test_default_watches()
    test_over_time()
    test_banks_read_on_other_days()
    test_bank_not_read_today()
    test_bill_since_the_bank_was_read()
    test_imported_card_bills()
    test_low_from_today()
    test_own_account_in_portfolio()
    test_due_today()
    test_old_periods()
    test_old_year_is_whole()
    test_search_briefing()
    failed = [n for n, ok in results if not ok]
    print(f"\n{len(results) - len(failed)}/{len(results)} passed")
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    asyncio.run(main())
