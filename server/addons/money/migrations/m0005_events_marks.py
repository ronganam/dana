"""Money events, the owner's choices on flagged charges, and the default watches (docs/money.md).

- ``money_alerts`` becomes ``money_events``: one row per money event emitted (``money.forecast.low``,
  ``money.charge.unusual``, …; ``key`` as before, e.g. ``low_balance:2026-12-10``) so each is emitted once;
  ``event`` its type (the old ``kind`` mapped), ``at`` when, ``data`` what it carried (its history for
  watch dry runs). The ``delivered`` column goes: delivery is the watches' now.
- ``money_marks``: what the user said about a flagged charge (``scope`` ``charge``: ``ref`` a transaction id;
  ``merchant``: ``ref`` a merchant key) — ``choice`` expected | one_off | not_mine | quiet; ``label`` what it
  was, for the "Your choices" list.
- ``money_default_watches``: the default watch of each money alert kind (``low_balance``, ``unusual``,
  ``salary``, ``renewal``, ``card_bill``, ``move``) per user: ``status`` it starts with, ``watch_id`` once
  made (a deleted watch is not made again). Each existing money connection gets a row per kind, active
  when its ``alerts`` setting kept that kind, paused when not; the setting is removed.
"""

import json
import sqlite3

VERSION = 5
NAME = "events_marks"

KINDS = ("low_balance", "unusual", "salary", "renewal", "card_bill", "move")
EVENTS = {"low_balance": "money.forecast.low", "unusual": "money.charge.unusual", "salary": "money.income.late",
          "renewal": "money.bill.due", "card_bill": "money.bill.due", "move": "money.saving.suggested"}


def _kept(raw: object) -> set:
    text = str(raw or "all").strip().lower()
    if text in ("all", ""):
        return set(KINDS)
    if text in ("off", "none", "no"):
        return set()
    return {k.strip() for k in text.replace(";", ",").split(",")} & set(KINDS)


def up(conn: sqlite3.Connection) -> None:
    conn.execute("""CREATE TABLE money_events (
        user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
        key TEXT NOT NULL,
        event TEXT NOT NULL,
        at TEXT NOT NULL,
        data TEXT NOT NULL DEFAULT '{}',
        PRIMARY KEY (user_id, key)
    )""")
    for r in conn.execute("SELECT user_id, key, kind, sent_at, data FROM money_alerts").fetchall():
        conn.execute("INSERT INTO money_events (user_id, key, event, at, data) VALUES (?, ?, ?, ?, ?)",
                     (r[0], r[1], EVENTS.get(r[2], f"money.{r[2]}"), r[3], r[4] or "{}"))
    conn.execute("DROP TABLE money_alerts")
    conn.execute("CREATE INDEX money_events_by_type ON money_events (user_id, event, at)")
    conn.execute("""CREATE TABLE money_marks (
        id TEXT PRIMARY KEY,
        user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
        scope TEXT NOT NULL CHECK (scope IN ('charge', 'merchant')),
        ref TEXT NOT NULL,
        choice TEXT NOT NULL CHECK (choice IN ('expected', 'one_off', 'not_mine', 'quiet')),
        label TEXT NOT NULL DEFAULT '',
        created_at TEXT NOT NULL,
        UNIQUE (user_id, scope, ref)
    )""")
    conn.execute("""CREATE TABLE money_default_watches (
        user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
        kind TEXT NOT NULL,
        status TEXT NOT NULL CHECK (status IN ('active', 'paused')),
        watch_id TEXT,
        created_at TEXT,
        PRIMARY KEY (user_id, kind)
    )""")
    for user_id, raw in conn.execute("SELECT user_id, settings FROM connections WHERE addon = 'money'").fetchall():
        try:
            settings = json.loads(raw or "{}")
        except ValueError:
            settings = {}
        kept = _kept(settings.get("alerts"))
        for kind in KINDS:
            conn.execute("INSERT OR IGNORE INTO money_default_watches (user_id, kind, status) VALUES (?, ?, ?)",
                         (user_id, kind, "active" if kind in kept else "paused"))
        if isinstance(settings, dict) and "alerts" in settings:
            settings.pop("alerts")
            conn.execute("UPDATE connections SET settings = ? WHERE user_id = ? AND addon = 'money'",
                         (json.dumps(settings), user_id))
