"""The net keeps hashes (core/connector/written.py): each piece of ``connector_texts`` (six words, as text) becomes the
hash of its words, as the net now compares them. Safe on a live database: the rows of one table rewritten in place,
in one transaction; nothing else changes."""

import hashlib
import re
import sqlite3
import unicodedata

VERSION = 23
NAME = "net_hashes"

_WORD = re.compile(r"[^\W_]+")


def _hash(piece: str) -> str:
    raw = unicodedata.normalize("NFKC", piece)
    raw = "".join(ch for ch in raw if unicodedata.category(ch) != "Cf")
    words = _WORD.findall(raw.casefold())
    digest = hashlib.blake2b(" ".join(words).encode("utf-8", "replace"), digest_size=8).hexdigest()
    return ("s" if len(words) < 6 else "") + digest  # a whole text shorter than six words is marked


def up(conn: sqlite3.Connection) -> None:
    rows = conn.execute("SELECT user_id, app_id, at, piece FROM connector_texts").fetchall()
    conn.execute("DELETE FROM connector_texts")
    conn.executemany("INSERT INTO connector_texts (user_id, app_id, at, piece) VALUES (?, ?, ?, ?) "
                     "ON CONFLICT (user_id, piece) DO UPDATE SET at = MAX(at, excluded.at)",
                     [(r[0], r[1], r[2], _hash(str(r[3]))) for r in rows])
