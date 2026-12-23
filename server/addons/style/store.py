"""The tables of How you write (docs/style.md, "What is kept"), always for one user: the sources and the
chats left out, the measures, the cards, the masked examples, the drafts and the pasted samples.
"""
from __future__ import annotations

import datetime
import difflib
import hashlib
import json
import sqlite3
import uuid
from typing import Any, Dict, Iterable, List, Optional, Sequence, Set, Tuple

from core.addons import DraftOption
from core.db import connection
from core.users import User
from addons.style import words

ADDON = "style"
REGISTERS = ("chat", "group", "mail", "dana")
CARD_CHARS = 900
SAMPLE_CHARS = 4000
MAX_SAMPLES = 100
DRAFT_DAYS = 60             # how long the texts of drafts and what was sent instead are kept
HASH_DAYS = 400             # their hashes: longer than the learner looks back
NEARLY_THE_SAME = 0.8       # a sent text this close to the draft is still Dana's, not the user's


def utc(at: Optional[datetime.datetime] = None) -> str:
    return (at or datetime.datetime.now(datetime.timezone.utc)).astimezone(datetime.timezone.utc).isoformat(
        timespec="seconds")


def loads(raw: Any, default: Any) -> Any:
    try:
        return json.loads(raw or "")
    except ValueError:
        return default


def chat_hash(source: str, to_key: str) -> str:
    """How an example remembers its chat (to go when the chat is left out) without naming it."""
    return hashlib.sha256(f"{source}\n{to_key}".encode()).hexdigest()[:16]


# --- Sources and left-out chats -----------------------------------------------------------

def sources(user: User) -> Dict[str, Dict[str, Any]]:
    """key → the source's row, of every source ``user`` ever switched."""
    with connection() as conn:
        return {r["key"]: dict(r) for r in conn.execute("SELECT * FROM style_sources WHERE user_id = ?", (user.id,))}


def active(user: User) -> Set[str]:
    return {k for k, r in sources(user).items() if r["active"]}


def turn_on(user: User, key: str, label: str) -> None:
    with connection() as conn:
        conn.execute("INSERT INTO style_sources (user_id, key, label, active, updated_at) VALUES (?, ?, ?, 1, ?) "
                     "ON CONFLICT(user_id, key) DO UPDATE SET active = 1, label = excluded.label, read_at = NULL, "
                     "read_count = 0, error = '', updated_at = excluded.updated_at", (user.id, key, label, utc()))
        conn.commit()


def turn_off(user: User, key: str) -> None:
    """Switch the source off and remove what came from it: its examples, and every measure and card learned
    with it (they are learned again without it). A card the user edited stays, as theirs."""
    with connection() as conn:
        conn.execute("UPDATE style_sources SET active = 0, read_at = NULL, read_count = 0, error = '', updated_at = ? "
                     "WHERE user_id = ? AND key = ?", (utc(), user.id, key))
        conn.execute("DELETE FROM style_examples WHERE user_id = ? AND source = ? AND removed = 0", (user.id, key))
        for table in ("style_measures", "style_cards"):
            extra = ", next_sources, edited" if table == "style_cards" else ""
            for r in conn.execute(f"SELECT rowid AS rid, sources{extra} FROM {table} WHERE user_id = ?",
                                  (user.id,)).fetchall():
                if extra and r["edited"]:
                    if key in loads(r["next_sources"], []):
                        conn.execute("UPDATE style_cards SET next_text = '', next_sources = '[]' "
                                     "WHERE rowid = ? AND user_id = ?", (r["rid"], user.id))
                    if key in loads(r["sources"], []):  # the text is the user's; the words came from the source
                        conn.execute("UPDATE style_cards SET words = '[]' WHERE rowid = ? AND user_id = ?",
                                     (r["rid"], user.id))
                elif key in loads(r["sources"], []):
                    conn.execute(f"DELETE FROM {table} WHERE rowid = ? AND user_id = ?", (r["rid"], user.id))
        conn.commit()


def note_read(user: User, read: Dict[str, int], errors: Dict[str, str]) -> None:
    """What this learning read from each source, and which could not be read (they keep their last time)."""
    with connection() as conn:
        for key, n in read.items():
            conn.execute("UPDATE style_sources SET read_at = ?, read_count = ?, error = '' WHERE user_id = ? AND key = ?",
                         (utc(), n, user.id, key))
        for key, why in errors.items():
            conn.execute("UPDATE style_sources SET error = ? WHERE user_id = ? AND key = ?", (why[:200], user.id, key))
        conn.commit()


