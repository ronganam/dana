"""Prepared answers (addons/phone/drafts.py). A notification made from a chat keeps where it came from
(``notifications.chat_id``, ``message_id``: WhatsApp through WAHA; '' for the phone's own), and an open loop where its
answer goes: ``channel`` (``whatsapp`` | ``telegram`` | ``gmail``; '' = no answer can be sent) and ``chat_id`` (once
set, never another chat), ``message_id`` (the newest message it is about), ``draft`` (JSON ``{id, to, options, missing}``;
'' = none), ``draft_at`` (when it was last asked for), ``draft_for`` (the message it answers; NULL = not tried yet),
``draft_count`` (how many Dana wrote by herself on the day of ``draft_at``) and ``sent_at`` (set before an answer is sent,
cleared when it was not)."""

import sqlite3

VERSION = 8
NAME = "drafts"


def up(conn: sqlite3.Connection) -> None:
    for column in ("chat_id", "message_id"):
        conn.execute(f"ALTER TABLE notifications ADD COLUMN {column} TEXT NOT NULL DEFAULT ''")
    for column in ("chat_id", "channel", "message_id", "draft"):
        conn.execute(f"ALTER TABLE phone_loops ADD COLUMN {column} TEXT NOT NULL DEFAULT ''")
    for column in ("draft_at", "draft_for", "sent_at"):
        conn.execute(f"ALTER TABLE phone_loops ADD COLUMN {column} TEXT")
    conn.execute("ALTER TABLE phone_loops ADD COLUMN draft_count INTEGER NOT NULL DEFAULT 0")
