"""Adds ``phone_loops``: the user's open loops (addons/phone/loops.py), things
waiting on them (a question unanswered after two hours, a missed call not
called back, something they owe someone from a chat or a call) or on someone
else (what the other side of a call took on). One row per loop: its
``direction`` (``waiting_on_me`` | ``waiting_on_them``), ``source``
(``notification`` | ``chat`` | ``call`` | ``missed_call``) and the row it came
from (``source_id``; ``source_key`` dedupes per user), the other party (``who``,
``person_id`` from the people add-on, ``who_key`` and ``phone`` to match a
counter-event), ``title`` (``generic``: a "Reply to …" Dana wrote, replaced
by what is owed once that is known) / ``detail`` / optional ``deadline`` (local
``YYYY-MM-DD`` or ``YYYY-MM-DD HH:MM``), ``state`` (``open`` | ``done`` |
``dismissed`` | ``snoozed``; closed ones stay listed), ``closed_by`` (``you``,
``reply``, ``call``, ``expired``), ``proposal`` (a "done?" waiting for the
user), ``count`` (missed calls folded in), and UTC ISO times: ``opened_at``
(the source), ``show_at`` (nothing shows before it), ``snoozed_until``,
``closed_at``, ``nudged_at`` (the one nudge at the deadline), ``shown_at``
(``phone.loop.opened`` emitted)."""

import sqlite3

VERSION = 6
NAME = "loops"


def up(conn: sqlite3.Connection) -> None:
    conn.execute("""CREATE TABLE phone_loops (
        id TEXT PRIMARY KEY,
        user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
        direction TEXT NOT NULL,
        source TEXT NOT NULL,
        source_id TEXT NOT NULL DEFAULT '',
        source_key TEXT NOT NULL,
        person_id TEXT NOT NULL DEFAULT '',
        who TEXT NOT NULL DEFAULT '',
        who_key TEXT NOT NULL DEFAULT '',
        phone TEXT NOT NULL DEFAULT '',
        app TEXT NOT NULL DEFAULT '',
        title TEXT NOT NULL,
        generic INTEGER NOT NULL DEFAULT 0,
        detail TEXT NOT NULL DEFAULT '',
        deadline TEXT,
        state TEXT NOT NULL DEFAULT 'open',
        closed_by TEXT NOT NULL DEFAULT '',
        proposal TEXT NOT NULL DEFAULT '',
        count INTEGER NOT NULL DEFAULT 1,
        opened_at TEXT NOT NULL,
        show_at TEXT NOT NULL,
        snoozed_until TEXT,
        closed_at TEXT,
        nudged_at TEXT,
        shown_at TEXT,
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL,
        UNIQUE (user_id, source_key)
    )""")
    conn.execute("CREATE INDEX idx_phone_loops_user ON phone_loops(user_id, state, show_at)")