def skips(user: User, source: str = "") -> List[Dict[str, Any]]:
    with connection() as conn:
        return [dict(r) for r in conn.execute(
            "SELECT source, to_key, name FROM style_skips WHERE user_id = ? AND (? = '' OR source = ?) ORDER BY name",
            (user.id, source, source))]


def skip(user: User, source: str, to_key: str, name: str) -> None:
    """Leave a chat out: its examples go now, the rest at the next learning."""
    with connection() as conn:
        conn.execute("INSERT OR REPLACE INTO style_skips (user_id, source, to_key, name, created_at) "
                     "VALUES (?, ?, ?, ?, ?)", (user.id, source, to_key, name[:80], utc()))
        conn.execute("DELETE FROM style_examples WHERE user_id = ? AND source = ? AND chat = ? AND removed = 0",
                     (user.id, source, chat_hash(source, to_key)))
        conn.commit()


def unskip(user: User, source: str, to_key: str) -> bool:
    with connection() as conn:
        n = conn.execute("DELETE FROM style_skips WHERE user_id = ? AND source = ? AND to_key = ?",
                         (user.id, source, to_key)).rowcount
        conn.commit()
    return n > 0


# --- What was learned ------------------------------------------------------------------------

def _card(r: sqlite3.Row) -> Dict[str, Any]:
    d = dict(r)
    d.update(words=loads(d["words"], []), sources=loads(d["sources"], []), next_sources=loads(d["next_sources"], []),
             edited=bool(d["edited"]))
    return d


def cards(user: User) -> List[Dict[str, Any]]:
    """Every card, the most messages first."""
    with connection() as conn:
        return [_card(r) for r in conn.execute("SELECT * FROM style_cards WHERE user_id = ? ORDER BY count DESC, id",
                                               (user.id,))]


def card(user: User, card_id: Any) -> Optional[Dict[str, Any]]:
    with connection() as conn:
        r = conn.execute("SELECT * FROM style_cards WHERE id = ? AND user_id = ?", (str(card_id), user.id)).fetchone()
    return _card(r) if r is not None else None


def edit_card(user: User, card_id: Any, text: str, *, edited: bool = True, keep_next: bool = True) -> bool:
    """Set the card's text (``edited``: it is the user's now, never overwritten)."""
    with connection() as conn:
        n = conn.execute("UPDATE style_cards SET text = ?, edited = ?, updated_at = ?, "
                         "next_text = CASE WHEN ? THEN next_text ELSE '' END WHERE id = ? AND user_id = ?",
                         (text[:CARD_CHARS], int(edited), utc(), int(keep_next), str(card_id), user.id)).rowcount
        conn.commit()
    return n > 0


def drop_next(user: User, card_id: Any) -> bool:
    """Keep the user's card; the newer version beside it goes (the next learning may bring another)."""
    with connection() as conn:
        n = conn.execute("UPDATE style_cards SET next_text = '', next_sources = '[]' WHERE id = ? AND user_id = ?",
                         (str(card_id), user.id)).rowcount
        conn.commit()
    return n > 0


def measures(user: User) -> Dict[Tuple[str, str], Dict[str, Any]]:
    """(register, language) → the measures (``sources``: where they came from)."""
    with connection() as conn:
        rows = conn.execute("SELECT register, language, data, sources FROM style_measures WHERE user_id = ?",
                            (user.id,)).fetchall()
    return {(r["register"], r["language"]): {**loads(r["data"], {}), "sources": loads(r["sources"], [])} for r in rows}


def examples(user: User, register: str = "", language: str = "") -> List[Dict[str, Any]]:
    with connection() as conn:
        return [dict(r) for r in conn.execute(
            "SELECT id, register, language, source, text FROM style_examples WHERE user_id = ? AND removed = 0 "
            "AND (? = '' OR register = ?) AND (? = '' OR language = ?) ORDER BY register, language, id",
            (user.id, register, register, language, language))]


def remove_example(user: User, example_id: Any) -> Optional[Dict[str, Any]]:
    """Take an example out for good: only its hash stays, so it is not picked again. Returns it (for Undo)."""
    with connection() as conn:
        r = conn.execute("SELECT id, text FROM style_examples WHERE id = ? AND user_id = ? AND removed = 0",
                         (str(example_id), user.id)).fetchone()
        if r is None:
            return None
        conn.execute("UPDATE style_examples SET removed = 1, text = '' WHERE id = ? AND user_id = ?", (r["id"], user.id))
        conn.commit()
    return dict(r)


def restore_example(user: User, example_id: int, text: str) -> None:
    with connection() as conn:
        conn.execute("UPDATE style_examples SET removed = 0, text = ? WHERE id = ? AND user_id = ? AND removed = 1",
                     (text, example_id, user.id))
        conn.commit()


