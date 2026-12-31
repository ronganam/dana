"""What a chat's notification brought, and which chat it is (addons/phone/notifications/messages.py, ``found_chat.py``).

- ``notifications.messages``: the messages this row brought (JSON ``[{ts, sender, text}]``; NULL = not a chat); the rows
  kept so far get theirs from the text their chat's last row did not have yet;
- ``notifications.chat_channel``: whose ``chat_id`` it is when the phone's own notification is of a chat the user's
  account knows (``telegram``, ``whatsapp``); '' = the row's source;
- ``notifications.chat_key``: the chat's own id as its app gave it to Android (a claim, until the account confirms it);
- WAHA's rows are matched to people again, now by their chat's number;
- voice notes' transcripts that were put on a notification of no voice note are taken off."""

import json
import re
import sqlite3
from itertools import groupby

VERSION = 10
NAME = "chat_identity"

_VOICE = re.compile(r"🎤|\(\d{1,2}:\d{2}\)")


def _added(before: str, now: str) -> str:
    old, new = [[x.strip() for x in t.split("\n") if x.strip()] for t in (before or "", now or "")]
    shared = next((k for k in range(min(len(old), len(new)), 0, -1) if old[-k:] == new[:k]), 0)
    return "\n".join(new[shared:])


def up(conn: sqlite3.Connection) -> None:
    conn.execute("ALTER TABLE notifications ADD COLUMN messages TEXT")
    conn.execute("ALTER TABLE notifications ADD COLUMN chat_channel TEXT NOT NULL DEFAULT ''")
    conn.execute("ALTER TABLE notifications ADD COLUMN chat_key TEXT NOT NULL DEFAULT ''")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_notifications_shade ON notifications (user_id, device_key, posted_at)")

    rows = conn.execute("SELECT id, user_id, device_key, sender, text, transcript FROM notifications "
                        "WHERE source = 'phone' AND COALESCE(sender, '') != '' "
                        "ORDER BY user_id, device_key, posted_at, created_at, rowid").fetchall()
    for (user_id, device_key), group in groupby(rows, key=lambda r: (r[1], r[2])):
        before = ""
        for nid, _, _, sender, text, transcript in group:
            text = text or ""
            new = _added(before, text) if device_key else text
            conn.execute("UPDATE notifications SET messages = ? WHERE id = ?",
                         (json.dumps([{"ts": 0, "sender": sender, "text": new}] if new else [], ensure_ascii=False), nid))
            if transcript is not None and not _VOICE.search(text):
                conn.execute("UPDATE notifications SET transcript = NULL WHERE id = ?", (nid,))
            before = text
    for nid, sender, text in conn.execute("SELECT id, sender, text FROM notifications WHERE source = 'whatsapp'").fetchall():
        new = (text or "").split("\n\n--- Earlier in this chat", 1)[0]
        conn.execute("UPDATE notifications SET messages = ? WHERE id = ?",
                     (json.dumps([{"ts": 0, "sender": sender or "", "text": new}], ensure_ascii=False), nid))
    conn.execute("UPDATE notifications SET person_id = NULL WHERE source = 'whatsapp' AND person_id = ''")