def removed_examples(user: User) -> Set[str]:
    with connection() as conn:
        return {r["hash"] for r in conn.execute("SELECT hash FROM style_examples WHERE user_id = ? AND removed = 1",
                                                (user.id,))}


def allow_removed(user: User) -> int:
    """Forget which examples were removed: the next learning may pick them again."""
    with connection() as conn:
        n = conn.execute("DELETE FROM style_examples WHERE user_id = ? AND removed = 1", (user.id,)).rowcount
        conn.commit()
    return n


def save_learned(user: User, groups: Sequence[Dict[str, Any]], *, used: Set[str], left_out: Set[Tuple[str, str]],
                 gone: Iterable[Tuple[str, str]] = ()) -> bool:
    """Keep one learning's result, in one transaction. Each group: ``register, language, measures, sources,
    card`` ("" = none written, what was there stays), ``words, count, examples`` ([{source, chat, hash, text}],
    None = leave them). ``gone``: groups there is no longer enough for: a card the user did not edit goes.
    False, with nothing kept, when the user turned a source it ``used`` off or left another chat out while it
    ran (``left_out``: what it knew)."""
    now = utc()
    with connection() as conn:
        conn.execute("BEGIN IMMEDIATE")
        on = {r["key"] for r in conn.execute("SELECT key FROM style_sources WHERE user_id = ? AND active = 1", (user.id,))}
        out = {(r["source"], r["to_key"]) for r in conn.execute(
            "SELECT source, to_key FROM style_skips WHERE user_id = ?", (user.id,))}
        if not used <= on or not out <= left_out:
            conn.rollback()
            return False
        for g in groups:
            key = (user.id, g["register"], g["language"])
            came = json.dumps(sorted(g["sources"]))
            conn.execute("INSERT OR REPLACE INTO style_measures (user_id, register, language, data, sources, updated_at) "
                         "VALUES (?, ?, ?, ?, ?, ?)", (*key, json.dumps(g["measures"], ensure_ascii=False), came, now))
            if g["card"]:
                own = json.dumps(g["words"], ensure_ascii=False)
                conn.execute(
                    "INSERT INTO style_cards (user_id, register, language, text, words, sources, count, learned_at, "
                    "updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?) ON CONFLICT(user_id, register, language) DO UPDATE SET "
                    "next_text = CASE WHEN edited AND excluded.text != text THEN excluded.text ELSE '' END, "
                    "next_sources = CASE WHEN edited THEN excluded.sources ELSE '[]' END, "
                    "text = CASE WHEN edited THEN text ELSE excluded.text END, words = excluded.words, "
                    "sources = excluded.sources, count = excluded.count, learned_at = excluded.learned_at, "
                    "updated_at = CASE WHEN edited THEN updated_at ELSE excluded.updated_at END",
                    (*key, g["card"], own, came, g["count"], now, now))
            if g["examples"] is not None:
                conn.execute("DELETE FROM style_examples WHERE user_id = ? AND register = ? AND language = ? "
                             "AND removed = 0", key)
                for e in g["examples"]:
                    conn.execute("INSERT OR IGNORE INTO style_examples (user_id, register, language, source, chat, hash, "
                                 "text, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                                 (*key, e["source"], e["chat"], e["hash"], e["text"], now))
        for register, language in gone:
            conn.execute("DELETE FROM style_cards WHERE user_id = ? AND register = ? AND language = ? AND edited = 0",
                         (user.id, register, language))
        conn.commit()
    return True


# --- Drafts ---------------------------------------------------------------------------------

def add_draft(user: User, channel: str, register: str, language: str, options: Sequence[DraftOption]) -> str:
    draft_id = uuid.uuid4().hex
    with connection() as conn:
        conn.execute("INSERT INTO style_drafts (id, user_id, channel, register, language, options, hashes, created_at) "
                     "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                     (draft_id, user.id, channel, register, language,
                      json.dumps([{"label": o.label, "text": o.text} for o in options], ensure_ascii=False),
                      json.dumps([words.digest(o.text) for o in options]), utc()))
        conn.commit()
    return draft_id


def note_sent(user: User, draft_id: str, text: str) -> bool:
    """What the user sent instead of draft ``draft_id``. Sent as it was or nearly, it stays Dana's words
    (its hash is kept too)."""
    text = str(text or "").strip()[:4000]
    with connection() as conn:
        r = conn.execute("SELECT options, hashes FROM style_drafts WHERE id = ? AND user_id = ?",
                         (str(draft_id), user.id)).fetchone()
        if r is None or not text:
            return False
        hashes = loads(r["hashes"], [])
        close = max((difflib.SequenceMatcher(None, words.normal(o["text"]), words.normal(text)).ratio()
                     for o in loads(r["options"], [])), default=0.0)
        if close >= NEARLY_THE_SAME and words.digest(text) not in hashes:
            hashes.append(words.digest(text))
        conn.execute("UPDATE style_drafts SET sent = ?, sent_at = ?, hashes = ? WHERE id = ? AND user_id = ?",
                     (text, utc(), json.dumps(hashes), str(draft_id), user.id))
        conn.commit()
    return True


def drafted(user: User) -> Set[str]:
    """The hashes of everything Dana wrote as ``user``."""
    out: Set[str] = set()
    with connection() as conn:
        for r in conn.execute("SELECT hashes FROM style_drafts WHERE user_id = ?", (user.id,)):
            out.update(loads(r["hashes"], []))
    return out


def edits(user: User, register: str, language: str, limit: int = 8) -> List[Tuple[str, str]]:
    """(what Dana drafted, what the user sent instead), where they really differ, the latest first."""
    with connection() as conn:
        rows = conn.execute("SELECT options, sent FROM style_drafts WHERE user_id = ? AND register = ? AND language = ? "
                            "AND sent != '' ORDER BY sent_at DESC LIMIT 60", (user.id, register, language)).fetchall()
    out = []
    for r in rows:
        options = [o["text"] for o in loads(r["options"], [])]
        if not options or words.normal(r["sent"]) in {words.normal(o) for o in options}:
            continue
        nearest = max(options, key=lambda o: difflib.SequenceMatcher(None, o, r["sent"]).ratio())
        out.append((nearest, r["sent"]))
    return out[:limit]


def forget_texts(user: User) -> None:
    """Empty the texts of every draft and of what was sent instead; that Dana wrote them stays known (their hashes)."""
    with connection() as conn:
        conn.execute("UPDATE style_drafts SET options = '[]', sent = '' WHERE user_id = ?", (user.id,))
        conn.commit()


def prune(user: User) -> int:
    """Empty the texts of drafts older than :data:`DRAFT_DAYS`; drop their hashes after :data:`HASH_DAYS`."""
    now = datetime.datetime.now(datetime.timezone.utc)
    with connection() as conn:
        n = conn.execute("UPDATE style_drafts SET options = '[]', sent = '' WHERE user_id = ? AND created_at < ? "
                         "AND (options != '[]' OR sent != '')",
                         (user.id, utc(now - datetime.timedelta(days=DRAFT_DAYS)))).rowcount
        n += conn.execute("DELETE FROM style_drafts WHERE user_id = ? AND created_at < ?",
                          (user.id, utc(now - datetime.timedelta(days=HASH_DAYS)))).rowcount
        conn.commit()
    return n


# --- Samples ---------------------------------------------------------------------------------

def samples(user: User) -> List[Dict[str, Any]]:
    with connection() as conn:
        return [dict(r) for r in conn.execute("SELECT id, register, text, created_at FROM style_samples "
                                              "WHERE user_id = ? ORDER BY id DESC", (user.id,))]


def add_sample(user: User, register: str, text: str) -> int:
    with connection() as conn:
        cur = conn.execute("INSERT INTO style_samples (user_id, register, text, created_at) VALUES (?, ?, ?, ?)",
                           (user.id, register, text[:SAMPLE_CHARS], utc()))
        conn.commit()
        return int(cur.lastrowid or 0)


def remove_sample(user: User, source: str, sample_id: Any) -> Optional[Dict[str, Any]]:
    """Delete a pasted sample and the examples made from it (``source``: the samples' source key)."""
    with connection() as conn:
        r = conn.execute("SELECT id, register, text FROM style_samples WHERE id = ? AND user_id = ?",
                         (str(sample_id), user.id)).fetchone()
        if r is None:
            return None
        conn.execute("DELETE FROM style_samples WHERE id = ? AND user_id = ?", (r["id"], user.id))
        conn.execute("DELETE FROM style_examples WHERE user_id = ? AND source = ? AND chat = ? AND removed = 0",
                     (user.id, source, chat_hash(source, f"sample:{r['id']}")))
        conn.commit()
    return dict(r)


# --- Everything ------------------------------------------------------------------------------

def forget(user: User) -> None:
    """Empty every table for ``user``: sources off, nothing learned, no draft, no sample."""
    with connection() as conn:
        for table in ("style_sources", "style_skips", "style_measures", "style_cards", "style_examples",
                      "style_drafts", "style_samples"):
            conn.execute(f"DELETE FROM {table} WHERE user_id = ?", (user.id,))
        conn.commit()
